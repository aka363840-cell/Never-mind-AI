"""🧰 More tools, all free and keyless: /pdf /resize /barcode (local Pillow) · /uv /forecast (Open-Meteo) · /news (Google News RSS)."""
from __future__ import annotations

import asyncio
import html
import io
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware, Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, Message, TelegramObject

from services import webtools
from services.kv import kv
from utils import barcode128
from utils import utilfmt as U

log = logging.getLogger(__name__)
router = Router()

MAX_PAGES = 20
MAX_BYTES = 20 * 1024 * 1024
_albums: dict[tuple[int, str], tuple[float, dict[int, str]]] = {}          # (chat, media_group_id) -> (last seen, {message_id: file_id})


def _image_id(m: Message) -> str | None:
    if m.photo:
        return m.photo[-1].file_id
    d = m.document
    if d and (d.mime_type or "").startswith("image/") and (d.file_size or 0) <= MAX_BYTES:
        return d.file_id
    return None


class AlbumMiddleware(BaseMiddleware):
    """Remembers the photos of recent albums so /pdf on one photo of an album takes the whole album. Never blocks."""

    async def __call__(self, handler: Callable[[TelegramObject, dict], Awaitable[Any]], event: TelegramObject, data: dict[str, Any]) -> Any:
        try:
            if isinstance(event, Message) and event.media_group_id:
                fid = _image_id(event)
                if fid:
                    now = time.time()
                    key = (event.chat.id, event.media_group_id)
                    ts, ids = _albums.get(key, (now, {}))
                    ids[event.message_id] = fid
                    _albums[key] = (now, ids)
                    if len(_albums) > 300:
                        for k in [k for k, v in _albums.items() if now - v[0] > 3600] or [next(iter(_albums))]:
                            _albums.pop(k, None)
        except Exception:
            log.debug("album buffer", exc_info=True)
        return await handler(event, data)


async def _cool(m: Message, seconds: int = 5) -> bool:
    uid = m.from_user.id if m.from_user else 0
    if await kv.set_nx(f"util:{uid}", seconds):
        return True
    await m.reply("⏳ One moment, then try again.")
    return False


async def _grab(bot: Bot, fid: str) -> bytes:
    buf = io.BytesIO()
    await bot.download(fid, destination=buf)
    return buf.getvalue()


# ------------------------------------------------------------------ /pdf
def _to_pdf(blobs: list[bytes]) -> bytes:
    from PIL import Image, ImageOps
    pages = []
    for b in blobs:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(b)))
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im.convert("RGBA"), mask=im.convert("RGBA").split()[-1])
            im = bg
        pages.append(im.convert("RGB"))
    out = io.BytesIO()
    pages[0].save(out, "PDF", save_all=True, append_images=pages[1:], resolution=100.0)
    return out.getvalue()


@router.message(Command("pdf"))
async def pdf_cmd(m: Message, bot: Bot):
    src = m.reply_to_message
    ids: list[str] = []
    if src:
        if src.media_group_id and (src.chat.id, src.media_group_id) in _albums:
            ids = [f for _, f in sorted(_albums[(src.chat.id, src.media_group_id)][1].items())]
        elif _image_id(src):
            ids = [_image_id(src)]  # type: ignore[list-item]
    if not ids:
        return await m.reply("📄 Reply to a photo (or an album) with <code>/pdf</code> and I make one PDF out of it.")
    if not await _cool(m, 8):
        return
    ids = ids[:MAX_PAGES]
    try:
        blobs = [await _grab(bot, f) for f in ids]
        data = await asyncio.to_thread(_to_pdf, blobs)
    except Exception:
        log.exception("pdf failed")
        return await m.reply("⚠️ I couldn't turn that into a PDF. Send the photo again and retry.")
    await m.reply_document(BufferedInputFile(data, "photos.pdf"), caption=f"📄 {len(blobs)} page{'s' if len(blobs) != 1 else ''} · {len(data) // 1024} KB")


# ------------------------------------------------------------------ /resize
def _shrink(blob: bytes, side: int) -> tuple[bytes, tuple[int, int], tuple[int, int]]:
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(blob)))
    old = im.size
    if im.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im.convert("RGBA"), mask=im.convert("RGBA").split()[-1])
        im = bg
    im = im.convert("RGB")
    im.thumbnail((side, side))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85, optimize=True)
    return out.getvalue(), old, im.size


@router.message(Command("resize"))
async def resize_cmd(m: Message, bot: Bot, command: CommandObject):
    fid = _image_id(m.reply_to_message) if m.reply_to_message else None
    if not fid:
        return await m.reply("🗜 Reply to a photo with <code>/resize 1280</code> (1280 = longest side in pixels, 100 to 4096).")
    arg = (command.args or "1280").strip().split()[0]
    if not arg.isdigit() or not 100 <= int(arg) <= 4096:
        return await m.reply("❌ Give a size between 100 and 4096, like <code>/resize 1280</code>.")
    if not await _cool(m, 5):
        return
    try:
        data, old, new = await asyncio.to_thread(_shrink, await _grab(bot, fid), int(arg))
    except Exception:
        log.exception("resize failed")
        return await m.reply("⚠️ I couldn't resize that picture.")
    await m.reply_document(BufferedInputFile(data, "resized.jpg"), caption=f"🗜 {old[0]}×{old[1]} → {new[0]}×{new[1]} · {len(data) // 1024} KB")


# ------------------------------------------------------------------ /barcode
@router.message(Command("barcode"))
async def barcode_cmd(m: Message, command: CommandObject):
    t = (command.args or (m.reply_to_message.text if m.reply_to_message and m.reply_to_message.text else "")).strip()
    if not t:
        return await m.reply("▮▯▮ Type what the barcode should hold:\n<code>/barcode 12345</code>\n<code>/barcode HELLO123</code>")
    try:
        png = await asyncio.to_thread(barcode128.render, t)
    except ValueError:
        return await m.reply(f"❌ Up to {barcode128.MAX_LEN} characters, plain letters, digits and symbols only (no emoji or accents).")
    await m.reply_document(BufferedInputFile(png, "barcode.png"), caption=f"▮▯▮ Code 128 · <code>{html.escape(t)}</code>")


# ------------------------------------------------------------------ /uv /forecast
async def _weather(m: Message, command: CommandObject, fields: str, days: int, make, usage: str):
    city = (command.args or "").strip()
    if not city or len(city) > 60:
        return await m.reply(usage)
    if not await _cool(m, 4):
        return
    try:
        g = await webtools.geocode(city)
        if not g:
            return await m.reply(f"🤷 I couldn't find a place called <b>{html.escape(city[:60])}</b>. Check the spelling?")
        data = await webtools.weather_daily(g["latitude"], g["longitude"], fields, days)
    except Exception:
        log.exception("weather lookup failed")
        return await m.reply("⚠️ The weather service isn't reachable right now. Try again in a minute.")
    text = make(U.place_name(g), data) if data else None
    await m.reply(text or "⚠️ No weather data for that place right now.")


@router.message(Command("uv"))
async def uv_cmd(m: Message, command: CommandObject):
    await _weather(m, command, "uv_index_max", 1, U.uv_text, "🕶 <code>/uv Mumbai</code> - today's UV index for a city.")


@router.message(Command("forecast"))
async def forecast_cmd(m: Message, command: CommandObject):
    await _weather(m, command, "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum,wind_speed_10m_max", 7,
                   U.forecast_text, "🌦 <code>/forecast Mumbai</code> - 7-day weather for a city.")


# ------------------------------------------------------------------ /news
@router.message(Command("news"))
async def news_cmd(m: Message, command: CommandObject):
    topic = (command.args or "").strip()
    if not topic or len(topic) > 80:
        return await m.reply("📰 <code>/news cricket</code> · <code>/news technology</code> · <code>/news India</code>")
    if not await _cool(m, 5):
        return
    try:
        raw = await webtools.news_rss(topic)
    except Exception:
        log.exception("news failed")
        return await m.reply("⚠️ The news feed isn't reachable right now. Try again in a minute.")
    text = U.news_text(topic, U.parse_rss(raw or b""))
    await m.reply(text or f"🤷 No headlines found for <b>{html.escape(topic[:40])}</b>.", disable_web_page_preview=True)


# ------------------------------------------------------------------ /livetest (owner)
@router.message(Command("livetest"))
async def livetest_cmd(m: Message):
    """Owner-only: asks every live source (fact, riddle, truth, dare, joke, fortune, horoscope) and shows what worked and why not."""
    from config import get_settings
    if not m.from_user or m.from_user.id != get_settings().owner_id:
        return
    wait = await m.reply("🔎 Testing the live sources…")
    rows = await webtools.probe_live()
    await wait.edit_text("\n".join(f"{n}: {r}" for n, r in rows)[:3900], parse_mode=None)
