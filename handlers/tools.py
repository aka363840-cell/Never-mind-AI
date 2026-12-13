"""🧰 Tools: /meaning <word> · /convert <amount> <from> <to> · /font <text> · /stext <text>."""
from __future__ import annotations

import asyncio
import html
import os
import logging
from io import BytesIO

from aiogram import BaseMiddleware, Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, Message

import shutil

from aiogram.types import FSInputFile

from services import insta as insta_svc, webtools
from services.kv import kv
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
    p = T.parse_convert(command.args or "")
    if not p:
        return await m.reply("💱 <b>Currency converter</b>\n<code>/convert 1 USD INR</code>\nOutput: <i>1.0 USD = 83.2 INR</i>")
    amount, a, b = p
    try:
        r = await webtools.rate(a, b)
    except Exception:
        log.exception("rate lookup failed")
        return await m.reply("⚠️ The exchange rates aren't reachable right now. Try again in a minute.")
    if r is None:
        return await m.reply(f"❌ I don't know the currency <b>{a}</b> or <b>{b}</b>. Use 3-letter codes like USD, INR, EUR.")
    await m.reply(T.convert_text(amount, a, b, r))


# ------------------------------------------------------------------ /font
def _font_table(upper: int, lower: int | None = None, digits: int | None = None) -> dict[str, str]:
    table = {chr(65 + i): chr(upper + i) for i in range(26)}
    table.update({chr(97 + i): chr((upper if lower is None else lower) + i) for i in range(26)})
    if digits is not None:
        table.update({str(i): chr(digits + i) for i in range(10)})
    return table


_SMALL_CAPS = dict(zip("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ"))
_SMALL_CAPS.update({k.upper(): v for k, v in list(_SMALL_CAPS.items())})
FONT_STYLES: list[tuple[str, dict[str, str]]] = [
    ("Bold", _font_table(0x1D400, 0x1D41A, 0x1D7CE)),
    ("Bold italic", _font_table(0x1D468, 0x1D482)),
    ("Sans", _font_table(0x1D5A0, 0x1D5BA)),
    ("Sans bold", _font_table(0x1D5D4, 0x1D5EE)),
    ("Sans italic", _font_table(0x1D608, 0x1D622)),
    ("Sans bold italic", _font_table(0x1D63C, 0x1D656)),
    ("Monospace", _font_table(0x1D670, 0x1D68A, 0x1D7F6)),
    ("Circled", _font_table(0x24B6, 0x24D0)),
    ("Squared", _font_table(0x1F130)),
    ("Negative circled", _font_table(0x1F150)),
    ("Parenthesized", _font_table(0x1F110, 0x249C)),
    ("Fullwidth", _font_table(0xFF21, 0xFF41, 0xFF10)),
    ("Small caps", _SMALL_CAPS),
]


@router.message(Command("font"))
async def font_cmd(m: Message, command: CommandObject):
    text = (command.args or "").strip()[:120]
    if not text:
        await m.reply("🔤 <b>Fonts</b>\nUsage: <code>/font your text</code>", parse_mode="HTML")
        return
    out = "\n\n".join(f"{name}:\n{''.join(table.get(ch, ch) for ch in text)}" for name, table in FONT_STYLES)
    await m.reply("🔤 Fonts\n\n" + out, parse_mode=None)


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


CAP, CAP_WINDOW = 5, 86400                   # downloads per user per day (command + auto-links together)
_slots = asyncio.Semaphore(2)               # at most 2 downloads at the same time on the server
_busy: set[int] = set()                     # users with a download running (one at a time each)
_tasks: set = set()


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
        for f in files:
            if f.kind == "photo" and os.path.getsize(f.path) <= 10 * 1024 * 1024:
                await m.reply_photo(FSInputFile(f.path), caption="📥 via Ella")
            elif f.kind == "photo":
                await m.reply_document(FSInputFile(f.path), caption="📥 via Ella")
            else:
                await m.reply_video(FSInputFile(f.path), caption="📥 via Ella", supports_streaming=True)
        await wait.delete()
    except insta_svc.InstaError as e:
        log.warning("download failed (%s): %s", site, e)
        await wait.edit_text("❌ I couldn't download that. The post must be public, and some sites block bots at times.\n<i>" + html.escape(str(e))[:240] + "</i>")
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
    n = await kv.incr_window(f"dl:{uid}", CAP_WINDOW)
    if n > CAP:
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
    """Outer middleware (the core middleware drops unaddressed group chatter): a supported link pasted in a GROUP is downloaded without any command.
    Never blocks or changes the message; the download runs in the background."""

    async def __call__(self, handler, event, data):
        try:
            if isinstance(event, Message) and event.chat.type in ("group", "supergroup") and event.from_user and not event.from_user.is_bot:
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
