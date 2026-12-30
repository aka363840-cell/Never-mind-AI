"""🔐 Captcha (per group): /captcha EN switches it on, /captcha DIS off (group admins).

While it is ON, a member who never started the bot in DM cannot write in that group: the message is deleted and the bot posts
"Click to verify". The button opens the bot in DM (/start verify_<group>); that is the verification - after it the person writes freely.
Admins, the owner and anybody who already started the bot are never touched. Listed in /help, not in the '/' menu."""
from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot, Router
from aiogram.types import InlineKeyboardButton as B, InlineKeyboardMarkup, Message, TelegramObject

from database.session import db
from database.models import AppState, User
from services import admin as admin_svc
from services.errors import GameError
from services.kv import kv
from utils import brand
from utils.fmt import esc, mention

log = logging.getLogger(__name__)
router = Router()          # (no commands here: /captcha belongs to the moderation module, which calls toggle())

NOTES = [
    "🤖 {n}, are you human? Prove it below!",
    "🛂 Hold on {n}! Verify you're human to chat here.",
    "🔐 {n}, one quick tap to verify you're human.",
    "👀 Beep boop... {n}, human check needed before you can talk!",
    "🚧 {n}, the chat is behind a human check. Tap below to pass!",
    "🧑‍🚀 {n}, show us you're not a robot to unlock the chat.",
    "⚡ Quick check, {n}: verify you're human and join the fun!",
    "🕵️ {n}, only verified humans can talk here. Tap below!",
]
USER_CONTENT = frozenset({"text", "sticker", "photo", "video", "animation", "audio", "voice", "video_note", "document", "contact", "location",
                          "venue", "poll", "dice", "game"})          # what a person SENDS - never the join / leave / pin service messages
NOTICE_S = 45                                   # the "click to verify" note removes itself after this long
_cache: dict[int, tuple[float, bool]] = {}      # chat id -> (checked at, captcha on); a flip clears it at once


def _key(chat_id: int) -> str:
    return f"captcha:{chat_id}"


async def captcha_on(chat_id: int) -> bool:
    hit = _cache.get(chat_id)
    if hit and time.monotonic() - hit[0] < 30:
        return hit[1]
    try:
        async with db.tx() as s:
            row = await s.get(AppState, _key(chat_id))
            on = bool(row and row.value == "1")
    except Exception:
        return False
    _cache[chat_id] = (time.monotonic(), on)
    return on


async def set_captcha(chat_id: int, on: bool) -> None:
    from services import users
    async with db.tx() as s:
        await users.set_state(s, _key(chat_id), "1" if on else "0")
    _cache[chat_id] = (time.monotonic(), on)


async def _started(uid: int) -> bool:
    async with db.tx() as s:
        u = await s.get(User, uid)
        return bool(u and u.started_dm is True)


async def _is_admin(bot: Bot, chat_id: int, uid: int) -> bool:
    from handlers.members import _is_admin as adm
    return await adm(bot, chat_id, uid)


async def toggle(m: Message, bot: Bot, word: str) -> None:
    """/captcha EN | DIS (called by the moderation module's /captcha command, which owns that name)."""
    if m.chat.type not in ("group", "supergroup") or m.from_user is None:
        raise GameError("🔐 /captcha works in groups.")
    if admin_svc.role(m.from_user.id) == "none" and not await _is_admin(bot, m.chat.id, m.from_user.id):
        raise GameError("⛔ Only group admins can change the captcha.")
    want = word.lower() in ("en", "enable")
    await set_captcha(m.chat.id, want)
    await m.reply("🔐 Captcha <b>ON</b>" if want else "🔓 Captcha <b>OFF</b>")


class CaptchaMiddleware(BaseMiddleware):
    """Group messages of people who never started the bot (while /captcha is ON): delete + 'click to verify'. Everything else passes."""

    async def __call__(self, handler: Callable[[TelegramObject, dict], Awaitable[Any]], event: TelegramObject, data: dict[str, Any]) -> Any:
        try:
            if (isinstance(event, Message) and event.chat.type in ("group", "supergroup") and event.from_user and not event.from_user.is_bot
                    and not event.sender_chat and event.content_type in USER_CONTENT and await captcha_on(event.chat.id)):
                uid = event.from_user.id
                if admin_svc.role(uid) == "none" and not await _started(uid):
                    bot: Bot = data["bot"]
                    if not await _is_admin(bot, event.chat.id, uid):
                        await self._block(event, bot)
                        return None
        except Exception:
            log.exception("captcha check failed (message let through)")
        return await handler(event, data)

    @staticmethod
    async def _block(m: Message, bot: Bot) -> None:
        try:
            await m.delete()
        except Exception:
            log.info("captcha: cannot delete in %s (bot needs the delete-messages right)", m.chat.id)
        if not brand.username() or not await kv.set_nx(f"captcha:note:{m.chat.id}:{m.from_user.id}", 30):      # one note per person per 30 s
            return
        link = brand.link(f"start=verify_{abs(m.chat.id)}")
        note = await bot.send_message(m.chat.id, random.choice(NOTES).format(n=mention(m.from_user.id, m.from_user.full_name)),
                                      reply_markup=InlineKeyboardMarkup(inline_keyboard=[[B(text="✅ Verify you're human", url=link)]]))

        async def gone():
            await asyncio.sleep(NOTICE_S)
            try:
                await note.delete()
            except Exception:
                pass
        asyncio.create_task(gone())


async def verified_in_dm(m: Message, chat_id: int) -> None:
    """DM /start verify_<group>: the bot is started now (the core middleware already marked it) - tell the person."""
    from services import users
    await users.mark_started(m.from_user.id)
    await m.answer("✅ <b>Verified!</b> You can write in the group now. 🎉\nSend /help here anytime to see what I can do.")
