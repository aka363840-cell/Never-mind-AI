"""Telegram game / family / fun bot — entrypoint. Run:  python bot.py"""
from __future__ import annotations

import os

os.chdir(os.path.dirname(os.path.abspath(__file__)))     # panels may start us from another folder: .env, bot.db, backups/ live next to this file

import asyncio
import gc
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from config import get_settings
from database.session import db
from middlewares.core import CoreMiddleware, ErrorMiddleware
from middlewares.dmgate import DmCommandGate
from services import announce, backup, bounty, duel, events, shop
from services import seasons as _seasons, birthdays as _birthdays
from services.kv import init_kv
from utils import brand
from utils.commands import refresh_commands

log = logging.getLogger("bot")


def _tune_memory() -> None:
    """Small hosts (128-512 MB): stop glibc from keeping one big memory arena per thread, and collect garbage more eagerly."""
    try:
        import ctypes
        libc = ctypes.CDLL("libc.so.6")
        libc.mallopt(-8, int(os.getenv("MALLOC_ARENA_MAX", "2")))      # M_ARENA_MAX
    except Exception:
        pass
    gc.set_threshold(700, 10, 5)


def _trim_memory() -> None:
    gc.collect()
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)                         # hand freed pages back to the OS
    except Exception:
        pass


async def housekeeping_loop() -> None:
    """Every 10 minutes: drop stale in-memory entries and give freed memory back to the OS."""
    import time
    from services import events
    while True:
        await asyncio.sleep(600)
        try:
            now = time.time()
            for d in (events.ACTIVE, events.LAST_EVENT):
                for k in [k for k, t in d.items() if now - t > 86400]:
                    d.pop(k, None)
            for k in [k for k, b in events.BOSSES.items() if getattr(b, "done", False) or b.ends < now - 3600]:
                events.BOSSES.pop(k, None)
            ai_svc = getattr(housekeeping_loop, "ai", None)
            locks = getattr(ai_svc, "_locks", None)
            if locks is not None and len(locks) > 200:
                for k in [k for k, lk in locks.items() if not lk.locked()]:
                    locks.pop(k, None)
            _trim_memory()
        except Exception:
            log.exception("housekeeping error")


def build_dispatcher(ai=None) -> Dispatcher:
    from handlers import admin, ai_chat, casino, combat, economy, events as events_h, fun, pets as pets_h, rank, shop as shop_h, market as market_h, season as season_h, birthday as birthday_h, giveaway as giveaway_h, start, welcome, extras as extras_h, life as life_h, realm as realm_h, family as family_h, arcade as arcade_h, romance as romance_h, waifu as waifu_h, afk as afk_h, consent as consent_h, tagall as tagall_h, members as members_h, quote as quote_h, whois as whois_h, selftest as selftest_h, stickers as stickers_h, couple as couple_h, rosefilters as rosefilters_h, tools as tools_h, utilities as utilities_h, freeapis as freeapis_h, cal as cal_h, wordseek as wordseek_h, wordgames as wordgames_h, wordchain as wordchain_h, charades as charades_h, captcha as captcha_h, jumble as jumble_h, dick as dick_h, ella_app as ella_app_h, premium_games as premium_h, worddrop as worddrop_h, academy_routers
    dp = Dispatcher()
    dp.workflow_data["ai"] = ai
    dp.update.outer_middleware(welcome.JoinDmFirst())      # join request: the DM goes out first of all (Telegram closes the DM window once it is handled)
    from services.academy_seen import GroupSeenMiddleware      # Academy Part 6: notes group activity (one write per group per 6 h)
    dp.update.outer_middleware(GroupSeenMiddleware())
    dp.message.outer_middleware(DmCommandGate())      # DM: every command except /start /help /about /rules does nothing (owner exempt)
    dp.message.outer_middleware(captcha_h.CaptchaMiddleware())        # /captcha EN: people who never started the bot can't write in the group
    dp.message.outer_middleware(worddrop_h.WordDropMiddleware())      # auto Word Drop: first exact answer wins diamonds
    dp.message.outer_middleware(tagall_h.AtAllMiddleware())     # '@all text' typed as a normal message
    dp.message.outer_middleware(charades_h.CharadesMiddleware())      # Charades guesses typed as normal messages
    dp.message.outer_middleware(wordchain_h.WordChainMiddleware())    # the current Word Chain player's one-word message = their move
    dp.message.outer_middleware(wordgames_h.WordGamesMiddleware())    # Wordly words / Hack codes typed as normal messages
    dp.message.outer_middleware(jumble_h.JumbleMiddleware())          # Jumble answers typed as normal messages
    dp.edited_message.outer_middleware(jumble_h.JumbleMiddleware())   # ... an edited message can be the answer too
    dp.message.outer_middleware(wordseek_h.WordSeekMiddleware())      # plain 5-letter messages = guesses while a game runs
    dp.message.outer_middleware(rosefilters_h.FilterMiddleware())      # keyword reply filters (/filter)
    dp.message.outer_middleware(arcade_h.ChatGamesMiddleware())       # riddle answers + reply-reputation typed as normal messages
    dp.message.outer_middleware(tools_h.LinkMiddleware())             # pasted Instagram/YouTube/Facebook/Pinterest/TikTok/X links are downloaded (groups only, no daily limit)
    dp.message.outer_middleware(cal_h.MathMiddleware())               # pure math lines in groups (2+2) get answered
    dp.message.outer_middleware(utilities_h.AlbumMiddleware())        # remembers album photos for /pdf
    dp.message.outer_middleware(quote_h.QuoteBufferMiddleware())      # last messages per group, for /q N
    dp.message.outer_middleware(afk_h.AfkMiddleware())      # /afk notes (never blocks anything)
    for obs in (dp.message, dp.callback_query):          # ErrorMiddleware first => outermost
        obs.middleware(ErrorMiddleware())
        obs.middleware(CoreMiddleware())
    from handlers import ai_react as _ai_react
    dp.message.middleware(_ai_react.AiReactMiddleware())     # Ella's selective emoji reactions (never blocks)
    mod_head = mod_tail = None                       # moderation: separate module; if it fails to load the bot simply runs without it
    try:
        import moderation
        mod_head, mod_tail = moderation.install(dp)

        async def _flair(message, name: str) -> None:            # moderation actions get the game's reaction GIF, when one exists
            from utils import gifs
            key = {"mute": "bonk", "ban": "yeet"}.get(name, name)
            if key in gifs.GIF_ACTIONS:
                await gifs.bonus(message, key)
        moderation.set_flair_provider(_flair)
        from services import mtproto as _mt
        moderation.set_username_resolver(_mt.resolve_username)
        moderation.set_rose_filters(rosefilters_h.add_filter, rosefilters_h.listing)
        from handlers.welcome import _switched_off as _greet_off
        from handlers.welcome import set_switched as _greet_set
        moderation.set_dm_captcha(captcha_h.toggle)                           # /captcha EN|DIS (DM-start gate)
        moderation.set_greeting_gate(_greet_off, _greet_set)                  # /welcomemsg off, /leavemsg off also silence the custom moderation greeting
    except Exception:
        log.exception("moderation module failed to load - continuing without it")
    # order matters: admin & game routers first, free-form AI chat last
    from handlers import getsong as getsong_h        # /getsong (music search)
    routers = [admin.router, getsong_h.router, selftest_h.router, rosefilters_h.router, start.router, economy.router, casino.router, pets_h.router, events_h.router, realm_h.router, consent_h.router, fun.router, combat.router, shop_h.router, market_h.router, season_h.router, birthday_h.router, giveaway_h.router, rank.router, welcome.router, extras_h.router, life_h.router, family_h.router, arcade_h.router, romance_h.router, waifu_h.router, couple_h.router, afk_h.router, tagall_h.router, members_h.router, quote_h.router, tools_h.router, utilities_h.router, freeapis_h.router, cal_h.router, whois_h.router, stickers_h.router, jumble_h.router, wordgames_h.router, wordchain_h.router, charades_h.router, captcha_h.router, dick_h.router, ella_app_h.router, premium_h.router, wordseek_h.router, *academy_routers.routers(), ai_chat.router]
    if mod_head is not None:
        routers.insert(0, mod_head)                  # group moderation commands win over same-named game commands (groups only)
        routers.insert(routers.index(ai_chat.router), mod_tail)     # AI-isolation guard sits right before the AI chat
    for r in routers:
        dp.include_router(r)
    return dp


async def romance_loop(bot: Bot) -> None:
    from handlers.romance import romance_loop as _loop
    await _loop(bot)


async def academy_loop(bot: Bot) -> None:
    from services.academy_ticks import academy_loop as _loop
    await _loop(bot)


async def realm_loop(bot: Bot) -> None:
    from handlers.realm import expedition_loop
    await expedition_loop(bot)


HEARTBEAT = os.getenv("HEARTBEAT_FILE", "/tmp/bot.heartbeat")


async def maintenance_loop(bot: Bot | None = None) -> None:
    """Refund expired duels / bounties. Also covers work interrupted by a restart.
    Touches a heartbeat file every cycle; the Docker HEALTHCHECK restarts a frozen bot."""
    while True:
        try:
            with open(HEARTBEAT, "w") as fh:
                fh.write(str(int(asyncio.get_running_loop().time())))
        except OSError:
            pass
        try:
            path = await backup.daily_backup(get_settings().database_url)
            if path and bot is not None:           # keep a copy OFF the server: redeploys wipe local files
                try:
                    from aiogram.types import FSInputFile
                    await bot.send_document(get_settings().owner_id, FSInputFile(path),
                                            caption=f"💾 {brand.name()} daily backup {path.name}\n{await backup.summary(path)}\nAfter a redeploy: reply to this file with /restoredb")
                except Exception:
                    log.exception("could not DM the backup to the owner")
            d, b = await duel.expire_stale(), await bounty.expire_stale()
            if d or b:
                log.info("expired duels=%s bounties=%s", d, b)
        except Exception:
            log.exception("maintenance loop error")
        await asyncio.sleep(60)


async def brand_loop(bot: Bot) -> None:
    """Follow the bot's name in BotFather: rename it there and every screen / menu / AI persona follows within minutes."""
    from services import users
    while True:
        await asyncio.sleep(300)
        try:
            if brand.update(await bot.get_me()):
                log.info("Bot renamed to %r - refreshing menus", brand.name())
                async with db.tx() as s:
                    await users.set_state(s, "brand:name", brand.name())
                await refresh_commands(bot)
        except Exception:
            log.exception("brand refresh failed")


async def main() -> None:
    st = get_settings()
    logging.basicConfig(level=st.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not st.bot_token or not st.owner_id:
        raise SystemExit("BOT_TOKEN and OWNER_ID must be set (see .env.example)")
    db.init(st.database_url)
    await db.create_all()          # idempotent: only creates tables that don't exist yet (clans, pets, ...)
    await db.ensure_columns()      # idempotent: adds any column missing from an older, already-existing database
    try:
        from services import dick as _dick
        await _dick.seed_owner(st.owner_id, 500)          # the owner's dick starts at 500 cm (one time)
    except Exception:
        log.exception("owner dick seed failed (continuing)")
    try:
        from services import users as _users
        await _users.repair_blocked_once()
    except Exception:
        log.exception("blocked-flag repair failed")
    try:
        from moderation import store as _mod_store
        await _mod_store.init_schema()                # own mod_* tables, additive migrations
    except Exception:
        log.exception("moderation schema init failed (moderation features degraded; everything else is unaffected)")
    init_kv(st.redis_url)
    from keyboards import style as btn_style
    try:
        await btn_style.load_icons()
    except Exception:
        log.exception("could not load premium button icons")
    await shop.seed_catalog()
    try:                                                          # Jumble: refund entry fees of a paid game that a restart interrupted
        from services import jumble as _jumble
        n = await _jumble.recover_orphans()
        if n:
            log.info("Jumble: refunded %s orphaned entry fees", n)
    except Exception:
        log.exception("jumble orphan recovery failed")
    try:                                                          # Hack: refund bets of a game that a restart interrupted
        from services import wordgames as _wordgames
        n = await _wordgames.recover_orphans()
        if n:
            log.info("Hack: refunded %s orphaned bets", n)
    except Exception:
        log.exception("hack orphan recovery failed")

    ai = provider = None
    try:
        from ai.service import ChatService, build_provider
        provider = build_provider(st)
        ai = ChatService(provider, context_messages=st.ai_context_messages, ttl_min=st.ai_conversation_ttl_min,
                         user_rpm=st.ai_user_rpm, user_daily=st.ai_user_daily, global_rpm=st.ai_global_rpm * max(1, getattr(provider, "key_count", len(st.gemini_api_keys))),
                         max_input=st.ai_max_input_chars)
    except ValueError as e:
        log.warning("AI disabled: %s (games still work)", e)

    housekeeping_loop.ai = ai

    async def _ai_selftest() -> None:                  # runs in the background: the bot answers commands immediately
        try:
            ok, why = await asyncio.wait_for(ai.diagnose(), 45)
            (log.info if ok else log.error)("AI self-test: %s", why)
        except Exception as e:
            log.error("AI self-test crashed: %s", e)

    bot = Bot(st.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    from utils.replyfix import ReplyFallbackMiddleware
    bot.session.middleware(ReplyFallbackMiddleware())            # command deleted by another bot / admin -> still answer
    bot.session.middleware(btn_style.ButtonStyleMiddleware())     # colours + premium icons on every inline keyboard
    try:
        await btn_style.load_packs(bot)                           # default premium emoji packs
    except Exception:
        log.exception("could not load default emoji packs")
    dp = build_dispatcher(ai)
    try:                                                          # a leftover webhook makes polling fail with a 'conflict' error
        await bot.delete_webhook(drop_pending_updates=False)
    except Exception:
        log.exception("could not clear the webhook (continuing)")
    try:                                                          # optional read-only link for the Ella Gaming Mini App (needs ELLA_LINK_SECRET)
        from services import miniapp_api
        await miniapp_api.start()
    except Exception:
        log.exception("Mini App link API could not start (continuing)")
    brand.update(await bot.get_me())                              # live display name, used everywhere
    try:
        from services import getsong as _gs
        await _gs.setup(bot)                                      # /getsong needs the bot object for sending
    except Exception:
        log.exception("getsong could not start (continuing)")
    from services import wordlive as _wordlive
    tasks = [asyncio.create_task(_wordlive.refresh_loop()), asyncio.create_task(brand_loop(bot)), asyncio.create_task(maintenance_loop(bot)), asyncio.create_task(events.events_loop(bot)),
             asyncio.create_task(announce.levelup_loop(bot)),
             asyncio.create_task(realm_loop(bot)), asyncio.create_task(housekeeping_loop()),
             asyncio.create_task(romance_loop(bot)), asyncio.create_task(academy_loop(bot)), asyncio.create_task(_seasons.season_loop(bot)), asyncio.create_task(_birthdays.birthday_loop(bot))]
    try:
        from services import members as _members
        tasks.append(asyncio.create_task(_members.scan_loop(bot)))          # finds everyone in every group, no commands needed
    except Exception:
        log.exception("could not start the member scan loop")
    try:
        from services import worddrop as _worddrop
        tasks.append(asyncio.create_task(_worddrop.loop(bot)))               # automatic word picture every 2 hours, no commands
    except Exception:
        log.exception("could not start the Word Drop loop")
    if ai is not None:
        tasks.append(asyncio.create_task(_ai_selftest()))
    try:
        import moderation
        tasks.append(asyncio.create_task(moderation.run(bot)))     # temp-punishment scheduler & moderation housekeeping
    except Exception:
        log.exception("could not start the moderation scheduler")
    try:
        from services import users
        async with db.tx() as s:                                  # remembered in the DB -> part of every backup
            await users.set_state(s, "brand:name", brand.name())
        await refresh_commands(bot)
        me = await bot.me()
        log.info("Started as %s (@%s)", brand.name(), me.username)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        for t in tasks:
            t.cancel()
        if provider:
            await provider.close()
        from utils import gifs
        await gifs.close()
        await bot.session.close()
        await db.dispose()


if __name__ == "__main__":
    _tune_memory()
    asyncio.run(main())
