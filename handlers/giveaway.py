"""🎁 Giveaway (owner): /giveaway <amount> [minutes=5] [winners=1] in a group. Everybody joins with a button, winners are drawn
when the time is up and the prize (bot-funded, split equally) is paid through the ledger. In memory only: nothing is held in
escrow, so a restart simply cancels a running giveaway."""
import asyncio
import logging
import random
import secrets
import time
from dataclasses import dataclass, field

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardButton as B, InlineKeyboardMarkup, Message

from database.models import User
from database.session import db
from services import admin as adm, economy
from services.errors import GameError
from utils.fmt import esc, mention, num
from utils.telegram import safe_answer

router = Router()
log = logging.getLogger(__name__)
_rng = random.SystemRandom()
MAX_PRIZE = 10_000_000


@dataclass
class Giveaway:
    gid: str
    chat_id: int
    amount: int
    winners: int
    ends: float
    msg_id: int = 0
    entrants: dict[int, str] = field(default_factory=dict)
    done: bool = False


RUNNING: dict[int, Giveaway] = {}


def _text(g: Giveaway) -> str:
    left = max(0, int(g.ends - time.time()))
    return (f"🎁 <b>GIVEAWAY!</b>\n\n💎 Prize: <b>{num(g.amount)}</b>" + (f" (split between {g.winners} winners)" if g.winners > 1 else "") +
            f"\n⏱ Ends in <b>{left // 60}m {left % 60:02d}s</b>\n👥 Joined: <b>{len(g.entrants)}</b>\n\nTap the button to join 👇")


def _kb(g: Giveaway) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[B(text=f"🎁 Join ({len(g.entrants)})", callback_data=f"gv:{g.gid}")]])


async def _finish(bot: Bot, g: Giveaway) -> None:
    g.done = True
    RUNNING.pop(g.chat_id, None)
    ids = list(g.entrants)
    n = min(g.winners, len(ids))
    if n == 0:
        try:
            await bot.edit_message_text("🎁 <b>Giveaway ended</b> — nobody joined, so no prize this time.", chat_id=g.chat_id, message_id=g.msg_id)
        except Exception:
            pass
        return
    picked = _rng.sample(ids, n)
    share = g.amount // n
    paid = []
    for uid in picked:
        try:
            async with db.tx() as s:
                await economy.apply(s, uid, wallet=share, kind="giveaway", ref=f"gv:{g.gid}:{uid}")
            paid.append(uid)
        except Exception:
            log.exception("giveaway payout failed for %s", uid)
    names = ", ".join(mention(u, g.entrants[u]) for u in paid) or "—"
    text = f"🎉 <b>Giveaway over!</b>\n\n🏆 Winner{'s' if len(paid) != 1 else ''}: {names}\n💎 Each won <b>{num(share)}</b>\n👥 {len(ids)} joined. Congrats! 🥳"
    try:
        await bot.edit_message_text(text, chat_id=g.chat_id, message_id=g.msg_id)
    except Exception:
        await bot.send_message(g.chat_id, text)
    try:
        await bot.send_message(g.chat_id, text, reply_to_message_id=g.msg_id)      # a fresh message so the winners get notified
    except Exception:
        pass


async def _run(bot: Bot, g: Giveaway) -> None:
    try:
        while time.time() < g.ends and not g.done:
            await asyncio.sleep(min(30, max(1, g.ends - time.time())))
            if g.done:
                return
            if time.time() < g.ends:
                try:
                    await bot.edit_message_text(_text(g), chat_id=g.chat_id, message_id=g.msg_id, reply_markup=_kb(g))
                except Exception:
                    pass
        if not g.done:
            await _finish(bot, g)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("giveaway loop error")


@router.message(Command("giveaway", "gw"), F.chat.type.in_({"group", "supergroup"}))
async def giveaway_cmd(m: Message, command: CommandObject, bot: Bot):
    if not m.from_user or adm.role(m.from_user.id) == "none":
        return
    a = (command.args or "").split()
    if not a or not a[0].replace(",", "").isdigit():
        raise GameError("Usage: /giveaway &lt;diamonds&gt; [minutes=5] [winners=1]   e.g. /giveaway 5000 10 3")
    amount = int(a[0].replace(",", ""))
    minutes = int(a[1]) if len(a) > 1 and a[1].isdigit() else 5
    winners = int(a[2]) if len(a) > 2 and a[2].isdigit() else 1
    if not (1 <= amount <= MAX_PRIZE) or not (1 <= minutes <= 1440) or not (1 <= winners <= 20) or amount < winners:
        raise GameError("❌ Prize 1–10,000,000 💎, 1–1440 minutes, 1–20 winners (and at least 1 💎 each).")
    if m.chat.id in RUNNING:
        raise GameError("🎁 A giveaway is already running in this group.")
    g = Giveaway(secrets.token_hex(4), m.chat.id, amount, winners, time.time() + minutes * 60)
    RUNNING[m.chat.id] = g
    try:
        sent = await m.answer(_text(g), reply_markup=_kb(g))
    except Exception:
        RUNNING.pop(m.chat.id, None)
        raise
    g.msg_id = sent.message_id
    asyncio.create_task(_run(bot, g))


@router.callback_query(F.data.startswith("gv:"))
async def join_cb(cb: CallbackQuery, db_user: User):
    g = RUNNING.get(cb.message.chat.id) if cb.message else None
    if g is None or g.gid != cb.data[3:] or g.done:
        return await safe_answer(cb, "🎁 This giveaway is over.", alert=True)
    if db_user.id in g.entrants:
        return await safe_answer(cb, "✅ You're already in! Good luck 🍀")
    g.entrants[db_user.id] = db_user.first_name or "Player"
    await safe_answer(cb, "🎁 You're in! Good luck 🍀")
    try:
        await cb.message.edit_text(_text(g), reply_markup=_kb(g))
    except Exception:
        pass
