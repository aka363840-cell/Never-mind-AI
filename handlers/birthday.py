from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from database.models import User
from services import birthdays as B
from services.errors import GameError

router = Router()


@router.message(Command("birthday", "bday"))
async def birthday_cmd(m: Message, command: CommandObject, db_user: User):
    arg = (command.args or "").strip()
    if arg.lower() in ("clear", "remove", "off"):
        done = await B.clear(db_user.id)
        return await m.reply("🗑 Birthday removed." if done else "You haven't set a birthday.")
    if not arg:
        cur = await B.get(db_user.id)
        if cur:
            return await m.reply(f"🎂 Your birthday: <b>{B.pretty(cur)}</b>. I'll wish you in your groups and send "
                                 f"<b>{B.GIFT}</b> 💎! Change: <code>/birthday DD-MM</code> · remove: <code>/birthday clear</code>")
        return await m.reply("🎂 Tell me your birthday: <code>/birthday DD-MM</code> (e.g. 25-12). I'll wish you in your "
                             f"groups and gift <b>{B.GIFT}</b> 💎 every year! (No year needed.)")
    md = B.parse_md(arg)
    await B.set_(db_user.id, md)
    await m.reply(f"🎂 Saved: <b>{B.pretty(md)}</b>. See you then! 🥳")


async def _bd_page(chat_id: int, scope: str):
    from aiogram.types import InlineKeyboardButton as Btn, InlineKeyboardMarkup
    from utils.fmt import esc
    here = scope == "gc"
    rows = await B.upcoming(chat_id if here else None, days=366, limit=40)
    lines = [f"🎂 <b>Birthdays — {'this group' if here else 'everyone'}</b> <i>(next first)</i>\n"]
    if not rows:
        lines.append("Nobody has set a birthday yet.")
    for uid, name, md, left in rows:
        when = "🎉 <b>TODAY!</b>" if left == 0 else ("tomorrow" if left == 1 else f"in {left} days")
        lines.append(f"• {esc(name)} — {B.pretty(md)} ({when})")
    lines.append("\n➕ Add yours: <code>/birthday DD-MM</code> (e.g. /birthday 25-12)\n🎁 Wish someone: reply to them with <code>/wish</code>")
    other = Btn(text="🎂 Everyone" if here else "👥 This group only", callback_data="bd:all" if here else "bd:gc")
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=[[other]])


@router.message(Command("birthdays", "bdays"))
async def birthdays_cmd(m: Message):
    if m.chat.type == "private":
        text, markup = await _bd_page(m.chat.id, "all")
        return await m.reply(text)
    text, markup = await _bd_page(m.chat.id, "all")
    await m.reply(text, reply_markup=markup)


@router.callback_query(F.data.in_({"bd:all", "bd:gc"}))
async def birthdays_cb(cb: CallbackQuery):
    from utils.telegram import safe_answer, safe_edit
    text, markup = await _bd_page(cb.message.chat.id, cb.data.split(":")[1])
    await safe_edit(cb, text, markup)
    await safe_answer(cb)


@router.message(Command("wish"))
async def wish_cmd(m: Message, command: CommandObject, db_user: User):
    from utils.fmt import esc, mention
    from utils.targets import resolve_target
    uid, rest = await resolve_target(m, (command.args or "").split())
    if uid is None:
        raise GameError("Reply to someone (or tag them) with /wish to send a birthday wish 🎂")
    if uid == db_user.id:
        raise GameError("😄 You can't wish yourself — ask a friend!")
    from database.models import User as U
    from database.session import db
    async with db.tx() as s:
        t = await s.get(U, uid)
    name = (t.first_name if t else None) or "friend"
    md = await B.get(uid)
    from datetime import datetime
    today = md is not None and md == datetime.now(B.IST).strftime("%m-%d")
    note = " Their birthday is <b>today</b>! 🥳" if today else ""
    extra = " ".join(rest).strip()[:120]
    await m.answer(f"🎂🎉 {mention(db_user.id, db_user.first_name or 'Someone')} wishes {mention(uid, name)} a very Happy Birthday!{note}"
                   + (f"\n💌 <i>{esc(extra)}</i>" if extra else ""))
