import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.filters import BaseFilter, Command, CommandObject
from aiogram.types import Message

from database.models import User
from services import numdrop as N
from services.errors import GameError
from utils.fmt import esc, num

router = Router()
log = logging.getLogger(__name__)
GROUP = F.chat.type.in_({"group", "supergroup"})


class _Running(BaseFilter):
    async def __call__(self, m: Message) -> bool:
        return m.chat.id in N.GAMES


def _rules() -> str:
    return (f"🎯 <b>Number Drop</b>\nI pick a secret number between <b>{N.LO}</b> and <b>{N.HI}</b>. Everyone guesses with "
            f"<code>/g 250</code> — you get <b>{N.MAX_GUESSES}</b> guesses each, and the range shrinks as people guess.\n"
            f"First to find it wins 💎 (bigger number = bigger prize). Max {N.DAILY_WINS} wins per day each.\n"
            f"Start: <code>/numdrop</code> · stop: <code>/endgame</code>")


async def _expire(bot: Bot, g: N.Game) -> None:
    try:
        await asyncio.sleep(N.DURATION_S)
    except asyncio.CancelledError:
        return
    if N.GAMES.get(g.chat_id) is g:
        N.finish(g)
        try:
            await bot.send_message(g.chat_id, f"⌛ Time's up! Nobody found it. The secret number was <b>{g.secret}</b>.")
        except Exception:
            pass


@router.message(Command("numdrop", "numberdrop", "numguess"), GROUP)
async def start_cmd(m: Message, bot: Bot, db_user: User):
    from services import wordgames as wg
    if (other := await wg.busy(m.chat.id)):
        raise GameError(f"🎮 A {other} game is running here - finish it or /endgame it first.")
    from services import admin as adm
    left = N.cooldown_left(m.chat.id)
    if left and adm.role(db_user.id) == "none":
        raise GameError(f"⏳ Next Number Drop in this group in {left // 60}m {left % 60}s.")
    g = N.new(m.chat.id, db_user.id)
    g.task = asyncio.create_task(_expire(bot, g))
    await m.answer(f"{_rules()}\n\n🔢 Range: <b>[ {g.lo} —— {g.hi} ]</b> · ⏱ {N.DURATION_S // 60} minutes")


@router.message(Command("numdrop", "numberdrop", "numguess"), F.chat.type == "private")
async def start_dm(m: Message):
    await m.reply(_rules() + "\n\n<i>Play it in a group.</i>")


@router.message(Command("g"), GROUP, _Running())
async def guess_cmd(m: Message, command: CommandObject, db_user: User, bot: Bot):
    g = N.GAMES.get(m.chat.id)
    if g is None:
        return
    arg = (command.args or "").strip().split()
    if not arg or not arg[0].isdigit() or len(arg[0]) > 6:
        return await m.reply(f"Use <code>/g {N.LO}</code> … a number between {g.lo} and {g.hi}.")
    uid, n = db_user.id, int(arg[0])
    if uid not in g.wins_today:
        g.wins_today[uid] = (await N.wins(uid))[0]
        if N.GAMES.get(m.chat.id) is not g:
            return
    if g.wins_today[uid] >= N.DAILY_WINS:
        return await m.reply(f"🏆 You already won {N.DAILY_WINS} Number Drops today — come back tomorrow!")
    res, left = N.guess(g, uid, n)
    if res == "out":
        return await m.reply(f"🎯 Pick a number inside the range: <b>[ {g.lo} —— {g.hi} ]</b>")
    if res == "nomore":
        return await m.reply("⚠️ You're out of guesses for this round.")
    if res == "win":
        N.finish(g)                                   # synchronous: nobody else can win after this line
        try:
            amount = await N.pay_winner(g, uid)
        except Exception:
            log.exception("numdrop payout failed")
            N.GAMES[g.chat_id] = g                    # let somebody else still win rather than lose the prize
            g.task = asyncio.create_task(_expire(bot, g))      # finish() cancelled the expiry timer: without a new one the game would never end
            raise
        today, total = await N.wins(uid)
        from services import economy
        bal = await economy.balance(uid)
        return await m.reply(
            f"🎉 Congratulations {esc(m.from_user.full_name)}! You guessed the right number.\n\n"
            f"🔑 Secret number: <b>{g.secret}</b>\n💰 Prize won: <b>+{num(amount)}</b> 💎\n"
            f"💼 New balance: <b>{num(bal.balance)}</b>\n🏆 Total drops won: <b>{total}</b>\n📅 Wins today: <b>{today}/{N.DAILY_WINS}</b>")
    word = "too high" if res == "high" else "too low"
    icon = "📈" if res == "high" else "📉"
    await m.reply(f"{icon} [ {n} ] is {word}!\n🎯 Range: [ {g.lo} —— {g.hi} ]\n⚠️ Guesses left: {left}")


class _CanEnd(BaseFilter):
    async def __call__(self, m: Message) -> bool:
        return m.chat.id in N.GAMES


@router.message(Command("endgame", "endnum"), GROUP, _CanEnd())
async def end_cmd(m: Message, bot: Bot, db_user: User):
    g = N.GAMES.get(m.chat.id)
    if g is None:
        return
    from services import admin as adm
    ok = db_user.id == g.host or adm.role(db_user.id) != "none"
    if not ok:
        try:
            mem = await bot.get_chat_member(m.chat.id, db_user.id)
            ok = mem.status in ("administrator", "creator")
        except Exception:
            ok = False
    if not ok:
        raise GameError("🛑 Only the person who started it or a group admin can end this game.")
    N.finish(g)
    await m.reply(f"🛑 Number Drop ended. The secret number was <b>{g.secret}</b>.")
