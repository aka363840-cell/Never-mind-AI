"""/weather /wiki /read /qr — public HTTP utilities, no API key, no AI."""
from __future__ import annotations

import html
import logging

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, Message

from services import webtools

log = logging.getLogger(__name__)
router = Router()


@router.message(Command("weather"))
async def weather_cmd(m: Message, command: CommandObject):
    city = (command.args or "").strip()
    if not city:
        return await m.reply("🌤 <b>Weather</b>\n<code>/weather London</code> · <code>/weather Mumbai</code>")
    try:
        data = await webtools.weather(city)
    except Exception:
        log.exception("weather failed")
        return await m.reply("⚠️ Weather service isn't reachable right now. Try again in a minute.")
    if not data:
        return await m.reply(f"❌ Couldn't find a place called <b>{html.escape(city[:60])}</b>. Check the spelling?")
    place = data["name"] + (f", {data['country']}" if data.get("country") else "")
    await m.reply(
        f"🌤 <b>{html.escape(place)}</b>\n"
        f"Temperature: <b>{data['temp']}{html.escape(str(data.get('unit') or '°C'))}</b>\n"
        f"Wind: <b>{data['wind']} {html.escape(str(data.get('wind_unit') or 'km/h'))}</b>"
    )


@router.message(Command("wiki", "wikipedia"))
async def wiki_cmd(m: Message, command: CommandObject):
    topic = (command.args or "").strip()
    if not topic:
        return await m.reply("📚 <b>Wikipedia</b>\n<code>/wiki Albert Einstein</code>")
    try:
        data = await webtools.wiki_summary(topic)
    except Exception:
        log.exception("wiki failed")
        return await m.reply("⚠️ Wikipedia isn't reachable right now. Try again in a minute.")
    if not data:
        return await m.reply(f"❌ No Wikipedia page found for <b>{html.escape(topic[:60])}</b>.")
    extract = data["extract"]
    if len(extract) > 3500:
        extract = extract[:3500].rstrip() + "…"
    link = data.get("url") or ""
    body = f"📚 <b>{html.escape(data['title'])}</b>\n\n{html.escape(extract)}"
    if link:
        body += f'\n\n<a href="{html.escape(link)}">Read more</a>'
    await m.reply(body, disable_web_page_preview=True)


@router.message(Command("read"))
async def read_cmd(m: Message, command: CommandObject):
    url = (command.args or "").strip()
    if not url and m.reply_to_message:
        url = (m.reply_to_message.text or m.reply_to_message.caption or "").strip()
    if not url:
        return await m.reply("📖 <b>Read article</b>\n<code>/read https://example.com/article</code>")
    wait = await m.reply("⏳ Reading…")
    try:
        text = await webtools.read_url(url)
    except Exception:
        log.exception("read failed")
        text = None
    if not text:
        try:
            await wait.edit_text("❌ Couldn't extract text from that URL.")
        except Exception:
            await m.reply("❌ Couldn't extract text from that URL.")
        return
    chunks = []
    rest = text
    while rest:
        if len(rest) <= 3900:
            chunks.append(rest)
            break
        cut = rest.rfind("\n", 0, 3900)
        if cut < 1000:
            cut = 3900
        chunks.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
        if len(chunks) >= 8:
            chunks[-1] = chunks[-1][:3800] + "\n\n… (truncated)"
            break
    try:
        await wait.delete()
    except Exception:
        pass
    for i, ch in enumerate(chunks):
        prefix = f"📖 <b>Part {i + 1}/{len(chunks)}</b>\n\n" if len(chunks) > 1 else "📖\n"
        await m.reply(prefix + html.escape(ch))


@router.message(Command("qr", "qrcode"))
async def qr_cmd(m: Message, command: CommandObject):
    text = (command.args or "").strip()
    if not text and m.reply_to_message:
        text = (m.reply_to_message.text or m.reply_to_message.caption or "").strip()
    if not text:
        return await m.reply("📱 <b>QR code</b>\n<code>/qr https://example.com</code> · <code>/qr hello world</code>")
    if len(text) > 800:
        return await m.reply("❌ Text is too long for a QR (max ~800 characters).")
    try:
        png = await webtools.qr_png(text)
    except Exception:
        log.exception("qr failed")
        png = None
    if not png:
        return await m.reply("❌ Couldn't generate that QR code right now.")
    await m.reply_photo(BufferedInputFile(png, "qr.png"), caption="📱 QR")
