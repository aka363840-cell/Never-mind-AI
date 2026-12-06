"""Telegram message effects (Bot API 7.4): the full-screen animation that plays when a message arrives.

Effects only work on NEW text messages in PRIVATE chats - never in groups, on media or on edits.
The six ids below are the free effects every bot can use; the rest are paid (paid nickname required).
"""
from __future__ import annotations

import logging
import os

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardMarkup, Message

log = logging.getLogger(__name__)

EFFECT_IDS: dict[str, str] = {
    "👍": "5107584321108051014",
    "👎": "5104858069142078462",
    "❤️": "5159385139981059251",
    "🔥": "5104841245755180586",
    "🎉": "5046509860389126442",
    "💩": "5046589136895476101",
}
DEFAULT_START = "🎉"
DEFAULT_HELP = "🔥"


def enabled() -> bool:
    return os.getenv("MESSAGE_EFFECTS", "on").strip().lower() not in {"0", "off", "no", "false"}


def start_emoji() -> str:
    return os.getenv("START_MESSAGE_EFFECT", DEFAULT_START).strip() or DEFAULT_START


def help_emoji() -> str:
    return os.getenv("HELP_MESSAGE_EFFECT", DEFAULT_HELP).strip() or DEFAULT_HELP


def effect_for(m: Message, emoji: str | None = None) -> str | None:
    """The effect id to use for this message, or None when effects can't be shown here."""
    if not enabled() or getattr(getattr(m, "chat", None), "type", None) != "private":
        return None
    return EFFECT_IDS.get(emoji or "")


async def _send(sender, m: Message, text: str, markup: InlineKeyboardMarkup | None, emoji: str | None, kw: dict) -> Message:
    effect = effect_for(m, emoji)
    if effect:
        try:
            return await sender(text, reply_markup=markup, message_effect_id=effect, **kw)
        except TelegramBadRequest as e:
            log.debug("message effect %s rejected (%s) - sending without it", effect, e)
    return await sender(text, reply_markup=markup, **kw)


async def answer(m: Message, text: str, markup: InlineKeyboardMarkup | None = None, *, emoji: str | None = None, **kw) -> Message:
    """m.answer() with a message effect when possible, silently falling back to a plain message."""
    return await _send(m.answer, m, text, markup, emoji, kw)


async def reply(m: Message, text: str, markup: InlineKeyboardMarkup | None = None, *, emoji: str | None = None, **kw) -> Message:
    """m.reply() with a message effect when possible, silently falling back to a plain reply."""
    return await _send(m.reply, m, text, markup, emoji, kw)
