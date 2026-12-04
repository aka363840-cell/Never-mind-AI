"""/info - who is this? Reply to someone, tag them, give @username or a numeric id (nothing = yourself): Telegram id, name, username,
role in this chat, plus their bot profile (level, record, reputation, marriage). Never shows wallets or anything private."""
from __future__ import annotations

import logging

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from database.models import User
from database.session import db
from services import admin as adm, arcade, extras
from utils.fmt import esc, num
from utils.targets import resolve_target

log = logging.getLogger(__name__)
router = Router()
ROLE = {"creator": "👑 Group owner", "administrator": "🛡 Admin", "member": "👤 Member", "restricted": "🔇 Restricted", "left": "🚪 Not in this group", "kicked": "⛔ Banned from this group"}


async def _member(bot: Bot, chat_id: int, uid: int):
    try:
        return await bot.get_chat_member(chat_id, uid)
    except Exception:
        return None


def card(tg, member, row: User | None, uid: int, bot_role: str, rep: int, married: tuple | None) -> str:
    """The /info text. tg = Telegram user object (or None), member = chat member (or None), row = bot profile (or None)."""
    name = (getattr(tg, "full_name", None) or (row.first_name if row else None) or "Unknown")
    uname = getattr(tg, "username", None) or (row.username if row else None)
    lines = [f"👤 <b>{esc(name)}</b>", f"🆔 ID: <code>{uid}</code>", f"🔗 Username: {'@' + esc(uname) if uname else '—'}"]
    if tg is not None and getattr(tg, "is_bot", False):
        lines.append("🤖 This is a bot")
    if tg is not None and getattr(tg, "is_premium", None):
        lines.append("⭐ Telegram Premium")
    if member is not None:
        st = str(getattr(getattr(member, "status", ""), "value", getattr(member, "status", "")))
        lines.append(f"🏷 Role here: {ROLE.get(st, st or '—')}")
        if getattr(member, "custom_title", None):
            lines.append(f"🎖 Title: {esc(member.custom_title)}")
    if bot_role == "owner":
        lines.append("👑 Owner of this bot")
    if row is not None:
        lines += ["", "🎮 <b>Bot profile</b>", f"Level {row.level} · XP {num(row.xp)}", f"⚔️ K/D {row.kills}/{row.deaths} · 🏆 W/L {row.wins}/{row.losses}", f"🌟 Reputation: {num(rep)}"]
        if row.title:
            lines.append(f"🎖 {esc(row.title)}")
        if married:
            lines.append(f"💍 Married to {esc(married[1])} · {married[2]} days")
        lines.append(f"📅 Known since {row.created_at:%d %b %Y}")
    else:
        lines += ["", "<i>Not a player of this bot yet.</i>"]
    return "\n".join(lines)


@router.message(Command("info", "whois"))
async def info_cmd(m: Message, command: CommandObject, bot: Bot):
    uid, tg = None, None
    rep = m.reply_to_message
    if rep and rep.from_user and rep.from_user.is_bot:                       # replying to a bot message: info about that bot
        uid, tg = rep.from_user.id, rep.from_user
    if uid is None:
        uid, _ = await resolve_target(m, (command.args or "").split())
    if uid is None:
        if command.args and command.args.strip():
            return await m.reply("🔎 I couldn't find that person. Reply to their message, tag them, or use <code>/info @username</code> / a numeric id.")
        uid, tg = m.from_user.id, m.from_user
    member = await _member(bot, m.chat.id, uid) if m.chat.type in ("group", "supergroup") else None
    if member is not None:
        tg = member.user
    if tg is None and rep and rep.from_user and rep.from_user.id == uid:
        tg = rep.from_user
    async with db.tx() as s:
        row = await s.get(User, uid)
        if row is not None:
            s.expunge(row)
    rep_pts = await arcade.rep_of(uid) if row else 0
    married = await extras.couple(uid) if row else None
    await m.reply(card(tg, member, row, uid, adm.role(uid), rep_pts, married))
