"""/couple - couple of the day of this group (poster). See services/couple.py."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, Message

from handlers import waifu as wh
from services import couple as cp
from services.kv import kv
from utils import avatars, couplecard
from utils.fmt import dur, mention

log = logging.getLogger(__name__)
router = Router()
IST = timezone(timedelta(hours=5, minutes=30))


@router.message(Command("couple"))
async def couple_cmd(m: Message, bot: Bot):
    if m.chat.type not in ("group", "supergroup"):
        return await m.reply("💞 Use /couple in a group - I pick two of its members as the couple of the day.")
    try:
        await bot.send_chat_action(m.chat.id, "upload_photo")
    except Exception:
        pass
    c = await cp.today(m.chat.id, lambda uid, strict=False: wh._still_here(bot, m.chat.id, uid, strict), lambda: wh._admins(bot, m.chat.id))
    if not c:
        return await m.reply((await wh._empty_hint(bot, m)).replace("waifu", "couple"))
    day = datetime.fromtimestamp(c["ts"], IST).strftime("%Y-%m-%d")
    pct = couplecard.match_pct(c["a"], c["b"], day)
    text = (f"💞 <b>Couple of the day</b>\n\n{mention(c['a'], c['an'])} ❤️ {mention(c['b'], c['bn'])}\n"
            f"✨ <b>{pct}%</b> match\n\n<i>⏳ Next couple in {dur(cp.left(c['ts']))}</i>")
    key = f"cplfid:{m.chat.id}:{int(c['ts'])}"
    fid = await kv.get(key)
    try:
        if fid:
            await m.reply_photo(fid, caption=text)
            return
        pics = await avatars.fetch(bot, [c["a"], c["b"]])
        jpg = couplecard.render(c["an"], c["bn"], pics.get(c["a"]), pics.get(c["b"]), pct,
                                datetime.fromtimestamp(c["ts"], IST).strftime("%-d %B %Y"), seed=c["a"] + c["b"])
        sent = await m.reply_photo(BufferedInputFile(jpg, "couple.jpg"), caption=text)
        if sent.photo:
            await kv.put(key, sent.photo[-1].file_id, cp.left(c["ts"]) + 60)
    except Exception:
        log.exception("couple poster failed")
        await m.reply(text)
