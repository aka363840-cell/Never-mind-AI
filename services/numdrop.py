"""🎯 Number Drop: the bot picks a secret number, everybody in the group guesses with /g <number>.

Memory only (a game lasts minutes) and nothing is held in escrow: the prize is a plain payout to the single winner
(ledger kind `numdrop_win`, ref `numdrop:<gid>` so it can never be paid twice). One game per chat (see wordgames.running)."""
from __future__ import annotations

import asyncio
import random
import secrets
import time
from dataclasses import dataclass, field
from datetime import timedelta

LO, HI = 100, 999
MAX_GUESSES = 10
DAILY_WINS = 5
DURATION_S = 600
CHAT_COOLDOWN_S = 300
KIND = "numdrop_win"
_rng = random.SystemRandom()


@dataclass
class Game:
    chat_id: int
    host: int
    secret: int
    lo: int = LO
    hi: int = HI
    gid: str = field(default_factory=lambda: secrets.token_hex(4))
    left: dict[int, int] = field(default_factory=dict)         # uid -> guesses left
    wins_today: dict[int, int] = field(default_factory=dict)   # uid -> wins today (looked up once per player)
    started: float = field(default_factory=time.monotonic)
    task: asyncio.Task | None = None


GAMES: dict[int, Game] = {}
_LAST_END: dict[int, float] = {}


def prize(secret: int) -> int:
    return 200 + secret // 2                                     # 250 .. 699


def new(chat_id: int, host: int, secret: int | None = None) -> Game:
    if chat_id in GAMES:
        raise ValueError("running")
    g = Game(chat_id, host, secret if secret is not None else _rng.randint(LO, HI))
    GAMES[chat_id] = g
    return g


def finish(g: Game) -> None:
    if GAMES.get(g.chat_id) is g:
        GAMES.pop(g.chat_id, None)
        _LAST_END[g.chat_id] = time.monotonic()
    if g.task and not g.task.done() and g.task is not asyncio.current_task():
        g.task.cancel()


def cooldown_left(chat_id: int) -> int:
    t = _LAST_END.get(chat_id)
    return 0 if t is None else max(0, int(CHAT_COOLDOWN_S - (time.monotonic() - t)))


def guess(g: Game, uid: int, n: int) -> tuple[str, int]:
    """-> (result, guesses_left). result: out (outside the range, nothing used) | nomore | low | high | win."""
    if n < g.lo or n > g.hi:
        return "out", g.left.get(uid, MAX_GUESSES)
    left = g.left.get(uid, MAX_GUESSES)
    if left <= 0:
        return "nomore", 0
    left -= 1
    g.left[uid] = left
    if n == g.secret:
        return "win", left
    if n > g.secret:
        g.hi = n - 1
        return "high", left
    g.lo = n + 1
    return "low", left


async def wins(uid: int) -> tuple[int, int]:
    """(wins today, wins ever) from the ledger. 'Today' = since 00:00 India time."""
    from sqlalchemy import func, select
    from database.models import Transaction, utcnow
    from database.session import db
    now = utcnow()
    ist = now + timedelta(hours=5, minutes=30)
    day0 = ist.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(hours=5, minutes=30)
    async with db.tx() as s:
        total = (await s.execute(select(func.count()).select_from(Transaction).where(
            Transaction.user_id == uid, Transaction.kind == KIND))).scalar() or 0
        today = (await s.execute(select(func.count()).select_from(Transaction).where(
            Transaction.user_id == uid, Transaction.kind == KIND, Transaction.created_at >= day0))).scalar() or 0
    return int(today), int(total)


async def pay_winner(g: Game, uid: int) -> int:
    from database.session import db
    from services import economy
    amount = prize(g.secret)
    async with db.tx() as s:
        await economy.apply(s, uid, wallet=amount, kind=KIND, ref=f"numdrop:{g.gid}", meta={"secret": g.secret})
    return amount
