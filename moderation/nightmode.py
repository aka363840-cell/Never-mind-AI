"""Night Mode - Sticker & GIF lock on a timetable.

From 12:00 AM to 07:00 AM (IST) every sticker and GIF sent in a group that switched it on is deleted automatically.
Admins (and approved members, the bot owner, service accounts) are never affected. The deleting itself lives in enforce.py
(one extra check next to the locks); this file holds the command, the status text and the automatic "night begins / night is over" notes.
The clock logic is pure and lives in defaults.py (is_night, next_night_change)."""
from __future__ import annotations

import asyncio
import logging
import time

from aiogram import Bot
from aiogram.filters import CommandObject
from aiogram.types import Message

from . import defaults, store
from .base import command, prepare, reply
from .perms import ModError
from .util import fmt_duration

log = logging.getLogger("moderation.nightmode")

_ON = {"on": True, "enable": True, "enabled": True, "yes": True, "true": True, "1": True}
_OFF = {"off": False, "disable": False, "disabled": False, "no": False, "false": False, "0": False}
WINDOW = "12:00 AM to 07:00 AM (IST)"


def status_text(on: bool, now: float | None = None) -> str:
    now = time.time() if now is None else now
    night = defaults.is_night(now)
    h, mi = defaults.ist_parts(now)
    clock = f"{(h % 12) or 12}:{mi:02d} {'AM' if h < 12 else 'PM'} IST"
    left = fmt_duration(defaults.next_night_change(now))
    if not on:
        return (f"🌙 <b>Night mode is OFF</b> in this group.\nTurn it on with <code>/nightmode on</code> - then every sticker and GIF is deleted automatically "
                f"from {WINDOW}. Admins are never affected.")
    if night:
        phase = f"🌙 It is night now ({clock}): stickers and GIFs are being deleted. Night ends in {left}."
    else:
        phase = f"☀️ It is day now ({clock}): stickers and GIFs are allowed. Night mode starts in {left}."
    return f"🌙 <b>Night mode is ON</b> - stickers &amp; GIFs are deleted from {WINDOW}. Admins are never affected.\n{phase}"


@command("nightmode", cat="message", prefix="/!.", usage="/nightmode [on|off]  (or .nightmode)",
         desc="Night Mode: from 12 AM to 7 AM IST every sticker and GIF is deleted automatically (admins never affected). No argument = show status")
async def cmd_nightmode(m: Message, command: CommandObject, bot: Bot):
    arg = (command.args or "").strip().lower().split()[:1]
    arg = arg[0] if arg else ""
    if arg and arg not in _ON and arg not in _OFF and arg not in ("status", "show"):
        raise ModError("✍️ Use <code>/nightmode on</code>, <code>/nightmode off</code> or just <code>/nightmode</code> to see the status.")
    r = await prepare(m, command, bot, right="delete" if arg in _ON or arg in _OFF else None, bot_right="delete" if arg in _ON else None)
    if arg in _ON or arg in _OFF:
        on = arg in _ON
        state = "night" if defaults.is_night(time.time()) else "day"
        await store.save_settings(r.chat_id, lambda s: s["nightmode"].update(on=on, state=state))
        await store.log_action(r.chat_id, r.actor, None, "nightmode-on" if on else "nightmode-off", reason=WINDOW if on else "")
        return await reply(m, ("✅ " if on else "☑️ ") + status_text(on))
    await reply(m, status_text(bool(r.st["nightmode"]["on"])))


async def tick(bot: Bot) -> None:
    """Called every few seconds by the scheduler: announce the switch to night / to day once per group."""
    want = "night" if defaults.is_night(time.time()) else "day"
    for chat_id, st in list(store._settings.items()):
        nm = st.get("nightmode") or {}
        if not nm.get("on") or nm.get("state") == want:
            continue
        first = not nm.get("state")                       # never told anything yet (older settings): just remember the phase silently
        await store.save_settings(chat_id, lambda s, w=want: s["nightmode"].update(state=w))
        if first:
            continue
        text = (f"🌙 <b>Night mode started.</b> Stickers and GIFs are deleted until 07:00 AM IST (admins excepted)." if want == "night"
                else "☀️ <b>Night mode is over.</b> Stickers and GIFs are allowed again.")
        try:
            await bot.send_message(chat_id, text)
        except Exception:
            log.debug("night-mode note could not be sent to %s", chat_id, exc_info=True)
        await asyncio.sleep(0.05)
