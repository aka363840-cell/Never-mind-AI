"""Word Drop - automatic picture game with no commands.

Every `WORDPDROP_INTERVAL_H` hours (default 2) the bot posts a stylish picture of one word in every group. The first
person to type that word in the chat gets `WORDPDROP_REWARD` diamonds (default 100) straight into their wallet.

State is kept in memory only (no new tables, no migrations). The only database work is the normal diamond payout,
which goes through services.economy.apply() and its ledger, exactly like every other reward in the bot.
"""
from __future__ import annotations

import asyncio
import logging
import os
import random
import secrets
import time
from collections import deque
from dataclasses import dataclass, field

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import BufferedInputFile
from sqlalchemy import select

from database.models import GroupSetting
from database.session import db
from game import worddrop as W
from game import worddrop_img as IMG
from services import economy, users
from services.kv import kv
from utils.fmt import mention, num
from utils.telegram import safe_send

log = logging.getLogger(__name__)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


ENABLED = os.getenv("WORDPDROP_ENABLED", "1").strip().lower() not in ("0", "false", "no", "off")
INTERVAL_H = max(0.25, _env_float("WORDPDROP_INTERVAL_H", 2))
ROUND_MIN = max(1, _env_int("WORDPDROP_ROUND_MIN", 20))
REWARD = max(1, _env_int("WORDPDROP_REWARD", 100))
START_DELAY_S = max(0, _env_int("WORDPDROP_START_DELAY_S", 90))
TICK_S = 30
MAX_PER_TICK = 4
HISTORY = 1500                      # words remembered per chat; the pool is ~2,800, so repeats stay far away
GROUPS_TTL_S = 300

_rng = random.SystemRandom()
ROUNDS: dict[int, "Round"] = {}
_LAST: dict[int, float] = {}
_ROUND_NO: dict[int, int] = {}
_BLOCKED_UNTIL: dict[int, float] = {}
_USED: dict[int, deque[str]] = {}
_groups_cache: tuple[float, list[tuple[int, bool]]] = (0.0, [])


@dataclass
class Round:
    chat_id: int
    word: str
    round_no: int
    message_id: int
    started_at: float
    ends_at: float
    gid: str = field(default_factory=lambda: secrets.token_hex(4))
    done: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


# ---------------------------------------------------------------- text
def caption_drop(r: Round) -> str:
    left = max(1, int((r.ends_at - time.time() + 59) // 60))
    return (f"💎 <b>WORD DROP</b> · Round {r.round_no}\n"
            f"⚡ First to type the word in the picture wins <b>{num(REWARD)} diamonds</b>.\n"
            f"⏱ {left} minute{'s' if left != 1 else ''} left · {W.letters(r.word)}")


def caption_win(r: Round, uid: int, name: str, balance: int, seconds: int) -> str:
    return (f"🎉 <b>WORD DROP SOLVED!</b>\n"
            f"🏆 {mention(uid, name)} was first · ⚡ {seconds}s\n"
            f"🔑 The word was <b>{r.word.upper()}</b>\n"
            f"💎 +{num(REWARD)} diamonds · balance {num(balance)}")


def caption_expired(r: Round) -> str:
    return (f"⌛ <b>Time's up!</b> Nobody found the word in time.\n"
            f"🔑 The word was <b>{r.word.upper()}</b>\n"
            f"💎 A new word drops in about {INTERVAL_H:g} hours.")


# ---------------------------------------------------------------- words / schedule
def _pick(chat_id: int) -> str:
    used = _USED.setdefault(chat_id, deque(maxlen=HISTORY))
    word = W.pick_word(set(used), _rng)
    used.append(word)
    return word


async def _last_drop(chat_id: int) -> float | None:
    last = _LAST.get(chat_id)
    if last is not None:
        return last
    raw = await kv.get(f"wd:last:{chat_id}")
    if raw:
        try:
            last = float(raw)
        except ValueError:
            last = None
    if last is not None:
        _LAST[chat_id] = last
    return last


async def _remember_last(chat_id: int, when: float) -> None:
    _LAST[chat_id] = when
    try:
        await kv.put(f"wd:last:{chat_id}", str(when), ttl=int(INTERVAL_H * 7200) + 3600)
    except Exception:
        pass


async def _groups() -> list[tuple[int, bool]]:
    global _groups_cache
    now = time.time()
    if now - _groups_cache[0] < GROUPS_TTL_S:
        return _groups_cache[1]
    async with db.tx() as s:
        rows = (await s.execute(select(GroupSetting.chat_id, GroupSetting.games_enabled)
                                .where(GroupSetting.removed == False))).all()   # noqa: E712
    data = [(int(r[0]), bool(r[1])) for r in rows]
    _groups_cache = (now, data)
    return data


# ---------------------------------------------------------------- sending
async def _send_photo(bot: Bot, chat_id: int, image: bytes, caption: str) -> int:
    """Send the card once, honouring a flood-wait once. Returns the message id."""
    for attempt in range(2):
        try:
            msg = await bot.send_photo(chat_id, BufferedInputFile(image, filename="worddrop.jpg"), caption=caption)
            return msg.message_id
        except TelegramRetryAfter as e:
            if attempt:
                raise
            await asyncio.sleep(min(e.retry_after, 60))
    raise RuntimeError("send_photo retry loop ended")


async def start_round(bot: Bot, chat_id: int) -> Round | None:
    if chat_id in ROUNDS or not ENABLED:
        return None
    try:
        from services import wordgames, wordseek as ws
        busy = wordgames.running(chat_id)
        if not busy:
            cur = await ws.get(chat_id)
            if cur is not None and ws.idle_for(cur) < 1800:
                busy = "WordSeek"
        if busy:
            _BLOCKED_UNTIL[chat_id] = time.time() + 300
            return None
    except Exception:
        pass

    round_no = _ROUND_NO.get(chat_id, 0) + 1
    word = _pick(chat_id)
    started = time.time()
    r = Round(chat_id, word, round_no, 0, started, started + ROUND_MIN * 60)
    try:
        image = await asyncio.to_thread(IMG.render, word, round_no, REWARD, INTERVAL_H)
        r.message_id = await _send_photo(bot, chat_id, image, caption_drop(r))
    except TelegramForbiddenError:
        log.info("word drop skipped: bot cannot write in chat %s", chat_id)
        await _remember_last(chat_id, started)
        return None
    except Exception:
        log.exception("word drop picture failed in chat %s - falling back to text", chat_id)
        try:
            msg = await bot.send_message(chat_id, f"💎 <b>WORD DROP</b> · Round {round_no}\n"
                                                  f"⚡ First to type <b>{word.upper()}</b> wins <b>{num(REWARD)} diamonds</b>!")
            r.message_id = msg.message_id
        except Exception:
            log.exception("word drop could not be sent to chat %s", chat_id)
            await _remember_last(chat_id, started)
            return None

    ROUNDS[chat_id] = r
    _ROUND_NO[chat_id] = round_no
    await _remember_last(chat_id, started)
    log.info("word drop round %s in chat %s (%s)", round_no, chat_id, word)
    return r


async def _edit_caption(bot: Bot, r: Round, text: str) -> None:
    try:
        await bot.edit_message_caption(chat_id=r.chat_id, message_id=r.message_id, caption=text, parse_mode="HTML")
        return
    except TelegramBadRequest as e:
        if "not modified" in str(e).lower():
            return
    except Exception:
        pass
    await safe_send(bot, r.chat_id, text)


# ---------------------------------------------------------------- winning
async def try_win(bot: Bot, message) -> bool:
    """True = this message was the winning answer (the round is closed and paid)."""
    r = ROUNDS.get(message.chat.id)
    if r is None or r.done or not W.matches(r.word, message.text or ""):
        return False
    async with r.lock:
        if r.done or ROUNDS.get(r.chat_id) is not r:
            return False
        user = await users.touch(message.from_user.id, message.from_user.username,
                                 message.from_user.full_name or message.from_user.first_name)
        if user.is_banned or user.is_muted:
            return False
        try:
            async with db.tx() as s:
                await economy.apply(s, user.id, wallet=REWARD, kind="worddrop_win",
                                    ref=f"worddrop:{r.chat_id}:{r.gid}")
        except Exception:
            log.exception("word drop payout failed for %s in chat %s", user.id, r.chat_id)
            return False
        r.done = True
        ROUNDS.pop(r.chat_id, None)

    wallet = await economy.balance(user.id)
    seconds = max(0, int(time.time() - r.started_at))
    name = user.first_name or message.from_user.full_name or "Player"
    await _edit_caption(bot, r, caption_win(r, user.id, name, wallet.balance, seconds))
    try:
        await message.reply(f"🎉 {mention(user.id, name)} +{num(REWARD)} 💎 — first correct answer!")
    except Exception:
        pass
    log.info("word drop won in chat %s by %s (%s, %ss)", r.chat_id, user.id, r.word, seconds)
    return True


async def _expire(bot: Bot, r: Round) -> None:
    async with r.lock:
        if r.done or ROUNDS.get(r.chat_id) is not r:
            return
        r.done = True
        ROUNDS.pop(r.chat_id, None)
    await _edit_caption(bot, r, caption_expired(r))
    log.info("word drop expired in chat %s (%s)", r.chat_id, r.word)


# ---------------------------------------------------------------- background loop
async def loop(bot: Bot) -> None:
    """Posts the drops and closes timed-out rounds. One card at a time, a few groups per tick, so a big group list
    never floods Telegram or blocks the event loop."""
    await asyncio.sleep(START_DELAY_S)
    while True:
        try:
            now = time.time()
            for r in list(ROUNDS.values()):
                if now >= r.ends_at:
                    await _expire(bot, r)
            if ENABLED:
                due: list[tuple[float, int]] = []
                for chat_id, games_ok in await _groups():
                    if not games_ok or chat_id in ROUNDS or _BLOCKED_UNTIL.get(chat_id, 0) > now:
                        continue
                    last = await _last_drop(chat_id)
                    if last is None:
                        # first ever drop for this chat: spread the start over the next 30 minutes
                        await _remember_last(chat_id, now - INTERVAL_H * 3600 + _rng.uniform(30, 1800))
                        continue
                    if now - last >= INTERVAL_H * 3600:
                        due.append((last, chat_id))
                for _, chat_id in sorted(due)[:MAX_PER_TICK]:
                    try:
                        await start_round(bot, chat_id)
                    except Exception:
                        log.exception("word drop start failed in chat %s", chat_id)
                        await _remember_last(chat_id, time.time())
                    await asyncio.sleep(1.5)
        except Exception:
            log.exception("word drop loop error")
        await asyncio.sleep(TICK_S)
