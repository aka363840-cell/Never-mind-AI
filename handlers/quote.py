"""/q — QuotLy-style quote stickers.

Reply to a message with /q.

Flags (combine freely, QuotLy-compatible):
  /q 3              quote that message + the next 2 the bot has seen
  /q red | #cbafff | random | indigo
  /q r | reply      keep the replied-to message as context
  /q p | png        send as PNG document
  /q i | img        send as a photo
  /q m | media      include photo/media from the quoted message
  /q c | crop       crop media to a square
  /q s1.5 | s2      higher internal scale (sharper when using png/img)

Telegram bots cannot read full history, so /q N uses the last messages this process
has seen in the group (after it started). In private chat, forward messages to the bot.
"""
from __future__ import annotations

import io
import logging
import re
from collections import deque
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, Message, TelegramObject

from services import avatar
from services.errors import GameError
from services.kv import kv
from utils import quotecard

log = logging.getLogger(__name__)
router = Router()
MAX_N = 10
_SCALE_RE = re.compile(r"^s([0-9]+(?:\.[0-9]+)?)$", re.I)
# chat_id -> deque of (message_id, uid, name, username, text, has_photo)
_buf: dict[int, deque] = {}


def _who(m: Message) -> tuple[int, str, str]:
    if m.sender_chat is not None:
        return m.sender_chat.id, m.sender_chat.title or "Channel", ""
    u = m.from_user
    if not u:
        return 0, "Unknown", ""
    return u.id, u.full_name or u.username or str(u.id), u.username or ""


def _text(m: Message) -> str:
    return (m.text or m.caption or "").strip()


def _has_media(m: Message) -> bool:
    return bool(m.photo or m.animation or m.sticker or m.video or m.document)


def _is_quoteable(m: Message) -> bool:
    return bool(_text(m) or m.photo or m.animation or m.sticker)


class QuoteBufferMiddleware(BaseMiddleware):
    """Remembers recent group messages for /q N. Never blocks."""

    async def __call__(self, handler: Callable[[TelegramObject, dict], Awaitable[Any]], event: TelegramObject, data: dict[str, Any]) -> Any:
        try:
            if isinstance(event, Message) and event.chat.type in ("group", "supergroup"):
                t = _text(event)
                if (t or event.photo) and not (t.startswith("/") if t else False):
                    uid, name, uname = _who(event)
                    _buf.setdefault(event.chat.id, deque(maxlen=200)).append(
                        (event.message_id, uid, name, uname, (t or "")[:800], bool(event.photo))
                    )
        except Exception:
            pass
        return await handler(event, data)


async def _avatar_bytes(bot: Bot, uid: int, cache: dict) -> bytes | None:
    if uid in cache:
        return cache[uid]
    out = None
    try:
        fid = await avatar.best(bot, uid) if uid else None
        if fid:
            bio = io.BytesIO()
            await bot.download(fid, destination=bio)
            out = bio.getvalue()
    except Exception:
        out = None
    cache[uid] = out
    return out


async def _photo_bytes(bot: Bot, m: Message) -> bytes | None:
    try:
        if m.photo:
            fid = m.photo[-1].file_id
        elif m.animation:
            fid = m.animation.thumbnail.file_id if m.animation.thumbnail else None
        elif m.sticker and m.sticker.thumbnail:
            fid = m.sticker.thumbnail.file_id
        elif m.video and m.video.thumbnail:
            fid = m.video.thumbnail.file_id
        else:
            return None
        if not fid:
            return None
        bio = io.BytesIO()
        await bot.download(fid, destination=bio)
        return bio.getvalue()
    except Exception:
        return None


def _parse_flags(args: str | None) -> dict:
    n, keep_reply, bg = 1, False, None
    fmt, media, crop, scale = "webp", False, False, 1.0
    unknown = []
    for tok in (args or "").split():
        low = tok.lower()
        if tok.isdigit():
            n = max(1, min(MAX_N, int(tok)))
        elif low in ("r", "reply", "rp"):
            keep_reply = True
        elif low in ("p", "png"):
            fmt = "png"
        elif low in ("i", "img", "image"):
            fmt = "img"
        elif low in ("m", "media"):
            media = True
        elif low in ("c", "crop"):
            crop = True
        elif (m := _SCALE_RE.match(tok)):
            scale = float(m.group(1))
        else:
            c = quotecard.parse_color(tok)
            if c is None:
                unknown.append(tok)
            else:
                bg = c
    if unknown:
        raise GameError(
            "🎨 Unknown flag: "
            + ", ".join(unknown)
            + "\nTry: red blue green indigo #cbafff random · /q 3 · /q r · /q m · /q p · /q i · /q s1.5"
        )
    return dict(n=n, keep_reply=keep_reply, bg=bg, fmt=fmt, media=media, crop=crop, scale=scale)


@router.message(Command("q", "quote"))
async def quote_cmd(m: Message, command: CommandObject, bot: Bot):
    src = m.reply_to_message
    # private: allow quoting a forwarded message without reply by treating the message itself
    if src is None and m.chat.type == "private" and m.forward_from:
        src = m
    if src is None or not _is_quoteable(src):
        raise GameError(
            "↩️ Reply to a message with /q to quote it.\n"
            "Flags: /q 3 · /q red · /q #cbafff · /q random · /q r · /q m · /q p · /q i · /q s1.5"
        )
    if m.from_user and not await kv.set_nx(f"q:{m.from_user.id}", 2):
        return

    flags = _parse_flags(command.args)
    n, keep_reply, bg = flags["n"], flags["keep_reply"], flags["bg"]
    if bg is None and m.from_user:
        pref = await kv.get(f"qcolor:{m.from_user.id}")
        if pref:
            bg = quotecard.parse_color(pref)
    fmt, want_media, crop, scale = flags["fmt"], flags["media"], flags["crop"], flags["scale"]

    # collect message chain
    uid0, name0, uname0 = _who(src)
    msgs: list[tuple] = [(src.message_id, uid0, name0, uname0, _text(src)[:800], src)]
    if n > 1 and m.chat.type in ("group", "supergroup"):
        later = sorted((x for x in _buf.get(m.chat.id, ()) if x[0] > src.message_id), key=lambda x: x[0])
        # buffer has no Message object — text-only follow-ups
        for mid, uid, nm, un, t, _hp in later[: n - 1]:
            msgs.append((mid, uid, nm, un, t, None))

    cache: dict = {}
    items = []
    for mid, uid, name, uname, text, msg_obj in msgs:
        photo = None
        if want_media and msg_obj is not None:
            photo = await _photo_bytes(bot, msg_obj)
        if not text and not photo:
            text = "📷" if want_media else "…"
        items.append({
            "uid": uid,
            "name": name,
            "username": uname,
            "text": text,
            "avatar": await _avatar_bytes(bot, uid, cache),
            "photo": photo,
        })

    reply = None
    rr = src.reply_to_message if src is not m else None
    if keep_reply and rr is not None and (_text(rr) or rr.photo):
        reply = {"name": _who(rr)[1], "text": (_text(rr) or "📷")[:240]}

    out_fmt = "png" if fmt in ("png", "img") else "webp"
    data = quotecard.render(items, bg, reply, scale=scale, crop_media=crop, fmt=out_fmt)

    if fmt == "png":
        await m.reply_document(BufferedInputFile(data, "quote.png"))
    elif fmt == "img":
        await m.reply_photo(BufferedInputFile(data, "quote.png"))
    else:
        await m.reply_sticker(BufferedInputFile(data, "quote.webp"))


@router.message(Command("qcolor"))
async def qcolor_cmd(m: Message, command: CommandObject):
    """Remember preferred background colour for this user (stored in kv for 30 days)."""
    tok = (command.args or "").strip().split(None, 1)
    if not tok:
        raise GameError("🎨 Usage: /qcolor red · /qcolor #cbafff · /qcolor random · /qcolor reset")
    word = tok[0].lower()
    if not m.from_user:
        return
    if word in ("reset", "default", "clear", "off"):
        await kv.take(f"qcolor:{m.from_user.id}")
        await m.reply("✅ Default quote colour cleared.")
        return
    c = quotecard.parse_color(word)
    if c is None:
        raise GameError("🎨 Unknown colour. Try a name (red, indigo, telegram…) or hex #cbafff.")
    await kv.put(f"qcolor:{m.from_user.id}", word, 30 * 86400)
    await m.reply(f"✅ Default quote colour set to <b>{word}</b>. Use /q without a colour to apply it.", parse_mode="HTML")
