"""/selftest - OWNER ONLY. Runs a health check of the running bot and replies with a PASS / FAIL list (with the error text for every failure).

Checks: database + every table's columns vs the code (catches "model has a column the live table lacks"), moderation store round-trips with a
throw-away chat id (cleaned up again), moderation wiring (commands, help, routers), pure logic, help / menu pages, the bot's own rights in the
current group, the daily fun commands (rate / iq / lucky / how), the free live fun APIs (fact / joke / compliment / roast / horoscope), and the
free web APIs some commands use. Nothing here changes real data and no secret is ever printed."""
from __future__ import annotations

import asyncio
import logging
import time

from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.types import Message

from config import get_settings
from services import admin as adm
from utils.fmt import esc

log = logging.getLogger(__name__)
router = Router()
FAKE_CHAT, FAKE_USER, FAKE_MSG = -1009990001, 9990001, 9990001


async def _run(results: list, name: str, fn) -> None:
    t = time.monotonic()
    try:
        out = await asyncio.wait_for(fn(), 20)
        results.append((True, name, out or "", time.monotonic() - t))
    except Exception as e:
        log.exception("selftest: %s failed", name)
        results.append((False, name, f"{type(e).__name__}: {str(e)[:160]}", time.monotonic() - t))


# ------------------------------------------------------------------------------------------------ checks
async def c_db():
    from sqlalchemy import text
    from database.session import db
    async with db.tx() as s:
        await s.execute(text("SELECT 1"))
    return db.dialect


async def c_columns():
    """Every column on every model (game + moderation) must exist in the live table."""
    from sqlalchemy import inspect as insp
    from database.models import Base
    from database.session import db
    from moderation.models import ModBase
    bad, n = [], 0
    async with db.engine.connect() as conn:
        for md in (Base.metadata, ModBase.metadata):
            for table in md.sorted_tables:
                try:
                    have = {c["name"] for c in await conn.run_sync(lambda cn, t=table.name: insp(cn).get_columns(t))}
                except Exception as e:
                    bad.append(f"{table.name}: table missing ({type(e).__name__})")
                    continue
                n += 1
                for col in table.columns:
                    if col.name not in have:
                        bad.append(f"{table.name}.{col.name}")
    if bad:
        raise RuntimeError("missing: " + ", ".join(bad[:12]) + (f" (+{len(bad) - 12})" if len(bad) > 12 else ""))
    return f"{n} tables ok"


async def c_mod_settings():
    from moderation import defaults, store
    st = await store.save_settings(FAKE_CHAT, lambda d: d.update({"nightmode": {"on": True, "state": "x"}}))
    try:
        missing = [k for k in defaults.DEFAULTS if k not in st] if hasattr(defaults, "DEFAULTS") else []
        if missing:
            raise RuntimeError("settings lack keys: " + ", ".join(missing))
        if not (await store.get_settings(FAKE_CHAT))["nightmode"]["on"]:
            raise RuntimeError("settings did not persist")
    finally:
        await store.reset_settings(FAKE_CHAT)
    return f"{len(st)} keys"


async def c_mod_global():
    from moderation import store
    try:
        if not await store.gl_add("mute", FAKE_USER, 1, "selftest", None, "x"):
            raise RuntimeError("gl_add said 'already there'")
        row = await store.gl_get("mute", FAKE_USER)
        if not row or row["user_id"] != FAKE_USER:
            raise RuntimeError("gl_get did not find the row")
        await store.gl_note_chat("mute", FAKE_USER, FAKE_CHAT)
        if not any(r["user_id"] == FAKE_USER for r in await store.gl_all()):
            raise RuntimeError("gl_all lacks the row")
    finally:
        await store.gl_remove("mute", FAKE_USER)
    return "add / get / list / remove"


async def c_mod_timers():
    from moderation import store
    due = int(time.time()) + 10 ** 6
    await store.add_timer(FAKE_CHAT, FAKE_MSG, "media", due)
    try:
        if (await store.count_timers(FAKE_CHAT)).get("media", 0) < 1:
            raise RuntimeError("timer not stored")
    finally:
        from sqlalchemy import delete
        from database.session import db
        from moderation.models import ModTimer
        async with db.tx() as s:
            await s.execute(delete(ModTimer).where(ModTimer.chat_id == FAKE_CHAT))
    return "ok"


async def c_mod_meta_warn():
    from moderation import store
    await store.meta_set("selftest", "1")
    try:
        if await store.meta_get("selftest") != "1":
            raise RuntimeError("meta round-trip failed")
    finally:
        await store.meta_del("selftest")
    return "meta ok"


async def c_mod_wiring():
    from moderation import base
    import moderation  # noqa: F401
    names = {n for h in base.HELP for n in h["names"]}
    missing = sorted(n for n in base.COMMANDS if n not in names)
    if missing:
        raise RuntimeError("commands without help: " + ", ".join(missing[:10]))
    return f"{len(base.COMMANDS)} commands, all in /modhelp"


async def c_mod_pure():
    import time as _t
    from moderation import defaults, nightmode, wordshield  # noqa: F401
    if defaults.is_night(1_700_000_000) not in (True, False):
        raise RuntimeError("is_night broken")
    h, _ = defaults.ist_parts(0)
    if h != 5:
        raise RuntimeError(f"IST offset wrong (got hour {h} for epoch 0, want 5)")
    if defaults.flood_punishment({"action": "tmute", "duration": 0}) != ("tmute", 3600):
        raise RuntimeError("flood_punishment broken")
    if defaults.next_night_change(_t.time()) <= 0:
        raise RuntimeError("next_night_change broken")
    return "night mode / flood logic ok"


async def c_menu():
    from keyboards import menus
    pages = menus.MENU_PAGES
    for title, rows in pages:
        if not rows:
            raise RuntimeError(f"menu page '{title}' is empty")
    return f"{len(pages)} menu pages, {len(menus.CATEGORY_NAMES) if hasattr(menus, 'CATEGORY_NAMES') else '?'} help categories"


async def c_dispatcher_cmds():
    from utils import helpcatalog
    ents = helpcatalog.entries()
    if len(ents) < 50:
        raise RuntimeError(f"only {len(ents)} public commands in the catalog")
    return f"{len(ents)} public commands"


async def c_kv():
    from services import kv
    if not hasattr(kv, "kv"):
        return "skipped"
    key = f"selftest:{time.time()}"
    if not await kv.kv.set_nx(key, 5):
        raise RuntimeError("set_nx on a fresh key said False")
    if await kv.kv.set_nx(key, 5):
        raise RuntimeError("set_nx on an existing key said True")
    return "ok"


async def c_fun_daily():
    from handlers import fun
    rate = fun._daily_num("text:selftest", "rate", 11)
    iq = 70 + fun._daily_num(FAKE_USER, "iq", 81)
    lucky = fun._daily_num(FAKE_USER, "lucky", 101)
    how = fun._daily_num(FAKE_USER, "howgay", 101)
    if not (0 <= rate <= 10 and 70 <= iq <= 150 and 0 <= lucky <= 100 and 0 <= how <= 100):
        raise RuntimeError(f"out of range: rate={rate} iq={iq} lucky={lucky} how={how}")
    if fun._daily_num(FAKE_USER, "iq", 81) != iq - 70:
        raise RuntimeError("same-day value changed")
    return "rate / iq / lucky / how daily"


async def c_live_fun():
    from services import webtools
    rows = await webtools.probe_live()
    bad = [f"{n}: {r}" for n, r in rows if not r.startswith("✅")]
    if bad:
        raise RuntimeError("; ".join(bad)[:400])
    return f"{len(rows)} live sources ok"


async def c_http():
    import aiohttp
    urls = {"dictionary": "https://api.dictionaryapi.dev/api/v2/entries/en/test",
            "currency": "https://open.er-api.com/v6/latest/USD",
            "wiktionary": "https://en.wiktionary.org/api/rest_v1/page/definition/test",
            "translate": "https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&dt=t&tl=hi&q=hello"}
    out = []
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8), headers={"User-Agent": "EllaBot-selftest/1.0"}) as s:
        for name, u in urls.items():
            try:
                async with s.get(u) as r:
                    out.append(f"{name} {r.status}")
            except Exception as e:
                out.append(f"{name} {type(e).__name__}")
    if any(" 200" not in o for o in out):
        raise RuntimeError(", ".join(out))
    return ", ".join(out)


async def c_env():
    st = get_settings()
    have = {"BOT_TOKEN": bool(st.bot_token), "OWNER_ID": bool(st.owner_id), "AI keys": bool(st.gemini_api_keys), "REDIS": bool(st.redis_url)}
    bad = [k for k in ("BOT_TOKEN", "OWNER_ID") if not have[k]]
    if bad:
        raise RuntimeError("not set: " + ", ".join(bad))
    return ", ".join(f"{k} {'set' if v else 'not set'}" for k, v in have.items())


async def c_bot_rights(bot: Bot, chat_id: int, private: bool):
    me = await bot.get_me()
    if private:
        return f"@{me.username} (send /selftest in a group to also check rights there)"
    cm = await bot.get_chat_member(chat_id, me.id)
    if getattr(cm.status, "value", cm.status) not in ("administrator", "creator"):
        raise RuntimeError("the bot is not an admin in this group")
    rights = {k: bool(getattr(cm, k, False)) for k in ("can_delete_messages", "can_restrict_members", "can_pin_messages", "can_invite_users", "can_promote_members")}
    off = [k.replace("can_", "").replace("_", " ") for k, v in rights.items() if not v]
    if off:
        raise RuntimeError("admin, but missing: " + ", ".join(off))
    return "admin with all rights"


# ------------------------------------------------------------------------------------------------ command
@router.message(Command("selftest"))
async def selftest(m: Message, bot: Bot):
    if not m.from_user or adm.role(m.from_user.id) != "owner":
        return
    note = await m.reply("🔎 Running self-test…")
    private = m.chat.type == "private"
    res: list = []
    checks = [("Database", c_db), ("Table columns vs code", c_columns), ("Mod settings", c_mod_settings), ("Mod global actions", c_mod_global),
              ("Mod sweep timers", c_mod_timers), ("Mod meta store", c_mod_meta_warn), ("Mod commands & help", c_mod_wiring),
              ("Mod night / flood logic", c_mod_pure), ("Help catalog", c_dispatcher_cmds), ("Menu pages", c_menu), ("Rate-limit store", c_kv),
              ("Settings / env", c_env), ("Bot rights here", lambda: c_bot_rights(bot, m.chat.id, private)),
              ("Daily fun logic", c_fun_daily), ("Live fun APIs", c_live_fun), ("Web APIs", c_http)]
    for name, fn in checks:
        await _run(res, name, fn)
    bad = [r for r in res if not r[0]]
    lines = [f"{'✅' if ok else '❌'} <b>{esc(n)}</b> - {esc(o)}" for ok, n, o, _ in res]
    head = f"🧪 <b>Self-test: {len(res) - len(bad)}/{len(res)} passed</b>" + ("" if not bad else f" · <b>{len(bad)} failed</b>")
    foot = "\n\nNot covered: what Telegram answers to each command - try the failed ones live." if not bad else "\n\nSend this message to the developer to get the failed ones fixed."
    try:
        await note.edit_text(head + "\n" + "\n".join(lines) + foot)
    except Exception:
        await m.reply(head + "\n" + "\n".join(lines) + foot)
