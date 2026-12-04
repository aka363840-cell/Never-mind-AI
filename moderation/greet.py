"""Welcome / goodbye rendering and sending (custom text, {placeholders}, buttons)."""
from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.types import InlineKeyboardButton as B, InlineKeyboardMarkup

from . import store
from .perms import tg
from .util import BUTTON_STYLES, esc, extract_buttons_styled, mention, render

log = logging.getLogger("moderation.greet")
HELP_VARS = "{first} {last} {fullname} {username} {mention} {id} {chatid} {chatname} {count} {botuser}"
_last_msg: dict[tuple[int, str], int] = {}          # (chat, kind) -> id of the last welcome / goodbye I sent (for "clean" mode)
_last_welcome = _last_msg                             # old name kept for anything that still imports it


def build(text: str, user, chat_title: str, chat_id: int, count: int | None, bot_username: str | None = None):
    """-> (html text, keyboard | None). Every substituted value is HTML-escaped; the admin's own text keeps its formatting.
    Buttons: [Label](buttonurl://https://link.com:same:primary) - ':same' = same row, ':primary|:success|:danger' = button colour."""
    body, rows = extract_buttons_styled(text)
    uname = f"@{user.username}" if getattr(user, "username", None) else esc(user.first_name or "")
    bu = (bot_username or "").lstrip("@")
    vals = dict(first=esc(user.first_name or ""), last=esc(user.last_name or ""), fullname=esc(user.full_name), username=uname,
                mention=mention(user.id, user.full_name), id=str(user.id), chatid=str(chat_id), chatname=esc(chat_title or ""),
                count=str(count or "?"), botuser=(f"@{esc(bu)}" if bu else ""))
    kb = None
    if rows:
        kb = InlineKeyboardMarkup(inline_keyboard=[[(B(text=t, url=u, style=st) if st in BUTTON_STYLES else B(text=t, url=u)) for t, u, st in row]
                                                   for row in rows])
    return render(body, **vals), kb


async def send(bot: Bot, chat, user, kind: str = "welcome") -> bool:
    """Send the group's custom welcome / goodbye if enabled. Returns True if something was sent. Never raises."""
    try:
        from .api import greeting_switched_off     # /welcomemsg off and /leavemsg off silence this one too (host-injected)
        if await greeting_switched_off(chat.id, "join" if kind == "welcome" else "leave"):
            return False
        st = await store.get_settings(chat.id)
        sec = st["welcome" if kind == "welcome" else "goodbye"]
        if not sec["on"] or not sec["text"]:
            return False
        try:
            count = await tg(bot.get_chat_member_count, chat.id)
        except Exception:
            count = None
        try:
            bun = (await bot.me()).username
        except Exception:
            bun = None
        text, kb = build(sec["text"], user, chat.title, chat.id, count, bun)
        key = (chat.id, kind)
        if sec.get("clean") and key in _last_msg:                       # "clean" mode: the previous welcome / goodbye goes away first
            try:
                await bot.delete_message(chat.id, _last_msg.pop(key))
            except Exception:
                pass
        sent = await tg(bot.send_message, chat.id, text, reply_markup=kb, disable_web_page_preview=True)
        _last_msg[key] = sent.message_id
        return True
    except Exception:
        log.warning("could not send %s in %s", kind, getattr(chat, "id", "?"), exc_info=True)
        return False
