"""🧰 Tools: /meaning <word> · /convert <amount> <from> <to> · /font <text> · /stext <text>."""
from __future__ import annotations

import logging
from io import BytesIO

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, Message

from services import webtools
from utils import stextfmt as S
from utils import toolsfmt as T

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
    await m.reply(text or f"🤷 I couldn't find <b>{word[:60]}</b> in the dictionary. Check the spelling?")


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
@router.message(Command("stext", "stickertext", "textsticker"))
async def stext_cmd(m: Message, bot: Bot, command: CommandObject):
    rep = m.reply_to_message
    st = rep.sticker if rep and rep.sticker else None
    if st is None:
        await m.reply("🎨 Reply to a sticker with <code>/stext your text</code> (optional: top / middle / bottom).")
        return
    args = (command.args or "").strip()
    low = args.lower()
    pos = None
    for word in ("top", "middle", "bottom", "center"):
        if low == word or low.endswith(" " + word):
            pos = "middle" if word == "center" else word
            args = args[: len(args) - len(word)].strip()
            break
    if not args:
        await m.reply("✍️ Use: <code>/stext your text</code> (reply to a sticker).")
        return
    text = args[:100]
    if pos is None:                                  # short text in the middle, longer text at the bottom
        pos = "middle" if len(text.split()) <= 2 and len(text) <= 14 else "bottom"
    fid = st.file_id if not (st.is_animated or st.is_video) else (st.thumbnail.file_id if st.thumbnail else None)
    if not fid:
        await m.reply("😕 I couldn't read that sticker.")
        return
    try:
        buf = BytesIO()
        await bot.download(fid, destination=buf)
        data = buf.getvalue()
    except Exception:
        log.warning("stext: download failed", exc_info=True)
        await m.reply("⚠️ Couldn't download that sticker. Try again.")
        return
    try:
        png = S.render(data, text, pos)
    except Exception:
        log.exception("stext: render failed")
        await m.reply("⚠️ Couldn't write on that sticker right now.")
        return
    if st.is_animated or st.is_video:                # TGS / WebM can't be edited without a renderer: use the still thumbnail
        await m.reply_photo(BufferedInputFile(png, "stext.png"))
        return
    webp = S.to_webp(png)
    try:
        await m.reply_sticker(BufferedInputFile(webp, "stext.webp"))
    except Exception:
        log.warning("stext: sticker send failed", exc_info=True)
        await m.reply_document(BufferedInputFile(webp, "stext.webp"))
