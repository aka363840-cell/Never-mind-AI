"""🧰 More tools, all free and keyless: /pdf /resize /barcode (local Pillow) · /gif (ffmpeg) · /uv (Open-Meteo) · /news (Bing + Google News RSS) · /onthisday (Wikimedia) · /drug (OpenFDA)."""
from __future__ import annotations

import asyncio
import html
import io
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware, Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, CallbackQuery, Message, TelegramObject

from services import ddgsearch, webtools
from services.kv import kv
from utils import barcode128
from utils import gifmaker
from utils import paging
from utils import toolsfmt as T
from utils.telegram import delete_after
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


def _video_file(m: Message):
    clip = m.animation or m.video or m.video_note
    if clip is None and m.document and (m.document.mime_type or "").startswith("video/"):
        clip = m.document
    return clip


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


# ------------------------------------------------------------------ /gif
@router.message(Command("gif", "togif"))
async def gif_cmd(m: Message, bot: Bot):
    src = m.reply_to_message or m
    clip = _video_file(src)
    if clip is None:
        return await m.reply("🎞 Reply to a short video or GIF with <code>/gif</code> and I convert it into a looping GIF.")
    if (clip.file_size or 0) > MAX_BYTES:
        return await m.reply("❌ That file is too big. Send a shorter clip (up to 20 MB).")
    if not await _cool(m, 8):
        return
    try:
        data = await gifmaker.video_to_gif(await _grab(bot, clip.file_id))
    except Exception:
        log.exception("gif conversion failed")
        return await m.reply("⚠️ I couldn't convert that video. Try a shorter clip.")
    if not data:
        return await m.reply("❌ GIF banane ke liye ffmpeg chahiye, ya clip bahut lambi/bhaari hai. 6 seconds tak ki clip try karo.")
    await m.reply_animation(BufferedInputFile(data, "video.gif"), caption=f"🎞 {len(data) // 1024} KB · looping GIF")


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


# ------------------------------------------------------------------ /imagine
_paint = asyncio.Semaphore(2)                                       # at most 2 pictures being painted at once (free services)


@router.message(Command("imagine", "draw"))
async def imagine_cmd(m: Message, command: CommandObject):
    prompt = (command.args or (m.reply_to_message.text if m.reply_to_message and m.reply_to_message.text else "")).strip()
    if not prompt:
        return await m.reply("🎨 Tell me what to paint:\n<code>/imagine a cat astronaut on the moon, oil painting</code>\nEnglish works best. Free, takes 10-40 seconds.")
    if len(prompt) > 400:
        return await m.reply("❌ Keep it under 400 characters.")
    if not await _cool(m, 20):
        return
    note = await m.reply("🎨 Painting… (10-40 seconds)")
    try:
        async with _paint:
            got = await webtools.imagine(prompt)
    except Exception:
        log.exception("imagine failed")
        got = None
    try:
        await note.delete()
    except Exception:
        pass
    if not got:
        return await m.reply("😕 The free painters are busy right now. Try again in a minute.")
    img, src = got
    sent = await m.reply_photo(BufferedInputFile(img, "imagine.jpg"), caption=f"🎨 <i>{html.escape(prompt[:200])}</i>\n<code>{src}</code>")
    delete_after(sent, 60)                                          # the picture disappears after 1 minute (save it before)


# ------------------------------------------------------------------ /uv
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


# ------------------------------------------------------------------ /news
@router.message(Command("runcode", "code", "exec"))
async def run_cmd(m: Message, command: CommandObject):
    rep = (m.reply_to_message.text or m.reply_to_message.caption or "") if m.reply_to_message else ""
    got = U.parse_run(command.args or "", rep)
    if got is None:
        return await m.reply("▶️ Run code:\n<code>/runcode python print(2 + 2)</code>\n<code>/runcode js console.log('hi')</code>\n"
                             "Or reply to a message with the code and send <code>/runcode python</code>.\nLanguages: " + ", ".join(U.RUN_LANGS))
    lang, code = got
    if len(code) > U.RUN_MAX_CODE:
        return await m.reply(f"❌ Keep the code under {U.RUN_MAX_CODE} characters.")
    if not await _cool(m, 8):
        return
    res = await webtools.run_code(lang, code)
    if res is None or "_error" in res:
        from config import get_settings as _gs
        why = ""
        if m.from_user and m.from_user.id == _gs().owner_id:
            why = f"\n<i>owner: {html.escape(webtools.last_run_error or 'unknown')}</i>"
        if res and res.get("_error"):
            return await m.reply(f"❌ {html.escape(str(res['_error'])[:150])}\nLanguages: " + ", ".join(U.RUN_LANGS) + why)
        return await m.reply("😕 The code runner isn't answering right now. Try again in a minute." + why)
    await m.reply(U.run_text(lang, res), disable_web_page_preview=True)


@router.message(Command("search", "google", "web"))
async def search_cmd(m: Message, command: CommandObject):
    q = (command.args or (m.reply_to_message.text if m.reply_to_message and m.reply_to_message.text else "")).strip()
    if not q or len(q) > 150:
        return await m.reply("🔎 Search the web (live, no ads):\n<code>/search who won the match today</code>\n<code>/search best laptop under 50000</code>")
    if not await _cool(m, 6):
        return
    rows = await ddgsearch.web(q)
    text = U.search_text(q, rows) if rows else ""
    if not text:
        from config import get_settings as _gs
        why = f"\n<i>owner: {html.escape(ddgsearch.last_error or 'unknown')}</i>" if m.from_user and m.from_user.id == _gs().owner_id else ""
        return await m.reply("😕 No results right now (the free search is sometimes busy). Try again in a minute." + why)
    await m.reply(text, disable_web_page_preview=True)


@router.message(Command("news"))
async def news_cmd(m: Message, command: CommandObject):
    topic = (command.args or "").strip()
    if not topic or len(topic) > 80:
        return await m.reply("📰 <code>/news cricket</code> · <code>/news technology</code> · <code>/news India</code>")
    if not await _cool(m, 5):
        return
    try:
        raws = await webtools.news_sources(topic)
    except Exception:
        log.exception("news failed")
        return await m.reply("⚠️ The news feed isn't reachable right now. Try again in a minute.")
    items, seen = [], set()
    for raw in raws:
        for item in U.parse_news(raw or b"", 20):
            key = item["title"].strip().lower()
            if key not in seen:
                seen.add(key)
                items.append(item)
    items = items[:20]
    if not items:                                                     # the RSS feeds had nothing: try DuckDuckGo news
        rows = await ddgsearch.news(topic)
        text = U.search_text(topic, rows, "news") if rows else ""
        if text:
            return await m.reply(text, disable_web_page_preview=True)
    if not items:
        return await m.reply(f"🤷 No headlines found for <b>{html.escape(topic[:40])}</b>.", disable_web_page_preview=True)
    per = 4
    pages = [U.news_text(topic, items[i:i + per], i // per, (len(items) + per - 1) // per)
             for i in range(0, len(items), per)]
    token = await paging.store("news", pages)
    await m.reply(pages[0], reply_markup=paging.markup(lambda p: f"nw:{token}:{p}", 0, len(pages)),
                  disable_web_page_preview=True)


@router.callback_query(F.data.startswith("nw:"))
async def news_page_cb(cb: CallbackQuery):
    if not cb.message:
        return await cb.answer()
    try:
        _, token, page_s = (cb.data or "").split(":", 2)
        page = int(page_s)
    except (ValueError, AttributeError):
        return await cb.answer("This page expired. Send /news again.", show_alert=True)
    pages = await paging.load("news", token)
    if not pages:
        return await cb.answer("This page expired. Send /news again.", show_alert=True)
    page = max(0, min(page, len(pages) - 1))
    try:
        await cb.message.edit_text(pages[page], reply_markup=paging.markup(lambda p: f"nw:{token}:{p}", page, len(pages)),
                                   disable_web_page_preview=True)
    except Exception:
        log.exception("news page edit failed")
        return await cb.answer("Could not open that page. Send /news again.", show_alert=True)
    await cb.answer()


# ------------------------------------------------------------------ /onthisday
@router.message(Command("onthisday", "todayinhistory"))
async def onthisday_cmd(m: Message):
    if not await _cool(m, 5):
        return
    try:
        events = await webtools.onthisday()
    except Exception:
        log.exception("onthisday failed")
        return await m.reply("⚠️ The history feed isn't reachable right now. Try again in a minute.")
    from services.arcade import today_ist
    day = today_ist()
    text = T.onthisday_text(f"{day.day:02d} {day.strftime('%B')}", events or [])
    await m.reply(text or "🤷 No verified events found for today.", disable_web_page_preview=True)


# ------------------------------------------------------------------ /drug
@router.message(Command("drug", "medicine"))
async def drug_cmd(m: Message, command: CommandObject):
    name = (command.args or (m.reply_to_message.text if m.reply_to_message and m.reply_to_message.text else "")).strip()
    if not name:
        return await m.reply("💊 Type a medicine name:\n<code>/drug tylenol</code>\n<code>/drug metformin</code>")
    if len(name) > 80:
        return await m.reply("❌ That medicine name is too long. Try the brand or generic name only.")
    if not await _cool(m, 5):
        return
    try:
        data = await webtools.drug(name)
    except Exception:
        log.exception("drug lookup failed")
        return await m.reply("⚠️ The FDA label service isn't reachable right now. Try again in a minute.")
    text = T.drug_text(data) if data else None
    await m.reply(text or f"🤷 No FDA label found for <b>{html.escape(name[:80])}</b>. Try the generic name (e.g. acetaminophen).",
                  disable_web_page_preview=True)


# ------------------------------------------------------------------ /livetest (owner)
@router.message(Command("livetest"))
async def livetest_cmd(m: Message):
    """Owner-only: asks every live source (fact, riddle, truth, dare, joke, fortune, horoscope, compliment, roast) and shows what worked and why not."""
    from config import get_settings
    if not m.from_user or m.from_user.id != get_settings().owner_id:
        return
    wait = await m.reply("🔎 Testing the live sources…")
    rows = await webtools.probe_live()
    try:
        rows += await webtools.probe_extra()                     # Apify tokens, Instagram mirrors, cobalt, /getsong accounts
    except Exception as e:  # noqa: BLE001
        rows.append(("extra checks", f"❌ {type(e).__name__}: {str(e)[:60]}"))
    chunks, cur = [], ""
    for n, r in rows:
        line = f"{n}: {r}\n"
        if len(cur) + len(line) > 3800:
            chunks.append(cur)
            cur = ""
        cur += line
    chunks.append(cur)
    await wait.edit_text(chunks[0].rstrip(), parse_mode=None)
    for c in chunks[1:]:
        await m.answer(c.rstrip(), parse_mode=None)
