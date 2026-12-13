"""/q — QuotLy-style quote stickers.

Reply to a message with /q.

Flags (combine freely, QuotLy-compatible):
  /q 3              quote that message + the next 2 the bot has seen
  /q red | #cbafff | random | indigo     bubble colour
  /q r | reply      show the message it replied to (on by default when the bot saw it)   /q nr   hide it
  /q m | media      show the photo / sticker / video preview (on by default)           /q nm   text only
  /q c | crop       crop media to a square
  /q p | png        send as PNG document         /q i | img   send as a photo
  /q s1.5 | s2      higher internal scale (sharper when using png/img)

The quote shows bold / italic / underline / strike / code / links, emoji (also Telegram Premium emoji), the reply, the picture or
sticker, and forwarded messages. Telegram never sends the message a quoted message replied to, so the bot remembers recent group
messages (with their reply) in memory: /q N and the reply block need messages sent while the bot was running.
"""
from __future__ import annotations

import asyncio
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
MAX_EMOJI = 12
_SCALE_RE = re.compile(r"^s([0-9]+(?:\.[0-9]+)?)$", re.I)
# chat_id -> recent records (see _record), oldest first
_buf: dict[int, deque] = {}
_BUF_CHATS = 3000


def _val(x) -> str:
    return str(getattr(x, "value", x) or "")


def _who(m: Message) -> tuple[int, str, str]:
    if m.sender_chat is not None:
        return m.sender_chat.id, m.sender_chat.title or "Channel", ""
    u = m.from_user
    if not u:
        return 0, "Unknown", ""
    return u.id, u.full_name or u.username or str(u.id), u.username or ""


def _text(m: Message) -> str:
    return (m.text or m.caption or "").strip()


def _ents(m: Message) -> list[tuple]:
    out = []
    for e in (m.entities if m.text else m.caption_entities) or ():
        out.append((_val(e.type), e.offset, e.length, getattr(e, "custom_emoji_id", None) or None))
    return out


def _fwd(m: Message) -> tuple[int, str] | None:
    """(user id or 0, name) of the ORIGINAL sender of a forwarded message."""
    fo = getattr(m, "forward_origin", None)
    if fo is not None:
        u = getattr(fo, "sender_user", None)
        if u is not None:
            return u.id, u.full_name or u.username or "User"
        for attr in ("sender_user_name",):
            if getattr(fo, attr, None):
                return 0, getattr(fo, attr)
        c = getattr(fo, "chat", None) or getattr(fo, "sender_chat", None)
        if c is not None:
            return c.id, c.title or "Channel"
    u = getattr(m, "forward_from", None)
    if u is not None:
        return u.id, u.full_name or u.username or "User"
    nm = getattr(m, "forward_sender_name", None)
    return (0, nm) if nm else None


def _photo_id(m: Message) -> str | None:
    """A mid-sized photo (>= 640 px if there is one): the biggest one can be several MB."""
    if not m.photo:
        return None
    for p in m.photo:
        if p.width >= 640:
            return p.file_id
    return m.photo[-1].file_id


def _media(m: Message) -> dict | None:
    """What picture the quote can show: {"kind": photo|clip|sticker, "fid": file_id to download}."""
    if m.photo:
        return {"kind": "photo", "fid": _photo_id(m)}
    st = m.sticker
    if st is not None:
        if not st.is_animated and not st.is_video:
            return {"kind": "sticker", "fid": st.file_id}
        return {"kind": "sticker", "fid": st.thumbnail.file_id} if st.thumbnail else None
    for obj in (m.animation, m.video, m.video_note):
        if obj is not None:
            return {"kind": "clip", "fid": obj.thumbnail.file_id} if getattr(obj, "thumbnail", None) else None
    d = m.document
    if d is not None:
        if (d.mime_type or "").startswith("image/") and (d.file_size or 0) < 5_000_000 and "gif" not in (d.mime_type or ""):
            return {"kind": "photo", "fid": d.file_id}
        if d.thumbnail:
            return {"kind": "photo", "fid": d.thumbnail.file_id}
    return None


def _label(m: Message) -> str:
    """A line for messages without text and without a picture (QuotLy shows these as plain text)."""
    if m.voice:
        return "🎤 Voice message"
    if m.audio:
        return "🎵 " + (m.audio.title or m.audio.file_name or "Audio")
    if m.document:
        return "📄 " + (m.document.file_name or "File")
    if m.poll:
        return "📊 " + (m.poll.question or "Poll")
    if m.location or getattr(m, "venue", None):
        return "📍 Location"
    if m.contact:
        return "👤 " + (m.contact.first_name or "Contact")
    if m.dice:
        return m.dice.emoji or "🎲"
    if m.sticker:
        return (m.sticker.emoji or "🙂") + " Sticker"
    if m.photo:
        return "📷 Photo"
    if m.video or m.video_note or m.animation:
        return "🎞 Video" if not m.animation else "🎞 GIF"
    return ""


def _brief(r: Message, q=None) -> dict:
    """The small version of a replied-to message: who, what it said, and a picture to show."""
    uid, name, _ = _who(r)
    txt = (getattr(q, "text", None) or _text(r) or _label(r) or "…")[:240]
    md = _media(r)
    return {"id": r.message_id, "uid": uid, "name": name, "text": txt, "media": md}


def _record(m: Message) -> dict:
    """Everything the quote needs from one message (kept small: ids and text, never file contents)."""
    uid, name, uname = _who(m)
    fw = _fwd(m)
    if fw:
        uid, name = fw[0] or 0, fw[1]
    reply = None
    q = getattr(m, "quote", None)
    if m.reply_to_message is not None:
        reply = _brief(m.reply_to_message, q)
    else:
        ext = getattr(m, "external_reply", None)
        if ext is not None:
            reply = {"id": 0, "uid": 0, "name": "Reply", "media": None, "text": (getattr(q, "text", None) or "…")[:240]}
    t = _text(m)
    return {"id": m.message_id, "uid": uid, "name": name, "username": uname, "text": t[:1500], "ents": _ents(m)[:60],
            "media": _media(m), "label": "" if (t or _media(m)) else _label(m), "reply": reply}


def _quoteable(m: Message) -> bool:
    return bool(_text(m) or _media(m) or _label(m))


class QuoteBufferMiddleware(BaseMiddleware):
    """Remembers recent group messages (and what they replied to) for /q N and the reply block. Never blocks."""

    async def __call__(self, handler: Callable[[TelegramObject, dict], Awaitable[Any]], event: TelegramObject, data: dict[str, Any]) -> Any:
        try:
            if isinstance(event, Message) and event.chat.type in ("group", "supergroup"):
                t = _text(event)
                if not t.startswith("/") and _quoteable(event):
                    if event.chat.id not in _buf and len(_buf) >= _BUF_CHATS:
                        _buf.pop(next(iter(_buf)), None)               # forget the oldest chat
                    _buf.setdefault(event.chat.id, deque(maxlen=200)).append(_record(event))
        except Exception:
            log.debug("quote buffer", exc_info=True)
        return await handler(event, data)


_GONE = ("message to react not found", "message_id_invalid", "message to edit not found", "message not found", "message to be replied not found")


def is_gone(error_text: str) -> bool:
    """True when a Telegram error says the message no longer exists (deleted)."""
    t = (error_text or "").lower()
    return any(g in t or g.replace("_", " ") in t for g in _GONE)


async def _exists(bot: Bot, chat_id: int, mid: int) -> bool:
    """Telegram never tells a bot about deleted messages, so ask: clearing OUR reaction on the message is invisible and harmless,
    and fails with 'message not found' only when the message was deleted. Any other problem (reactions off, no rights) = assume it exists."""
    try:
        await bot.set_message_reaction(chat_id=chat_id, message_id=mid, reaction=[])
        return True
    except Exception as e:  # noqa: BLE001
        return not is_gone(str(e))


async def _live_after(bot: Bot, chat_id: int, src_id: int, skip_id: int, need: int) -> list[dict]:
    """The next `need` messages after the quoted one that STILL exist; deleted ones are dropped from the memory too."""
    buf = _buf.get(chat_id)
    if not buf or need <= 0:
        return []
    out: list[dict] = []
    for r in sorted((x for x in buf if x["id"] > src_id and x["id"] != skip_id), key=lambda x: x["id"])[: need + 25]:
        if len(out) >= need:
            break
        if await _exists(bot, chat_id, r["id"]):
            out.append(r)
        else:
            try:
                buf.remove(r)
            except ValueError:
                pass
    return out


def _find(chat_id: int, mid: int) -> dict | None:
    for r in reversed(_buf.get(chat_id, ())):
        if r["id"] == mid:
            return r
    return None


async def _bytes(bot: Bot, fid: str | None) -> bytes | None:
    if not fid:
        return None
    try:
        bio = io.BytesIO()
        await bot.download(fid, destination=bio)
        return bio.getvalue()
    except Exception:
        return None


async def _avatar_bytes(bot: Bot, uid: int, cache: dict) -> bytes | None:
    if uid in cache:
        return cache[uid]
    out = None
    try:
        fid = await avatar.best(bot, uid) if uid else None
        out = await _bytes(bot, fid)
    except Exception:
        out = None
    cache[uid] = out
    return out


async def _custom_emoji(bot: Bot, ids: list[str]) -> dict[str, bytes | None]:
    """Premium / custom emoji -> a small picture each (the still file, or the thumbnail of animated ones)."""
    out: dict[str, bytes | None] = {}
    ids = list(dict.fromkeys(ids))[:MAX_EMOJI]
    if not ids:
        return out
    try:
        for st in await bot.get_custom_emoji_stickers(ids):
            fid = st.file_id if not (st.is_animated or st.is_video) else (st.thumbnail.file_id if st.thumbnail else None)
            out[st.custom_emoji_id] = await _bytes(bot, fid)
    except Exception:
        log.debug("custom emoji fetch failed", exc_info=True)
    return out


def _parse_flags(args: str | None) -> dict:
    n, keep_reply, bg = 1, True, None
    fmt, media, crop, scale = "webp", True, False, 1.0
    unknown = []
    for tok in (args or "").split():
        low = tok.lower()
        if tok.isdigit():
            n = max(1, min(MAX_N, int(tok)))
        elif low in ("r", "reply", "rp"):
            keep_reply = True
        elif low in ("nr", "norep", "noreply"):
            keep_reply = False
        elif low in ("p", "png"):
            fmt = "png"
        elif low in ("i", "img", "image"):
            fmt = "img"
        elif low in ("m", "media"):
            media = True
        elif low in ("nm", "nomedia", "text"):
            media = False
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
            + "\nTry: red blue green indigo #cbafff random · /q 3 · /q r · /q nr · /q nm · /q p · /q i · /q s1.5"
        )
    return dict(n=n, keep_reply=keep_reply, bg=bg, fmt=fmt, media=media, crop=crop, scale=scale)


async def _item(bot: Bot, rec: dict, flags: dict, cache: dict, emoji: dict) -> dict:
    media = None
    if flags["media"] and rec.get("media") and rec["media"].get("fid"):
        raw = await _bytes(bot, rec["media"]["fid"])
        if raw:
            media = {"kind": rec["media"]["kind"], "img": raw}
    text = rec.get("text") or ""
    if not text and media is None:
        text = rec.get("label") or ("📷" if rec.get("media") else "…")
    ents = [(t, o, ln, emoji.get(c) if c else None) for t, o, ln, c in rec.get("ents") or ()]
    reply = None
    rp = rec.get("reply")
    if flags["keep_reply"] and rp:
        rimg = None
        if flags["media"] and rp.get("media") and rp["media"].get("fid"):
            rimg = await _bytes(bot, rp["media"]["fid"])
        reply = {"name": rp.get("name") or "User", "text": rp.get("text") or "…", "img": rimg}
    return {"uid": rec.get("uid") or 0, "name": rec.get("name") or "User", "text": text, "ents": ents, "media": media, "reply": reply,
            "avatar": await _avatar_bytes(bot, rec.get("uid") or 0, cache)}


@router.message(Command("q", "quote"))
async def quote_cmd(m: Message, command: CommandObject, bot: Bot):
    src = m.reply_to_message
    if src is None or not _quoteable(src):
        raise GameError(
            "↩️ Reply to a message with /q to quote it.\n"
            "Flags: /q 3 · /q red · /q #cbafff · /q random · /q nr (no reply) · /q nm (no picture) · /q p · /q i · /q s1.5"
        )
    if m.from_user and not await kv.set_nx(f"q:{m.from_user.id}", 2):
        return

    flags = _parse_flags(command.args)
    n, bg = flags["n"], flags["bg"]
    if bg is None and m.from_user:
        pref = await kv.get(f"qcolor:{m.from_user.id}")
        if pref:
            bg = quotecard.parse_color(pref)
    fmt, scale = flags["fmt"], flags["scale"]

    rec = _record(src)
    seen = _find(m.chat.id, src.message_id)
    if seen and seen.get("reply") and not rec.get("reply"):
        rec["reply"] = seen["reply"]                                   # Telegram does not send a message's own reply: use the one we saw
    recs = [rec]
    if n > 1 and m.chat.type in ("group", "supergroup"):
        recs += await _live_after(bot, m.chat.id, src.message_id, m.message_id, n - 1)      # deleted messages are skipped

    ids = [e[3] for r in recs for e in r.get("ents") or () if e[0] == "custom_emoji" and e[3]]
    emoji = await _custom_emoji(bot, ids)
    cache: dict = {}
    items = [await _item(bot, r, flags, cache, emoji) for r in recs]

    out_fmt = "png" if fmt in ("png", "img") else "webp"
    try:
        data = await asyncio.to_thread(quotecard.render, items, bg, None, scale=scale, crop_media=flags["crop"], fmt=out_fmt)
    except Exception:
        log.exception("quote render failed")
        raise GameError("❌ I couldn't draw that quote. Try again, or use /q nm.")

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
