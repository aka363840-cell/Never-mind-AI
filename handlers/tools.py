"""🧰 Tools: dictionary, currency, weather, wiki, reader, QR, shortener, TTS, air, sun, time, crypto, country, Pokémon, anime, books, recipes, earthquakes, fonts and stickers."""
from __future__ import annotations

import asyncio
import html
import os
import logging
from io import BytesIO

from aiogram import BaseMiddleware, Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, CallbackQuery, Message

import shutil

from aiogram.types import FSInputFile

from services import insta as insta_svc, webtools
from services.kv import kv
from utils import paging
from utils import stextfmt as S
from utils import toolsfmt as T
from utils import insta as insta_u
from utils.langs import LANGS, resolve

log = logging.getLogger(__name__)
router = Router()


@router.message(Command("meaning", "define"))
async def meaning_cmd(m: Message, command: CommandObject):
    word = (command.args or (m.reply_to_message.text if m.reply_to_message and m.reply_to_message.text else "")).strip()
    if not word or len(word) > 60:
        return await m.reply("📖 Type the word or expression you want to search:\n<code>/meaning serendipity</code>")
    try:
        data = await webtools.define(word)
    except Exception:
        log.exception("meaning lookup failed")
        return await m.reply("⚠️ The dictionary isn't reachable right now. Try again in a minute.")
    text = T.meaning_text(word, data) if data else None
    await m.reply(text or f"🤷 I couldn't find <b>{html.escape(word[:60])}</b> in the dictionary. Check the spelling?")


@router.message(Command("solve"))
async def solve_cmd(m: Message, command: CommandObject):
    """Step-by-step maths: /solve <problem>  (or reply to a message with the problem). Own Groq key, long answers."""
    from services import solver
    q = (command.args or "").strip()
    if not q and m.reply_to_message:
        q = (m.reply_to_message.text or m.reply_to_message.caption or "").strip()
    if not q:
        return await m.reply("🧮 <b>Maths solver</b> - every step shown\n<code>/solve integrate sin(x)^2 dx</code>\n"
                             "<code>/solve sin(2x) = cos(x), find all x</code>\nOr reply to a message with the problem and send /solve.")
    if len(q) > 1200:
        return await m.reply("❌ That is too long. Send one problem at a time (up to 1200 characters).")
    if not solver.configured():
        return await m.reply("🧮 /solve is not switched on yet. The owner has to set <code>SOLVE_GROQ_API_KEY</code>.")
    uid = m.from_user.id if m.from_user else 0
    if not await kv.set_nx(f"solve:{uid}", 15):
        return await m.reply("⏳ One problem at a time - wait a few seconds and send it again.")
    cap = int(os.getenv("SOLVE_DAILY", "20") or 20)
    if cap and await kv.incr_window(f"solvecap:{uid}", 86400) > cap:
        return await m.reply(f"⏳ You used your {cap} solves for today. Come back tomorrow.")
    wait = await m.reply("🧮 Solving step by step… this can take up to a minute.")
    try:
        text = await solver.solve(q)
    except solver.SolveError as e:
        try:
            await wait.edit_text(html.escape(str(e)) if not str(e).startswith(("🧮", "⏳", "⚠️")) else str(e))
        except Exception:
            await m.reply(str(e))
        return
    except Exception:
        log.exception("solve failed")
        return await wait.edit_text("⚠️ Something went wrong while solving. Try again in a minute.")
    body = html.escape(text)
    body = body[:3900] if len(body) > 3900 else body
    try:
        await wait.edit_text(f"🧮 <b>Solution</b>\n\n{body}")
    except Exception:
        await m.reply(f"🧮 <b>Solution</b>\n\n{body}")


@router.message(Command("convert", "currency"))
async def convert_cmd(m: Message, command: CommandObject):
    from utils import units
    u = units.parse(command.args or "")
    if u and units.find_unit(u[1]) and units.find_unit(u[2]):          # units first: /convert 10 km mi, /convert 100 f c
        r = units.text(*u)
        return await m.reply(r or "❌ Those two units measure different things (for example km and kg).")
    p = T.parse_convert(command.args or "")
    if not p:
        return await m.reply("💱 <b>Converter</b> - money and units\n<code>/convert 1 USD INR</code>\n<code>/convert 10 km mi</code> · <code>/convert 100 f c</code> · <code>/convert 5 kg lb</code>\n"
                             "Units: length, weight, volume, area, speed, data (KB/MB/GB), time, temperature.")
    amount, a, b = p
    try:
        r = await webtools.rate(a, b)
    except Exception:
        log.exception("rate lookup failed")
        return await m.reply("⚠️ The exchange rates aren't reachable right now. Try again in a minute.")
    if r is None:
        return await m.reply(f"❌ I don't know the currency <b>{a}</b> or <b>{b}</b>. Use 3-letter codes like USD, INR, EUR.")
    await m.reply(T.convert_text(amount, a, b, r))


# ------------------------------------------------------------------ zero-key web tools
@router.message(Command("weather", "forecast"))
async def weather_cmd(m: Message, command: CommandObject):
    city = (command.args or "").strip()
    if not city:
        return await m.reply("🌦 <b>Weather</b>\nSend a city name:\n<code>/weather Mumbai</code>")
    if len(city) > 100:
        return await m.reply("❌ That city name is too long. Try a shorter one.")
    try:
        d = await webtools.weather(city)
    except Exception:
        log.exception("weather lookup failed")
        return await m.reply("⚠️ The weather service isn't reachable right now. Try again in a minute.")
    if not d:
        return await m.reply(f"🤷 I couldn't find <b>{html.escape(city[:100])}</b>. Check the spelling or try a nearby city.")
    await m.reply(T.weather_text(d), disable_web_page_preview=True)


@router.message(Command("wiki", "wikipedia"))
async def wiki_cmd(m: Message, command: CommandObject):
    topic = (command.args or "").strip()
    if not topic:
        return await m.reply("📚 <b>Wikipedia</b>\nSend a topic:\n<code>/wiki Albert Einstein</code>")
    if len(topic) > 200:
        return await m.reply("❌ That topic is too long. Try a shorter one.")
    try:
        d = await webtools.wiki_full(topic)
    except Exception:
        log.exception("wiki full lookup failed")
        d = None
    parts = T.wiki_full_chunks(d) if d else None
    if not parts:
        try:
            summary = await webtools.wiki(topic)
        except Exception:
            log.exception("wiki lookup failed")
            return await m.reply("⚠️ Wikipedia isn't reachable right now. Try again in a minute.")
        text = T.wiki_text(summary) if summary else None
        if not text:
            return await m.reply(f"🤷 I couldn't find a Wikipedia page for <b>{html.escape(topic[:200])}</b>. Check the spelling or try another name.")
        return await m.reply(text, disable_web_page_preview=True)
    token = await paging.store("wiki", parts)
    await m.reply(parts[0], reply_markup=paging.markup(lambda p: f"wk:{token}:{p}", 0, len(parts)),
                  disable_web_page_preview=True)


@router.callback_query(F.data.startswith("wk:"))
async def wiki_page_cb(cb: CallbackQuery):
    if not cb.message:
        return await cb.answer()
    try:
        _, token, page_s = (cb.data or "").split(":", 2)
        page = int(page_s)
    except (ValueError, AttributeError):
        return await cb.answer("This page expired. Send /wiki again.", show_alert=True)
    parts = await paging.load("wiki", token)
    if not parts:
        return await cb.answer("This page expired. Send /wiki again.", show_alert=True)
    page = max(0, min(page, len(parts) - 1))
    try:
        await cb.message.edit_text(parts[page], reply_markup=paging.markup(lambda p: f"wk:{token}:{p}", page, len(parts)),
                                   disable_web_page_preview=True)
    except Exception:
        log.exception("wiki page edit failed")
        return await cb.answer("Could not open that page. Send /wiki again.", show_alert=True)
    await cb.answer()


@router.message(Command("read", "reader"))
async def read_cmd(m: Message, command: CommandObject):
    url = (command.args or "").strip()
    if not url:
        return await m.reply("📄 <b>Read a page</b>\nSend a full link:\n<code>/read https://example.com/article</code>")
    if not T.valid_http_url(url):
        return await m.reply("❌ Send a full http:// or https:// link (up to 2000 characters).")
    try:
        wait = await m.reply("⏳ Reading that page…")
    except Exception:
        return
    try:
        full = await webtools.read(url)
    except Exception:
        log.exception("read failed")
        full = None
    if not full:
        try:
            await wait.edit_text("❌ I couldn't read that page. It may be private, blocked, or the reader is busy right now.")
        except Exception:
            pass
        return
    limit = 40000
    truncated = len(full) > limit
    parts = T.chunks(full[:limit], 4000)
    try:
        await wait.delete()
    except Exception:
        pass
    for i, part in enumerate(parts, 1):
        prefix = f"Part {i}/{len(parts)}\n\n" if len(parts) > 1 else ""
        await m.reply(prefix + part, parse_mode=None, disable_web_page_preview=True)
    if truncated:
        await m.reply("… (truncated at 40,000 characters)")


@router.message(Command("qr", "qrcode"))
async def qr_cmd(m: Message, command: CommandObject):
    text = (command.args or "").strip()
    if not text:
        return await m.reply("🔳 <b>QR code</b>\nSend the text or link:\n<code>/qr https://example.com</code>")
    if len(text) > 1200:
        return await m.reply("❌ That text is too long for a QR code. Keep it under 1200 characters.")
    try:
        png = await webtools.qr_png(text)
    except Exception:
        log.exception("qr generation failed")
        return await m.reply("⚠️ The QR service isn't reachable right now. Try again in a minute.")
    if not png:
        return await m.reply("❌ I couldn't make that QR code. Try a shorter text.")
    await m.reply_photo(BufferedInputFile(png, "qr.png"), caption="🔳 QR code")


@router.message(Command("short", "shorten"))
async def short_cmd(m: Message, command: CommandObject):
    url = (command.args or "").strip()
    if not url and m.reply_to_message:
        url = (m.reply_to_message.text or m.reply_to_message.caption or "").strip()
    if not url:
        return await m.reply("🔗 <b>Shorten a link</b>\nSend a full URL:\n<code>/short https://example.com/very/long/link</code>")
    if not T.valid_http_url(url):
        return await m.reply("❌ Send a full http:// or https:// link (up to 2000 characters).")
    try:
        short = await webtools.shorten(url)
    except Exception:
        log.exception("shorten failed")
        return await m.reply("⚠️ The shortener isn't reachable right now. Try again in a minute.")
    if not short:
        return await m.reply("❌ I couldn't shorten that link. Check it and try again.")
    await m.reply(f"🔗 <b>Short link:</b>\n<code>{html.escape(short)}</code>", disable_web_page_preview=True)


@router.message(Command("tts", "speak"))
async def tts_cmd(m: Message, command: CommandObject):
    text = (command.args or "").strip()
    if not text and m.reply_to_message:
        text = (m.reply_to_message.text or m.reply_to_message.caption or "").strip()
    if not text:
        return await m.reply("🔊 <b>Text to speech</b>\nSend text:\n<code>/tts Hello, this is Ella</code>\nOr reply to a message with /tts.")
    if len(text) > 1000:
        return await m.reply("❌ That text is too long. Keep it under 1000 characters.")
    try:
        wait = await m.reply("🔊 Making audio…")
    except Exception:
        return
    try:
        mp3 = await webtools.google_tts(text)
    except Exception:
        log.exception("tts failed")
        mp3 = None
    if not mp3:
        try:
            await wait.edit_text("❌ I couldn't make the audio. Try a shorter text or try again in a minute.")
        except Exception:
            pass
        return
    try:
        await wait.delete()
    except Exception:
        pass
    try:
        await m.reply_audio(BufferedInputFile(mp3, "tts.mp3"), title="Text to speech", performer="Ella")
    except Exception:
        log.exception("tts send failed")
        await m.reply("❌ I made the audio but couldn't send it. Try again.")


async def _free_info(m: Message, args: str, name: str, title: str, example: str, fetch, fmt, not_found: str):
    q = (args or "").strip()
    if not q:
        return await m.reply(f"{title}\n<code>/{name} {html.escape(example)}</code>")
    try:
        data = await fetch(q)
    except Exception:
        log.exception("%s failed", name)
        return await m.reply("⚠️ That service isn't reachable right now. Try again in a minute.")
    text = fmt(data) if data else None
    if not text:
        return await m.reply(not_found)
    await m.reply(text, disable_web_page_preview=True)


@router.message(Command("air"))
async def air_cmd(m: Message, command: CommandObject):
    await _free_info(m, command.args, "air", "🌬 <b>Air quality</b>", "<city>", webtools.air_quality, T.air_text,
                     "❌ I couldn't find that city or its air-quality data.")


@router.message(Command("sun"))
async def sun_cmd(m: Message, command: CommandObject):
    await _free_info(m, command.args, "sun", "🌅 <b>Sunrise &amp; sunset</b>", "<city>", webtools.sun_times, T.sun_text,
                     "❌ I couldn't find that city.")


@router.message(Command("time"))
async def time_cmd(m: Message, command: CommandObject):
    await _free_info(m, command.args, "time", "🕒 <b>World clock</b>", "<city>", webtools.world_clock, T.clock_text,
                     "❌ I couldn't find that city.")


@router.message(Command("crypto"))
async def crypto_cmd(m: Message, command: CommandObject):
    await _free_info(m, command.args, "crypto", "🪙 <b>Crypto price</b>", "<coin>", webtools.crypto, T.crypto_text,
                     "❌ I couldn't find that coin. Try a name or symbol like bitcoin / btc.")


@router.message(Command("country"))
async def country_cmd(m: Message, command: CommandObject):
    await _free_info(m, command.args, "country", "🌍 <b>Country info</b>", "<name>", webtools.country_info, T.country_text,
                     "❌ I couldn't find that country.")


@router.message(Command("pokemon"))
async def pokemon_cmd(m: Message, command: CommandObject):
    await _free_info(m, command.args, "pokemon", "⚡ <b>Pokémon info</b>", "<name>", webtools.pokemon, T.pokemon_text,
                     "❌ I couldn't find that Pokémon.")


@router.message(Command("anime"))
async def anime_cmd(m: Message, command: CommandObject):
    await _free_info(m, command.args, "anime", "🎬 <b>Anime info</b>", "<title>", webtools.anime, T.anime_text,
                     "❌ I couldn't find that anime.")


@router.message(Command("book"))
async def book_cmd(m: Message, command: CommandObject):
    await _free_info(m, command.args, "book", "📚 <b>Book search</b>", "<title>", webtools.book, T.book_text,
                     "❌ I couldn't find that book.")


@router.message(Command("recipe"))
async def recipe_cmd(m: Message, command: CommandObject):
    await _free_info(m, command.args, "recipe", "🍽 <b>Recipe search</b>", "<dish>", webtools.recipe, T.recipe_text,
                     "❌ I couldn't find that recipe.")


@router.message(Command("earthquake"))
async def earthquake_cmd(m: Message):
    try:
        data = await webtools.earthquakes()
    except Exception:
        log.exception("earthquake failed")
        return await m.reply("⚠️ The earthquake feed isn't reachable right now. Try again in a minute.")
    text = T.earthquake_text(data) if data else None
    if not text:
        return await m.reply("❌ I couldn't load the earthquake feed.")
    await m.reply(text, disable_web_page_preview=True)


# ------------------------------------------------------------------ /font
@router.message(Command("font", "fonts"))
async def font_cmd(m: Message, command: CommandObject):
    from utils import fonts
    src = m.reply_to_message
    text = (command.args or (src.text or src.caption or "" if src else "")).strip()[:60]
    if not text:
        await m.reply(f"🔤 <b>Fonts</b> - {len(fonts.STYLES)} styles\nUsage: <code>/font your text</code> (or reply to a message with /font)", parse_mode="HTML")
        return
    for part in fonts.render_all(text):
        await m.reply(part, parse_mode=None)


# ------------------------------------------------------------------ /stext
@router.message(Command("stext", "stictext", "stickertext", "textsticker"))
async def stext_cmd(m: Message, bot: Bot, command: CommandObject):
    rep = m.reply_to_message
    st = rep.sticker if rep and rep.sticker else None
    if st is None:
        await m.reply("🎨 Reply to a sticker with <code>/stext your text [black|white] [top|middle|bottom]</code>.")
        return
    tokens = (command.args or "").split()
    pos, color = "top", "black"
    if tokens and tokens[-1].lower() in ("top", "middle", "bottom", "center"):
        pos = "middle" if tokens[-1].lower() == "center" else tokens[-1].lower()
        tokens.pop()
    if tokens and tokens[-1].lower() in ("black", "white"):
        color = tokens[-1].lower()
        tokens.pop()
    text = " ".join(tokens).strip()[:100]
    if not text:
        await m.reply("✍️ Use: <code>/stext your text [black|white] [top|middle|bottom]</code> (reply to a sticker).")
        return
    try:
        buf = BytesIO()
        await bot.download(st.file_id, destination=buf)
        data = buf.getvalue()
    except Exception:
        log.warning("stext: download failed", exc_info=True)
        await m.reply("⚠️ Couldn't download that sticker. Try again.")
        return
    try:
        if st.is_animated:
            out, name = S.render_tgs(data, text, color, pos), "stext.webm"
        elif st.is_video:
            out, name = S.render_webm(data, text, color, pos), "stext.webm"
        else:
            out, name = S.to_webp(S.render_image(data, text, color, pos)), "stext.webp"
    except Exception:
        log.exception("stext: render failed")
        out = None
    if out:
        try:
            await m.reply_sticker(BufferedInputFile(out, name))
            return
        except Exception:
            log.warning("stext: sticker send failed, sending file", exc_info=True)
            await m.reply_document(BufferedInputFile(out, name))
            return
    if (st.is_animated or st.is_video) and st.thumbnail:      # renderer missing: draw on the still thumbnail
        try:
            buf = BytesIO()
            await bot.download(st.thumbnail.file_id, destination=buf)
            png = S.render_image(buf.getvalue(), text, color, pos)
            await m.reply_photo(BufferedInputFile(png, "stext.png"))
            return
        except Exception:
            log.warning("stext: thumbnail fallback failed", exc_info=True)
    await m.reply("⚠️ Couldn't write on that sticker right now.")


@router.message(Command("tr", "translate"))
async def translate_cmd(m: Message, command: CommandObject):
    parts = (command.args or "").split(None, 1)
    lang = resolve(parts[0]) if parts else None
    src = (parts[1] if len(parts) > 1 else "") or ((m.reply_to_message.text or m.reply_to_message.caption or "") if m.reply_to_message else "")
    if not lang or not src.strip():
        return await m.reply("🌐 <b>Translate</b>\nReply to a message with <code>/tr hindi</code> (or a code like <code>/tr hi</code>),\nor <code>/tr odia good morning</code>.")
    try:
        r = await webtools.translate(src.strip(), lang)
    except Exception:
        log.exception("translate failed")
        return await m.reply("⚠️ The translator isn't reachable right now. Try again in a minute.")
    if not r:
        return await m.reply("❌ I couldn't translate that - the translator may be busy or blocked right now, try again in a minute.")
    text, detected = r
    await m.reply(f"🌐 <b>{html.escape(LANGS.get(detected.split('-')[0], detected))} → {LANGS[lang]}</b>\n\n{html.escape(text)}")


CAP, CAP_WINDOW = int(os.getenv("DL_DAILY", "0") or 0), 86400      # downloads per user per day; 0 = no limit (set DL_DAILY=N to bring a limit back)
_slots = asyncio.Semaphore(2)               # at most 2 downloads at the same time on the server
_busy: set[int] = set()                     # users with a download running (one at a time each)
_tasks: set = set()


DL_DELETE_MIN = float(os.getenv("DL_DELETE_MIN", "10") or 10)     # downloaded videos / photos delete themselves after this many minutes (0 = keep)


def _expire_media(bot, chat_id: int, ids: list[int]) -> None:
    """Group or DM: the downloaded media is removed after DL_DELETE_MIN minutes and one short copyright note takes its place."""
    if not DL_DELETE_MIN or not ids:
        return

    async def _later():
        await asyncio.sleep(DL_DELETE_MIN * 60)
        gone = False
        for i in ids:
            try:
                await bot.delete_message(chat_id, i)
                gone = True
            except Exception:
                pass
        if gone:
            try:
                await bot.send_message(chat_id, "🗑 Removed (copyright / keeping the chat clean). Send the link again to download it again.", parse_mode=None)
            except Exception:
                pass
    t = asyncio.create_task(_later())
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


async def _send_media(m: Message, site: str, url: str) -> None:
    wait = None
    try:
        wait = await m.reply("⏳ Downloading…")
    except Exception:
        return                                              # the message is gone (e.g. a protection deleted it): nothing to answer
    folder = insta_svc.tmpdir()
    try:
        async with _slots:
            files = await insta_svc.fetch_media(url, site, folder)
        sent = []
        for f in files:
            if f.kind == "photo" and os.path.getsize(f.path) <= 10 * 1024 * 1024:
                sent.append(await m.reply_photo(FSInputFile(f.path), caption="📥 via Ella"))
            elif f.kind == "photo":
                sent.append(await m.reply_document(FSInputFile(f.path), caption="📥 via Ella"))
            else:
                sent.append(await m.reply_video(FSInputFile(f.path), caption="📥 via Ella", supports_streaming=True))
        await wait.delete()
        _expire_media(m.bot, m.chat.id, [x.message_id for x in sent])
    except insta_svc.InstaError as e:
        log.warning("download failed (%s): %s", site, e)
        low = str(e).lower()
        why = ("This post is private or restricted (age / region / audience), so I can't reach it." if any(k in low for k in ("certain audiences", "private", "login required", "age-restricted", "not available in your"))
               else "The post must be public, and some sites block bots at times.")
        await wait.edit_text("❌ I couldn't download that. " + why + " Try again in a minute.")
    except Exception:
        log.exception("download failed")
        try:
            await wait.edit_text("❌ I couldn't download that. Try again later.")
        except Exception:
            pass
    finally:
        shutil.rmtree(folder, ignore_errors=True)


async def _start_download(m: Message, site: str, url: str, announce_cap: bool) -> None:
    uid = m.from_user.id
    if uid in _busy:
        if announce_cap:
            await m.reply("⏳ Your previous download is still running - wait for it to finish.")
        return
    n = await kv.incr_window(f"dl:{uid}", CAP_WINDOW) if CAP else 0
    if CAP and n > CAP:
        if announce_cap or n == CAP + 1:
            await m.reply(f"🚦 Limit reached: {CAP} downloads per day for each person. Try again tomorrow.")
        return
    _busy.add(uid)
    try:
        await _send_media(m, site, url)
    finally:
        _busy.discard(uid)


@router.message(Command("dl", "download"))
async def dl_cmd(m: Message, command: CommandObject):
    src = m.reply_to_message
    found = insta_u.find_link(command.args or "") or insta_u.find_link((src.text or src.caption or "") if src else "")
    if not found or m.from_user is None:
        return await m.reply("📥 <b>Download a video or photo</b>\nSend a public link from Instagram, YouTube, Facebook, Pinterest, TikTok or X:\n<code>/dl https://www.instagram.com/reel/…</code>\n"
                             "Or just paste the link in a group - no command needed.")
    await _start_download(m, *found, announce_cap=True)


class LinkMiddleware(BaseMiddleware):
    """Outer middleware (the core middleware drops unaddressed group chatter): a supported link pasted in a group or in a DM is downloaded without any command.
    Never blocks or changes the message; the download runs in the background."""

    async def __call__(self, handler, event, data):
        try:
            if isinstance(event, Message) and event.chat.type in ("group", "supergroup", "private") and event.from_user and not event.from_user.is_bot:
                text = event.text or event.caption or ""
                if text and not text.startswith("/"):
                    found = insta_u.find_link(text)
                    if found:
                        t = asyncio.create_task(_start_download(event, *found, announce_cap=False))
                        _tasks.add(t)
                        t.add_done_callback(_tasks.discard)
        except Exception:
            log.exception("link middleware error")
        return await handler(event, data)
