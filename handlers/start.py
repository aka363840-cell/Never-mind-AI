import asyncio
import logging
import os
import random
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import ReactionTypeEmoji, BufferedInputFile, CallbackQuery, FSInputFile, InlineKeyboardButton as B, InlineKeyboardMarkup, Message

from database.models import AppState, GroupSetting, User
from database.session import db
from game.rules import R
from handlers import views
from keyboards.menus import back, kb
from utils import brand, effects
from services.errors import GameError
from utils.telegram import safe_answer, safe_edit

router = Router()
log = logging.getLogger(__name__)

PAGES = {
    "main": None, "profile": views.profile, "balance": views.balance, "powers": views.powers,
    "missions": views.missions,
}


async def _render(name: str, user: User, page: int = 0):
    if name == "modhelp":
        rows: list = []
        try:                                        # moderation is a separate optional module; never let /start break if it's missing
            from moderation.commands_misc import _help_kb
            rows = list(_help_kb().inline_keyboard)
        except Exception:
            log.exception("moderation help unavailable")
        if not rows:
            return ("🛡 <b>Moderation help</b>\nNot available right now — try <code>/modhelp</code> directly.", kb([back("main")]))
        rows.insert(0, [B(text="👋 Welcome & Leave on/off", callback_data="wl:page")])
        return ("🛡 <b>Moderation help</b>\nEvery admin command, explained simply.\n👋 Welcome / leave on-off: <code>/welcomemsg on|off</code> · <code>/leavemsg on|off</code>\nPick a category:", kb(rows))
    if name == "main":
        return await views.main(user.first_name, page)
    if name in ("profile", "balance", "powers", "missions"):
        return await PAGES[name](user.id)
    if name == "combat": return views.combat_help()
    if name == "shop": return views.shop_home()
    if name == "clan": return views.clan_help()
    if name == "pet": return views.pet_help()
    if name == "realm": return views.realm_help()
    if name == "casino": return views.casino_help()
    if name == "fun": return views.fun_help()
    if name == "music": return views.music_help()
    if name == "tools": return views.group_tools()
    if name == "ai": return views.ai_info()
    if name == "about": return await views.about()
    if name == "help": return views.command_guide()
    if name == "family": return views.family_help()
    if name == "settings": return views.settings()
    if name == "arcade":
        from handlers import arcade as arcade_page
        return await arcade_page.hub(user.id)
    if name == "academy":
        return await views.academy_help(user.id)
    raise GameError("❌ Unknown page.")


# (no longer shown as buttons - owner request) every start page got "📖 All commands" buttons that open the matching /help categories, so no command is out of reach
PAGE_HELP = {
    "profile": ("Basics",), "balance": ("Economy", "Property"), "powers": ("Shop",), "shop": ("Shop",),
    "missions": ("Progress",), "combat": ("Combat",), "clan": ("Clans",), "pet": ("Adventure",), "realm": ("Adventure",),
    "casino": ("Casino",), "fun": ("Social", "Games", "Tools"), "music": ("Music",), "family": ("Love",), "academy": ("Academy",), "ai": ("AI Chat",),
    "arcade": ("Games",),
}


async def render(name: str, user: User, page: int = 0):
    """A menu page. Owner's rule: a page has NO extra buttons beyond its own content and ⬅️ Back (the '📖 All … commands' shortcuts are gone;
    every command is still listed by /help and on the last page of the big menu)."""
    return await _render(name, user, page)


VIDEO_PATH = Path(__file__).resolve().parent.parent / "assets" / "start_intro.mp4"
_VIDEO_FID_KEY = "start_video_fid"


async def _intro_video(m: Message, caption: str | None = None, markup=None) -> bool:
    """The /start intro video. Uploaded to Telegram only ONCE ever: the resulting file_id is cached in app_state
    (-> included in every database backup) and reused for every later /start by every user - instant delivery,
    no re-upload, no quality loss. If the cached id ever goes stale, we silently re-upload and re-cache it.
    Never raises: a video problem must never block the rest of /start."""
    try:
        async with db.tx() as s:
            row = await s.get(AppState, _VIDEO_FID_KEY)
            fid = row.value if row else None
        if fid:
            try:
                await m.answer_video(fid, supports_streaming=True, caption=caption, reply_markup=markup)
                return True
            except TelegramBadRequest:
                fid = None            # stale/invalid cached id - fall through and re-upload below
        if not VIDEO_PATH.exists():
            return False
        sent = await m.answer_video(FSInputFile(VIDEO_PATH), supports_streaming=True, caption=caption, reply_markup=markup)
        try:                                                  # caching the id is optional: if it fails the video + caption are ALREADY sent as one message
            media = sent.video or sent.animation or sent.document
            new_fid = media.file_id if media else None
            if new_fid:
                async with db.tx() as s:
                    row = await s.get(AppState, _VIDEO_FID_KEY)
                    if row:
                        row.value = new_fid
                    else:
                        s.add(AppState(key=_VIDEO_FID_KEY, value=new_fid))
        except Exception:
            log.exception("could not cache the intro video id")
        return True
    except Exception:
        log.exception("intro video failed - continuing without it")
        return False


@router.message(Command("rules", "rule", "guide"))
async def rules_cmd(m: Message, command: CommandObject):
    text, markup = views.rules((command.args or "").strip().lower() or None)
    await m.reply(text, reply_markup=markup)


@router.callback_query(F.data.startswith("rules:"))
async def rules_cb(cb: CallbackQuery):
    topic = cb.data.split(":", 1)[1]
    text, markup = views.rules(None if topic == "home" else topic)
    await safe_edit(cb, text, markup)
    await safe_answer(cb)


_contact_cache: dict[int, str] = {}


async def _owner_url(bot: Bot, uid: int) -> str:
    """Prefer a public t.me/<username> link (tg://user links can be rejected by Telegram privacy settings)."""
    if uid in _contact_cache:
        return _contact_cache[uid]
    url = f"tg://user?id={uid}"
    try:
        chat = await bot.get_chat(uid)
        if chat.username:
            url = f"https://t.me/{chat.username}"
    except Exception:
        pass
    _contact_cache[uid] = url
    return url


async def _contacts(bot: Bot) -> list[tuple[str, str]]:
    from config import get_settings
    st = get_settings()
    out = []
    if st.owner_id:
        out.append(("👑 Owner", await _owner_url(bot, st.owner_id)))
    if st.developer_username:
        out.append(("💻 Developer", f"https://t.me/{st.developer_username}"))
    return out


# The DM /start flash. Default: the 🔥 emoji message (START_STICKER_EMOJI). To flash a real sticker instead, set
# START_STICKER_PACK to a NORMAL sticker pack (the part after t.me/addstickers/). Custom EMOJI packs (like
# sexypiyush69_79e604_by_SexyPiyush_BOT, used for the button icons) cannot be sent in messages - Telegram refuses.
_FLASH_PACK = os.getenv("START_STICKER_PACK", "").strip().lstrip("@")
_FLASH_EMOJI = os.getenv("START_STICKER_EMOJI", "🔥").strip()
_FLASH_FIDS: list[str] = []      # pack stickers' file ids, so a later /start does not hit the API again


async def _flash_sticker(m: Message, bot: Bot) -> None:
    """On /start in the DM: a short flash appears, is deleted, and the start menu opens right after.
    Default flash = the 🔥 emoji message. If START_STICKER_PACK is set, a sticker from that normal sticker
    pack is flashed instead (falling back to the emoji if the pack can't be loaded).
    START_STICKER_FLASH_SECS = how long the flash stays (default 1.5 s; 0 switches the flash off).
    When the fire effect is on, the flash stays at least 3 s so the animation can finish.
    The intro video + menu are sent together as ONE message right after the flash.
    Pure flair: never raises, never blocks the menu."""
    try:
        try:
            secs = float(os.getenv("START_STICKER_FLASH_SECS", "1.5"))
        except ValueError:
            secs = 1.5
        if secs <= 0:
            return
        sent: Message | None = None
        if _FLASH_PACK:                      # sticker flash (a normal sticker pack was configured)
            if not _FLASH_FIDS:               # fetch once per process; a public set's file ids work for every later /start
                try:
                    pack = await bot.get_sticker_set(_FLASH_PACK)
                except Exception as e:
                    log.warning("start sticker pack %s not loaded (%s) - using the emoji flash", _FLASH_PACK, e)
                else:
                    if getattr(pack, "sticker_type", "regular") == "custom_emoji":
                        log.warning("start sticker pack %s is a custom EMOJI pack - Telegram does not allow sending these as "
                                    "stickers; set START_STICKER_PACK to a normal sticker pack (t.me/addstickers/<name>)", _FLASH_PACK)
                    else:
                        _FLASH_FIDS[:] = [st.file_id for st in pack.stickers]
                        log.info("start sticker pack %s ready: %s stickers", _FLASH_PACK, len(_FLASH_FIDS))
            if _FLASH_FIDS:
                try:
                    sent = await m.answer_sticker(random.choice(_FLASH_FIDS))
                except TelegramBadRequest as e:
                    log.warning("could not send the start sticker (%s) - using the emoji flash", e)
        if sent is None and _FLASH_EMOJI:     # default: emoji message flash (or the pack's fallback)
            effect_emoji = effects.start_emoji()
            flash = _FLASH_EMOJI
            if effects.effect_for(m, effect_emoji) and flash.strip() == effect_emoji:
                # the effect already draws this emoji - don't stack the same emoji on top of it
                flash = brand.EMOJI if brand.EMOJI and brand.EMOJI != effect_emoji else "✨"
            sent = await effects.answer(m, flash, emoji=effect_emoji)
            if getattr(sent, "effect_id", None):    # let the full-screen effect finish before the flash disappears
                secs = max(secs, 3.0)
        if sent is None:
            return
        await asyncio.sleep(secs)                 # let it play before it vanishes
        try:
            await sent.delete()
        except TelegramBadRequest:
            pass                                  # already gone - fine
    except Exception:
        log.exception("start flash failed - continuing without it")


async def _send_start(m: Message, bot: Bot, first_name: str, group: bool) -> None:
    text, markup = await views.welcome(first_name, group, None if group else await _contacts(bot))
    if group:                                                 # groups: plain text card, so every page opens in this same message (a video message can't turn into text)
        await m.answer(text, reply_markup=markup)
        return
    if not await _intro_video(m, text, markup):               # DM: video + menu in ONE message
        await m.answer(text, reply_markup=markup)             # no video available: plain text


@router.message(Command("start", "menu"))
async def start(m: Message, command: CommandObject, bot: Bot, db_user: User):
    group = m.chat.type != "private"
    try:                                                              # every /start (first time or not, DM or group) gets a ⚡ ❤ or 🔥 reaction
        import random
        choices = ("⚡", "❤") if effects.effect_for(m, effects.start_emoji()) else ("⚡", "❤", "🔥")
        await m.react([ReactionTypeEmoji(emoji=random.choice(choices))])
    except Exception:
        log.debug("could not react to /start", exc_info=True)
    payload = (command.args or "").strip().lower()
    if not group and payload in ("about", "help"):
        text, markup = await views.about() if payload == "about" else views.command_guide()
        emoji = effects.start_emoji() if payload == "about" else effects.help_emoji()
        await effects.answer(m, text, markup, emoji=emoji)
        return
    if m.text and m.text.lstrip().lower().startswith(("/start", "/menu")) or group:
        try:
            if not group:                                  # DM: flash (🔥 emoji / sticker) first, gets deleted, then the menu
                await _flash_sticker(m, bot)
            await _send_start(m, bot, db_user.first_name, group)
            return
        except Exception:                                            # /start must never fail: fall back to the plain menu
            log.exception("welcome screen failed")
    text, markup = await views.main(db_user.first_name)
    await effects.answer(m, text, markup, emoji=effects.start_emoji())


@router.callback_query(F.data == "gc:home")
async def group_home(cb: CallbackQuery, bot: Bot, db_user: User):
    """Back to the start card (video + description) from any hub page in a group."""
    msg = cb.message
    if msg is not None and msg.video is not None:                       # the start card is still a video message: put its caption back in place
        text, markup = await views.welcome(db_user.first_name, True, None)
        try:
            await msg.edit_caption(caption=text, reply_markup=markup)
            return await safe_answer(cb)
        except TelegramBadRequest as e:
            if "not modified" in str(e).lower():
                return await safe_answer(cb)
    try:
        await msg.delete()
    except Exception:
        pass
    await _send_start(msg, bot, db_user.first_name, True)
    await safe_answer(cb)


def _origin(name: str) -> int:
    """The menu page that holds the button with callback `name` (so Back returns exactly there)."""
    for i, (_, rows) in enumerate(views.menu_pages()):
        if any(c == name for r in rows for _, c in r):
            return i
    return 0


def _with_back(markup: InlineKeyboardMarkup | None, name: str = "") -> InlineKeyboardMarkup | None:
    """Every page has exactly one way out: ⬅️ Back to the menu page it was opened from (its own back button is pointed there too)."""
    target = f"nav:main:{_origin(name)}"
    rows = [[B(text=b.text, callback_data=target) if b.callback_data == "nav:main" else b for b in r] for r in (markup.inline_keyboard if markup else [])]
    if not any(b.callback_data == target for r in rows for b in r):
        rows.append([B(text="⬅️ Back", callback_data=target)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(Command("help"))
async def help_cmd(m: Message, db_user: User):
    """/help (groups and DMs) = the same big menu the start button opens."""
    text, markup = await views.main(db_user.first_name)
    await effects.reply(m, text, markup, emoji=effects.help_emoji())


@router.callback_query(F.data.regexp(r"^help:(home|\d+|c\d+(:\d+)?)$"))
async def help_page(cb: CallbackQuery):
    in_group = cb.message is not None and cb.message.chat.type != "private"
    part = cb.data.split(":")[1:]                      # help:home | help:c3 | help:c3:1 | help:2 (old A-Z message -> home)
    cat = page = None
    if part[0].startswith("c"):
        cat, page = int(part[0][1:]), int(part[1]) if len(part) > 1 else 0
    text, markup = views.command_guide(cat, compact=in_group, page=page or 0)
    await safe_edit(cb, text, markup)
    await safe_answer(cb)


@router.message(Command("about"))
async def about_cmd(m: Message):
    text, markup = await views.about()
    await m.reply(text, reply_markup=markup)


@router.callback_query(F.data.startswith("nav:"))
async def nav(cb: CallbackQuery, db_user: User):
    part = cb.data.split(":")                          # nav:<page> or nav:main:<menu page>
    text, markup = await render(part[1], db_user, int(part[2]) if len(part) > 2 and part[2].isdigit() else 0)
    await safe_edit(cb, text, markup if part[1] in ("main", "help") else _with_back(markup, f"nav:{part[1]}"))
    await safe_answer(cb)


@router.message(Command("profile", "me"))
async def profile_cmd(m: Message, db_user: User):
    text, markup = await views.profile(db_user.id)
    await m.reply(text, reply_markup=markup if m.chat.type == "private" else None)


async def _send_card(m: Message, uid: int):
    import asyncio
    from game.rules import ACHIEVEMENTS, PET_SPECIES
    from services import clans, economy, progress
    from database.models import Pet
    from utils import profilecard
    async with db.tx() as s:
        u = await s.get(User, uid)
        w = await economy.wallet_of(s, uid)
        pet = await s.get(Pet, uid)
        cl = await clans._member(s, uid)
    n_ach = len(await progress.achievements_of(uid))
    try:
        streak = await economy.streak_of(uid)
    except Exception:
        streak = 0
    png = await asyncio.to_thread(
        profilecard.render, name=u.first_name or "Player", level=u.level, xp=u.xp, xp_need=u.level * R.xp_per_level,
        diamonds=w.balance + w.bank, kills=u.kills, deaths=u.deaths, wins=u.wins, title=u.title or "",
        pet=f"{PET_SPECIES[pet.species][0]} {pet.name} Lv{pet.level}" if pet else "",
        clan=cl[1].name if cl else "", badges=n_ach, badges_total=len(ACHIEVEMENTS), streak=streak)
    await m.answer_photo(BufferedInputFile(png, "profile.png"), caption="🪪 Your profile card — share it anywhere!")


@router.message(Command("card", "pcard", "profilecard"))
async def card_cmd(m: Message, db_user: User):
    try:
        await _send_card(m, db_user.id)
    except Exception:
        log.exception("profile card failed")
        await m.reply("⚠️ Couldn't make the card right now, try again in a bit.")


@router.callback_query(F.data == "card:me")
async def card_cb(c: CallbackQuery, db_user: User):
    await c.answer()
    try:
        await _send_card(c.message, db_user.id)
    except Exception:
        log.exception("profile card failed")
        await c.message.answer("⚠️ Couldn't make the card right now, try again in a bit.")


# ------------------------------------------------------------ group settings (Telegram group admins)
async def _is_group_admin(bot: Bot, chat_id: int, uid: int) -> bool:
    mem = await bot.get_chat_member(chat_id, uid)
    return mem.status in ("administrator", "creator")


def _gs_kb(g: GroupSetting, welcome: bool = True) -> InlineKeyboardMarkup:
    # welcome / leave messages are always on, so there is no button for them
    return kb([[B(text=f"🤖 AI replies: {'ON' if g.ai_enabled else 'OFF'}", callback_data="gs:ai")],
               [B(text=f"🎮 Game commands: {'ON' if g.games_enabled else 'OFF'}", callback_data="gs:games")]])


async def _welcome_flag(chat_id: int) -> bool:
    from handlers.welcome import welcome_on
    return await welcome_on(chat_id)


@router.message(Command("settings"), F.chat.type.in_({"group", "supergroup"}))
async def group_settings(m: Message, bot: Bot, group: GroupSetting):
    if not await _is_group_admin(bot, m.chat.id, m.from_user.id):
        raise GameError("⛔ Only group admins can change settings.")
    await m.reply("⚙️ <b>Group settings</b>", reply_markup=_gs_kb(group))


@router.callback_query(F.data.startswith("gs:"))
async def group_toggle(cb: CallbackQuery, bot: Bot):
    if cb.message.chat.type not in ("group", "supergroup") or not await _is_group_admin(bot, cb.message.chat.id, cb.from_user.id):
        raise GameError("⛔ Group admins only.")
    chat_id = cb.message.chat.id
    if cb.data == "gs:welcome":                      # old settings message still showing the removed button
        await safe_answer(cb, "👋 Welcome messages are always on.")
        return
    async with db.tx() as s:
        g = await s.get(GroupSetting, chat_id)
        field = "ai_enabled" if cb.data == "gs:ai" else "games_enabled"
        setattr(g, field, not getattr(g, field))
        await s.flush()
        markup = _gs_kb(g)
    await safe_edit(cb, "⚙️ <b>Group settings</b>", markup)
    await safe_answer(cb, "Saved")
