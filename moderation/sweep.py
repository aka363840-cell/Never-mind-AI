"""Sweep: delayed clean-up of edited messages and of media, with a trust list.

* /sweep edit 30s      - an EDITED message is deleted 30 seconds after the edit (media stays)
* /sweep media 5m      - photos, videos, voice, audio, files, GIFs, stickers, round videos are deleted 5 minutes after they were sent
* /sweep both 2m       - both at once          (any timer: 1s - 12h, `off` switches it off)
* /trust, /untrust, /trustlist - people the sweep never touches (group owner only; admins and /approve-d members are exempt anyway)

Timers live in the database (mod_timers), so a restart loses nothing; a 1-second loop deletes whatever is due, in batches.
Only the bot's delete right is needed. Everything is OFF until an admin switches it on."""
from __future__ import annotations

import asyncio
import logging
import time

from aiogram import Bot, F
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardButton as B, InlineKeyboardMarkup, Message

from . import perms, store
from .base import command, prepare, reply, router
from .defaults import kinds_of
from .perms import ModError, esc
from .util import edit_in_place, fmt_duration, parse_duration

log = logging.getLogger("moderation.sweep")

MIN_DELAY, MAX_DELAY = 1, 12 * 3600
MEDIA_KINDS = frozenset({"photo", "video", "audio", "document", "gif", "sticker", "voice", "video_note"})
MAX_TRUSTED = 200
_OFF = {"off", "0", "no", "none", "disable", "stop"}


def parse_delay(tok: str) -> int | None:
    """'30s' / '5m' / '1m30s' / '2h' -> seconds (1s..12h). 'off' -> 0. Anything else (or out of range) raises ValueError."""
    t = (tok or "").strip().lower()
    if t in _OFF:
        return 0
    d = parse_duration(t) if not t.isdigit() else None
    if d is None:
        raise ValueError("a time like <code>30s</code>, <code>5m</code>, <code>1m30s</code>, <code>2h</code> - or <code>off</code>")
    if not MIN_DELAY <= d <= MAX_DELAY:
        raise ValueError(f"between {fmt_duration(MIN_DELAY)} and {fmt_duration(MAX_DELAY)}")
    return d


KIND_NAMES = ("photo", "video", "audio", "document", "gif", "sticker", "voice", "video_note")
_KIND_ALIAS = {"photos": "photo", "pic": "photo", "image": "photo", "videos": "video", "music": "audio", "audios": "audio", "doc": "document", "docs": "document",
               "file": "document", "files": "document", "documents": "document", "gifs": "gif", "stickers": "sticker", "voices": "voice",
               "round": "video_note", "videonote": "video_note", "videonotes": "video_note", "video_notes": "video_note"}


def norm_kind(tok: str) -> str | None:
    t = (tok or "").strip().lower()
    t = _KIND_ALIAS.get(t, t)
    return t if t in KIND_NAMES else None


def has_media(m, kinds=None) -> bool:
    """True when the message carries media. `kinds` (a list of KIND_NAMES) narrows it to those types only; empty / None = every type."""
    found = kinds_of(m) & MEDIA_KINDS
    if kinds:
        found &= set(kinds)
    return bool(found)


def delay_for(cfg: dict, edited: bool, media: bool) -> tuple[int, str] | None:
    """-> (seconds, kind) of the timer a message earns, or None. Pure: easy to test."""
    if not cfg.get("on"):
        return None
    if edited and cfg.get("edit"):
        return int(cfg["edit"]), "edit"
    if media and cfg.get("media") and not edited:
        return int(cfg["media"]), "media"
    if media and edited and cfg.get("media"):           # an edited photo / file is still media
        return int(cfg["media"]), "media"
    return None


async def on_message(m: Message, st: dict, edited: bool) -> None:
    """Called by the enforcement pipeline for every (non-exempt) message that passed the other checks."""
    cfg = st["sweep"]
    if m.from_user is None or m.from_user.id in cfg["trusted"]:
        return
    t = delay_for(cfg, edited, has_media(m, cfg.get("kinds")))
    if t is None:
        return
    ed = getattr(m, "edit_date", None) if edited else None
    base = int(ed.timestamp()) if hasattr(ed, "timestamp") else int(ed) if ed else store.now()
    await store.add_timer(m.chat.id, m.message_id, t[1], max(base, store.now() - 5) + t[0])


# ------------------------------------------------------------------------------------------------ scheduler tick
_warned: dict[int, float] = {}
_bg: set = set()


async def _purge(bot: Bot, chat_id: int, ids: list[int]) -> bool:
    """Delete `ids`. True = every id is settled (deleted or can never be deleted), False = rate limited, retry later."""
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        try:
            await bot.delete_messages(chat_id, chunk)
        except TelegramRetryAfter as e:
            await asyncio.sleep(min(float(e.retry_after), 15))
            return False
        except (TelegramBadRequest, TelegramForbiddenError):
            for mid in chunk:                           # one bad id (already gone, too old) must not block the others
                try:
                    await bot.delete_message(chat_id, mid)
                except TelegramRetryAfter as e:
                    await asyncio.sleep(min(float(e.retry_after), 15))
                    return False
                except Exception:
                    pass
        except Exception:
            log.debug("sweep delete failed", exc_info=True)
    return True


async def _notice(bot: Bot, chat_id: int, n: int) -> None:
    """Optional one-line note ("/sweep notice on") that removes itself after 8 seconds. Never raises."""
    try:
        if not (await store.get_settings(chat_id))["sweep"].get("notice"):
            return
        sent = await bot.send_message(chat_id, f"🧹 {n} message(s) removed by Sweep.")
        await asyncio.sleep(8)
        await bot.delete_message(chat_id, sent.message_id)
    except Exception:
        pass


async def tick(bot: Bot) -> None:
    due = await store.due_timers(300)
    if not due:
        return
    by_chat: dict[int, list[int]] = {}
    for chat_id, mid in due:
        by_chat.setdefault(chat_id, []).append(mid)
    for chat_id, ids in by_chat.items():
        if not await perms.bot_can(bot, chat_id, "delete"):
            if time.monotonic() - _warned.get(chat_id, 0) > 1800:
                _warned[chat_id] = time.monotonic()
                try:
                    await bot.send_message(chat_id, "⚠️ Sweep has messages to delete but I don't have the <b>Delete messages</b> admin right. Please enable it.")
                except Exception:
                    pass
            await store.drop_timers(chat_id, ids)
            continue
        if await _purge(bot, chat_id, ids):
            await store.drop_timers(chat_id, ids)
            await store.forget_msgs(chat_id, ids)
            _bg.add(t := asyncio.create_task(_notice(bot, chat_id, len(ids))))
            t.add_done_callback(_bg.discard)


# ------------------------------------------------------------------------------------------------ commands
KIND_LABEL = {"photo": "📷 Photos", "video": "🎬 Videos", "audio": "🎵 Audio", "document": "📎 Files", "gif": "🎞 GIFs",
              "sticker": "🙂 Stickers", "voice": "🎤 Voice", "video_note": "⏺ Round videos"}


def _describe(cfg: dict) -> str:
    def t(v):
        return fmt_duration(v) if v else None
    ks = cfg.get("kinds") or list(KIND_NAMES)
    what = ", ".join(KIND_LABEL[k].split(" ", 1)[1].lower() for k in KIND_NAMES if k in ks)
    out = ["🟢 <b>ON</b>" if cfg["on"] else "🔴 <b>OFF</b> (nothing is deleted until you turn it ON)"]
    out.append(f"✏️ Edited messages: deleted <b>{t(cfg['edit'])}</b> after the edit." if cfg["edit"] else "✏️ Edited messages: <b>not deleted</b>.")
    out.append(f"🖼 Media: deleted <b>{t(cfg['media'])}</b> after it is sent.\n    Only these types: <b>{what}</b>." if cfg["media"] else "🖼 Media: <b>not deleted</b>.")
    out.append("🔔 I tell the group when I delete: <b>" + ("yes" if cfg.get("notice") else "no") + "</b>")
    out.append(f"🤝 Trusted people (never swept): <b>{len(cfg['trusted'])}</b>")
    return "\n".join(out)


def _panel_kb(chat_id: int, cfg: dict) -> InlineKeyboardMarkup:
    c = chat_id
    b = lambda text, d: B(text=text, callback_data=f"mod:sw:{d}:{c}")  # noqa: E731
    ks = set(cfg.get("kinds") or KIND_NAMES)
    kind_btns = [b(("✅ " if k in ks else "⬜ ") + KIND_LABEL[k], f"k{k}") for k in KIND_NAMES]
    rows = [[b("🔴 Turn OFF" if cfg["on"] else "🟢 Turn ON", "t")],
            [B(text="✏️ Delete EDITED messages after:", callback_data="mod:sw:noop:0")],
            [b("30s", "e30"), b("5m", "e300"), b("1h", "e3600"), b("Never", "e0")],
            [B(text="🖼 Delete MEDIA after:", callback_data="mod:sw:noop:0")],
            [b("30s", "m30"), b("5m", "m300"), b("1h", "m3600"), b("Never", "m0")],
            [B(text="Which media? (tap to switch)", callback_data="mod:sw:noop:0")]]
    rows += [kind_btns[i:i + 2] for i in range(0, len(kind_btns), 2)]
    rows.append([b("♻️ Refresh", "r")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _apply(bot: Bot, chat_id: int, actor: int, which: str, secs: int | None = None, switch: bool | None = None) -> dict:
    """Shared by the commands and the panel. which: edit | media | both | switch."""
    if switch is not False and (secs or switch):
        await perms.require_bot(bot, chat_id, "delete")

    def mut(s):
        c = s["sweep"]
        if which in ("edit", "both") and secs is not None:
            c["edit"] = secs
        if which in ("media", "both") and secs is not None:
            c["media"] = secs
        if switch is not None:
            c["on"] = switch
        elif secs:
            c["on"] = True                                  # setting a timer is a clear wish for the feature to work
        if secs == 0 and switch is None and not c["edit"] and not c["media"]:
            c["on"] = False                                 # both timers are off now: nothing left to run
    new = (await store.save_settings(chat_id, mut))["sweep"]
    if secs == 0:
        await store.cancel_timers(chat_id, None if which == "both" else which)
    if switch is False:
        await store.cancel_timers(chat_id)
    await store.log_action(chat_id, actor, None, "sweep-config", detail=f"{which} {secs} {switch}"[:200])
    return new


async def _show(m: Message, r, cfg: dict) -> None:
    pend = await store.count_timers(r.chat_id)
    extra = f"\n⏳ Waiting to be deleted: <b>{sum(pend.values())}</b>" if pend else ""
    await reply(m, "🧹 <b>Sweep</b> - delayed clean-up\n" + _describe(cfg) + extra +
                "\n\n<i>Tap the buttons below, or type:</i> <code>/sweep media 5m</code> · <code>/sweep edit 30s</code> · <code>/sweep kinds sticker gif</code>"
                "\n<code>/trust</code> <code>/untrust</code> <code>/trustlist</code> - people the sweep ignores",
                _panel_kb(r.chat_id, cfg))


@command("sweep", "autosweep", cat="guard", prefix="/!.",
         usage="/sweep [on|off | edit <time|off> | media <time|off> | both <time|off> | kinds <types|all> | notice on|off | pending | cancel]",
         desc="Delete edited messages and/or media a set time after they were sent (1s - 12h, pick which media types). Timers survive restarts; /trust people to skip them")
async def cmd_sweep(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="delete", bot_right=None)
    a = [x.lower() for x in r.args]
    if not a or a[0] in ("status", "panel"):
        return await _show(m, r, r.st["sweep"])
    if a[0] in ("on", "off"):
        cfg = await _apply(bot, r.chat_id, r.actor, "switch", switch=a[0] == "on")
        return await reply(m, "🧹 <b>Sweep</b>\n" + _describe(cfg) + ("\n<i>Now set a timer: /sweep edit 30s or /sweep media 5m</i>" if a[0] == "on" and not (cfg["edit"] or cfg["media"]) else ""))
    if a[0] in ("edit", "media", "both", "all") and len(a) >= 2:
        which = "both" if a[0] == "all" else a[0]
        try:
            secs = parse_delay(a[1])
        except ValueError as e:
            raise ModError(f"❌ The time must be {e}.")
        cfg = await _apply(bot, r.chat_id, r.actor, which, secs)
        return await reply(m, "🧹 <b>Sweep updated</b>\n" + _describe(cfg))
    if a[0] in ("kinds", "types", "only"):
        if len(a) < 2:
            raise ModError("ℹ️ <code>/sweep kinds photo video</code> - only these media types are swept. <code>/sweep kinds all</code> = every type.\n"
                           "Types: <code>" + " ".join(KIND_NAMES) + "</code>")
        if a[1] in ("all", "any", "reset"):
            ks: list[str] = []
        else:
            ks = []
            for tok in " ".join(a[1:]).replace(",", " ").split():
                k = norm_kind(tok)
                if k is None:
                    raise ModError(f"❌ Unknown media type <code>{esc(tok)}</code>. Types: <code>" + " ".join(KIND_NAMES) + "</code>")
                if k not in ks:
                    ks.append(k)
        cfg = (await store.save_settings(r.chat_id, lambda s: s["sweep"].update(kinds=ks)))["sweep"]
        await store.log_action(r.chat_id, r.actor, None, "sweep-config", detail=f"kinds {ks}"[:200])
        return await reply(m, "🧹 <b>Sweep updated</b>\n" + _describe(cfg))
    if a[0] in ("notice", "note") and len(a) >= 2 and a[1] in ("on", "off", "yes", "no"):
        v = a[1] in ("on", "yes")
        cfg = (await store.save_settings(r.chat_id, lambda s: s["sweep"].update(notice=v)))["sweep"]
        return await reply(m, "🧹 <b>Sweep updated</b>\n" + _describe(cfg))
    if a[0] in ("pending", "queue"):
        pend = await store.count_timers(r.chat_id)
        return await reply(m, "⏳ <b>Waiting to be deleted:</b> " + (", ".join(f"{k}: <b>{n}</b>" for k, n in pend.items()) if pend else "<i>nothing</i>"))
    if a[0] in ("flush", "cancel", "clear"):
        n = await store.cancel_timers(r.chat_id)
        return await reply(m, f"🧹 {n} waiting deletion(s) cancelled - those messages stay.")
    raise ModError("ℹ️ Try <code>/sweep edit 30s</code>, <code>/sweep media 5m</code>, <code>/sweep both 2m</code>, <code>/sweep kinds photo video</code>, <code>/sweep off</code>.")


def _quick(name: str, which: str, desc: str):
    @command(name, cat="guard", prefix="/!.", usage=f"/{name} <time|off>", desc=desc)
    async def handler(m: Message, command: CommandObject, bot: Bot):
        r = await prepare(m, command, bot, right="delete", bot_right=None)
        if not r.args:
            raise ModError(f"ℹ️ Give a time: <code>/{name} 30s</code> · <code>/{name} 5m</code> · <code>/{name} off</code> (1s - 12h).")
        try:
            secs = parse_delay(r.args[0])
        except ValueError as e:
            raise ModError(f"❌ The time must be {e}.")
        cfg = await _apply(bot, r.chat_id, r.actor, which, secs)
        await reply(m, "🧹 <b>Sweep updated</b>\n" + _describe(cfg))
    handler.__name__ = f"cmd_{name}"
    return handler


_quick("sweepedit", "edit", "Delete only EDITED messages after a delay (media stays)")
_quick("sweepmedia", "media", "Delete only MEDIA after a delay (edits stay)")
_quick("sweepboth", "both", "Delete edited messages and media after the same delay")


@router.callback_query(F.data.startswith("mod:sw:"))
async def sweep_cb(cb: CallbackQuery, bot: Bot):
    _, _, act, cid = cb.data.split(":", 3)
    if act == "noop":                                      # the grey caption buttons do nothing (and carry no real chat id)
        return await cb.answer()
    chat_id = int(cid)
    await perms.require_actor(bot, chat_id, cb.from_user.id, "delete")
    cfg = (await store.get_settings(chat_id))["sweep"]
    if act == "t":
        cfg = await _apply(bot, chat_id, cb.from_user.id, "switch", switch=not cfg["on"])
    elif act == "noop":
        return await cb.answer()
    elif act[0] == "k" and norm_kind(act[1:]):
        k = norm_kind(act[1:])
        cur = list(cfg.get("kinds") or KIND_NAMES)
        cur = [x for x in cur if x != k] if k in cur else cur + [k]
        if not cur:
            return await cb.answer("Keep at least one type selected.", show_alert=True)
        ks = [] if set(cur) == set(KIND_NAMES) else [x for x in KIND_NAMES if x in cur]
        cfg = (await store.save_settings(chat_id, lambda st: st["sweep"].update(kinds=ks)))["sweep"]
    elif act[0] in "em" and act[1:].isdigit():
        cfg = await _apply(bot, chat_id, cb.from_user.id, "edit" if act[0] == "e" else "media", int(act[1:]))
    if cb.message is not None:
        await edit_in_place(cb.message, "🧹 <b>Sweep</b> - delayed clean-up\n" + _describe(cfg), _panel_kb(chat_id, cfg))
    await cb.answer()


# ------------------------------------------------------------------------------------------------ trust list
async def _owner_only(bot: Bot, chat_id: int, uid: int) -> None:
    if await perms.staff_role(bot, chat_id, uid, fresh=True) not in ("owner", "creator"):
        raise ModError("⛔ Only the group owner can change the trust list.")


@command("trust", cat="guard", prefix="/!.", usage="/trust <target>",
         desc="Group owner: the sweep never deletes this person's edits / media (reply, @username or ID)")
async def cmd_trust(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right=None, bot_right=None, target=True, allow_admin_target=True, need_actor_admin=False)
    await _owner_only(bot, r.chat_id, r.actor)
    cur = list(r.st["sweep"]["trusted"])
    if r.target in cur:
        return await reply(m, f"ℹ️ {await r.who()} is already trusted.")
    if len(cur) >= MAX_TRUSTED:
        raise ModError(f"❌ The trust list is full ({MAX_TRUSTED}).")
    await store.save_settings(r.chat_id, lambda s: s["sweep"]["trusted"].append(r.target))
    await store.log_action(r.chat_id, r.actor, r.target, "trust")
    await reply(m, f"🤝 {await r.who()} is now <b>trusted</b>: edited messages and media from them are not swept.")


@command("untrust", cat="guard", prefix="/!.", usage="/untrust <target>", desc="Group owner: remove someone from the trust list")
async def cmd_untrust(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right=None, bot_right=None, target=True, allow_admin_target=True, need_actor_admin=False)
    await _owner_only(bot, r.chat_id, r.actor)
    if r.target not in r.st["sweep"]["trusted"]:
        return await reply(m, f"ℹ️ {await r.who()} wasn't trusted.")
    await store.save_settings(r.chat_id, lambda s: s["sweep"]["trusted"].remove(r.target))
    await store.log_action(r.chat_id, r.actor, r.target, "untrust")
    await reply(m, f"🚫 {await r.who()} is no longer trusted.")


@command("trustlist", "trusted", cat="guard", prefix="/!.", usage="/trustlist", desc="Group owner: show the trusted people")
async def cmd_trustlist(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right=None, bot_right=None)
    await _owner_only(bot, r.chat_id, r.actor)
    ids = r.st["sweep"]["trusted"]
    if not ids:
        return await reply(m, "ℹ️ Nobody is trusted yet. Reply to someone with <code>/trust</code>.")
    await reply(m, f"🤝 <b>Trusted</b> ({len(ids)})\n" + "\n".join(f"• {await perms.label(bot, r.chat_id, u)}" for u in ids[:60]))
