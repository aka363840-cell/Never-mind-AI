"""🧰 Tools: /meaning <word> · /convert <amount> <from> <to>."""
from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from services import webtools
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
