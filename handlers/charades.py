"""🎭 Charades (describe it!) - group game.

/charades or /describe - start (you are the first host) · /endgame - end the game (host or group admin)
The host sees the secret word with a button (a popup, like Crocodile) and describes it in the group with emojis, clues or text (never the word itself).
Everybody else guesses by typing. After a correct guess a button lets anybody become the next host - and so it goes on.
Listed in /help, deliberately NOT in Telegram's '/' menu (utils/helpcatalog.MENU).
"""
from __future__ import annotations

import asyncio
import logging
import time
import re
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton as B, InlineKeyboardMarkup, Message, TelegramObject

from game import charades as C
from services import charades as cs
from services.errors import GameError
from utils import brand
from utils.fmt import esc, mention

log = logging.getLogger(__name__)
router = Router()


def _kb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


def _arm(g: cs.Game, seconds: float, coro_fn) -> None:
    """Run coro_fn(g, token) after `seconds` unless the game moved on meanwhile."""
    if g.timer is not None and not g.timer.done():
        g.timer.cancel()
    g.token += 1
    tok = g.token

    async def run():
        try:
            await asyncio.sleep(seconds)
            if cs.GAMES.get(g.chat_id) is g and g.token == tok:
                await coro_fn(g, tok)
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception("charades timer failed")
    g.timer = asyncio.create_task(run())


def _drop(g: cs.Game) -> None:
    if g.timer is not None and not g.timer.done():
        g.timer.cancel()
    for u in [u for u, c in cs.WRITERS.items() if c == g.chat_id]:
        cs.WRITERS.pop(u, None)
    if cs.GAMES.get(g.chat_id) is g:
        del cs.GAMES[g.chat_id]


def _scores(g: cs.Game) -> str:
    rows = cs.board(g)
    if not rows:
        return ""
    medals = ["🥇", "🥈", "🥉"]
    return "\n\n🏆 <b>Scores</b>\n" + "\n".join(f"{medals[i] if i < 3 else '▫️'} {esc(n)} - {p}" for i, (n, p) in enumerate(rows[:8]))


def _host_kb(g: cs.Game) -> InlineKeyboardMarkup:
    return _kb([B(text="🙋 I want to be host!", callback_data=f"ch:host:{g.chat_id}")])


async def _end_game(bot: Bot, g: cs.Game, why: str) -> None:
    _drop(g)
    try:
        await bot.send_message(g.chat_id, f"🎭 <b>Charades is over</b> - {why}{_scores(g)}")
    except Exception:
        pass


async def _offer_host(bot: Bot, g: cs.Game, text: str) -> None:
    g.phase = "between"
    for u in [u for u, c in cs.WRITERS.items() if c == g.chat_id]:
        cs.WRITERS.pop(u, None)
    await _close_round_msg(bot, g)
    await bot.send_message(g.chat_id, text, reply_markup=_host_kb(g))

    async def nobody(gg: cs.Game, tok: int):
        await _end_game(bot, gg, "nobody wanted to host.")
    _arm(g, C.HOST_WAIT_S, nobody)


# ------------------------------------------------------------------------------------------------------ a round
def _round_kb(g: cs.Game) -> InlineKeyboardMarkup:
    write = (B(text="✍️ Write word", url=brand.link(f"start=chw_{abs(g.chat_id)}")) if brand.username()      # a link button, like Crocodile: opens the bot in DM
             else B(text="✍️ Write word", callback_data=f"ch:write:{g.chat_id}"))
    rows = [[B(text="👀 See word", callback_data=f"ch:see:{g.chat_id}"), write],
            [B(text="🔄 Change word", callback_data=f"ch:new:{g.chat_id}"), B(text="❌ Drop lead", callback_data=f"ch:drop:{g.chat_id}")]]
    return _kb(*rows)


async def _close_round_msg(bot: Bot, g: cs.Game) -> None:
    """Take the host buttons off the round message once the round is over."""
    if g.msg_id:
        try:
            await bot.edit_message_reply_markup(chat_id=g.chat_id, message_id=g.msg_id, reply_markup=None)
        except Exception:
            pass
        g.msg_id = 0


async def begin_round(bot: Bot, g: cs.Game) -> None:
    g.word = C.pick(g.used)
    g.used.add(g.word)
    g.changes, g.custom, g.clues = 0, False, []
    g.round += 1
    g.phase = "live"
    sent = await bot.send_message(g.chat_id, f"🎭 {mention(g.host_id, g.host_name)} is explaining the word!", reply_markup=_round_kb(g))
    g.msg_id = sent.message_id

    async def timeout(gg: cs.Game, tok: int):
        await _close_round_msg(bot, gg)
        await _offer_host(bot, gg, f"⏰ Time's up! The word was <b>{esc(gg.word.upper())}</b>. Nobody got it.")
    _arm(g, C.ROUND_S, timeout)


# ------------------------------------------------------------------------------------------------------ commands
@router.message(Command("charades", "describe"))
async def start_cmd(m: Message, bot: Bot):
    if m.from_user is None:
        return
    if m.chat.type not in ("group", "supergroup"):
        raise GameError("🎭 Charades needs a group - start it there!")
    from services import wordgames as wg
    other = await wg.busy(m.chat.id)
    if other:
        raise GameError(f"🎮 A {other} game is running here - finish it or /endgame it first.")
    g = cs.Game(m.chat.id, m.from_user.id, m.from_user.full_name, m.from_user.id)
    cs.GAMES[m.chat.id] = g
    try:
        await begin_round(bot, g)
    except Exception:
        _drop(g)
        raise


def _has_game(m: Message) -> bool:
    return m.chat.id in cs.GAMES


async def _is_admin(bot: Bot, chat_id: int, uid: int) -> bool:
    from handlers.members import _is_admin as adm
    return await adm(bot, chat_id, uid)


@router.message(Command("endgame", "endcharades"), _has_game)
async def end_cmd(m: Message, bot: Bot):
    g = cs.GAMES.get(m.chat.id)
    if g is None or m.from_user is None:
        return
    if m.from_user.id not in (g.host_id, g.starter_id) and not await _is_admin(bot, m.chat.id, m.from_user.id):
        raise GameError("⛔ Only the host or a group admin can end Charades.")
    if g.phase == "live":
        await m.answer(f"🛑 The word was <b>{esc(g.word.upper())}</b>.")
    await _end_game(bot, g, f"ended by {esc(m.from_user.full_name)}.")


# ------------------------------------------------------------------------------------------------------ buttons
def _host_game(cb: CallbackQuery) -> cs.Game | None:
    """The live game of this button, if the tapper is its host (answers the tap itself otherwise: returns None)."""
    return cs.GAMES.get(int(cb.data.split(":")[2]))


async def _only_host(cb: CallbackQuery, g: cs.Game | None) -> bool:
    if g is None or g.phase != "live":
        await cb.answer("This round is over.", show_alert=True)
        return False
    if cb.from_user.id != g.host_id:
        await cb.answer("Only the host can use this.", show_alert=True)
        return False
    return True


@router.callback_query(F.data.startswith("ch:see:"))
async def see_cb(cb: CallbackQuery):
    g = _host_game(cb)
    if await _only_host(cb, g):
        await cb.answer(f"🎭 Your word: {g.word.upper()}", show_alert=True)


@router.callback_query(F.data.startswith("ch:new:"))
async def change_cb(cb: CallbackQuery):
    g = _host_game(cb)
    if not await _only_host(cb, g):
        return
    if g.changes >= C.MAX_CHANGES:
        return await cb.answer("No changes left!", show_alert=True)
    g.changes += 1
    g.word, g.custom = C.pick(g.used), False
    g.used.add(g.word)
    await cb.answer(f"🎭 New word: {g.word.upper()}\n({C.MAX_CHANGES - g.changes} changes left)", show_alert=True)


@router.callback_query(F.data.startswith("ch:write:"))
async def write_cb(cb: CallbackQuery, bot: Bot):
    g = _host_game(cb)
    if not await _only_host(cb, g):
        return
    cs.WRITERS[cb.from_user.id] = g.chat_id
    link = brand.link(f"start=chw_{abs(g.chat_id)}") if brand.username() else None
    if link:
        await cb.answer(url=link)                                  # opens the bot in DM (callback "url" answer) - there the host types the word
    else:
        await cb.answer("Open me in DM and send the word.", show_alert=True)


@router.callback_query(F.data.startswith("ch:drop:"))
async def drop_cb(cb: CallbackQuery, bot: Bot):
    g = _host_game(cb)
    if not await _only_host(cb, g):
        return
    async with g.lock:
        if g.phase != "live":
            return await cb.answer()
        await cb.answer("You dropped the lead.")
        await _offer_host(bot, g, f"🙋 {mention(g.host_id, g.host_name)} dropped the lead - no points this round.")


@router.callback_query(F.data.startswith("ch:host:"))
async def host_cb(cb: CallbackQuery, bot: Bot):
    g = cs.GAMES.get(int(cb.data.split(":")[2]))
    if g is None or g.phase != "between":
        return await cb.answer("Too late - somebody else is hosting!", show_alert=True)
    async with g.lock:
        if g.phase != "between":
            return await cb.answer("Too late - somebody else is hosting!", show_alert=True)
        g.host_id, g.host_name = cb.from_user.id, cb.from_user.full_name
        g.phase = "prep"
        await cb.answer("You're the host!")
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await begin_round(bot, g)


async def writer_start(m: Message, chat_id: int) -> None:
    """DM /start chw_<chat>: arm the \"type your own word\" step for the host of that chat's live round."""
    g = cs.GAMES.get(chat_id)
    if g is None or g.phase != "live" or g.host_id != m.from_user.id:
        return await m.answer("🎭 There is no Charades round of yours to write a word for.")
    cs.WRITERS[m.from_user.id] = chat_id
    await m.answer("✍️ <b>Write your word</b>\n\nSend the word (or short phrase) the group has to guess. The old word is replaced.")


# ------------------------------------------------------------------------------------------------------ guesses
HINT_RE = re.compile(r"^/?hints?(\s+\w+){0,2}$", re.I)


class CharadesMiddleware(BaseMiddleware):
    """Plain group messages while a round runs: a correct guess wins, the host typing the word voids the round.
    Never blocks anything - the message always continues down the chain."""

    async def __call__(self, handler: Callable[[TelegramObject, dict], Awaitable[Any]], event: TelegramObject, data: dict[str, Any]) -> Any:
        try:
            if (isinstance(event, Message) and event.chat.type == "private" and event.text and event.from_user
                    and event.from_user.id in cs.WRITERS and not event.text.startswith("/")):
                if await self._write(event, data["bot"]):
                    return None                                    # the typed word is private: nobody else (AI chat ...) gets it
            if (isinstance(event, Message) and event.text and event.from_user and not event.from_user.is_bot
                    and event.chat.id in cs.GAMES and not event.text.startswith("/")):
                g = cs.GAMES[event.chat.id]
                if g.phase == "live" and C.matches(event.text, g.word):
                    await self._hit(event, data["bot"], g)
                elif g.phase == "live" and event.from_user.id == g.host_id:
                    g.clues.append(event.text.strip()[:120])                    # what the host writes = the clues a "hint" shows
                    del g.clues[:-10]
                elif g.phase == "live" and HINT_RE.match(event.text.strip()):
                    await self._hint(event, g)
        except Exception:
            log.exception("charades guess failed")
        return await handler(event, data)

    @staticmethod
    async def _hint(m: Message, g: cs.Game) -> None:
        """Somebody typed "hint": the host's last clues, numbered, as a reply (like the Crocodile bot). One answer per 15 s so it can't spam."""
        if time.monotonic() - g.last_hint < 15:
            return
        g.last_hint = time.monotonic()
        rows = [f"[{i}] {esc(c)}" for i, c in enumerate(g.clues[-7:], 1)]
        body = "\n".join(rows) if rows else "<i>nothing yet</i>"
        await m.reply(f"🎤 {mention(g.host_id, g.host_name)} explains:\n\n{body}")

    @staticmethod
    async def _write(m: Message, bot: Bot) -> bool:
        """The host typed his own word in DM. True = handled."""
        chat_id = cs.WRITERS.get(m.from_user.id)
        g = cs.GAMES.get(chat_id) if chat_id else None
        if g is None or g.phase != "live" or g.host_id != m.from_user.id:
            cs.WRITERS.pop(m.from_user.id, None)
            return False
        word = C.clean_custom(m.text)
        if word is None:
            await m.answer("✍️ Send one word or short phrase (2-40 letters, no symbols).")
            return True
        cs.WRITERS.pop(m.from_user.id, None)
        g.word, g.custom = word, True
        g.used.add(word)
        await m.answer(f"✅ Your word is <b>{esc(word.upper())}</b>. Go back to the group and describe it!")
        try:
            await bot.send_message(g.chat_id, f"✍️ {mention(g.host_id, g.host_name)} wrote their own word - keep guessing!")
        except Exception:
            pass
        return True

    @staticmethod
    async def _hit(m: Message, bot: Bot, g: cs.Game) -> None:
        async with g.lock:
            if g.phase != "live":
                return
            word = g.word.upper()
            if m.from_user.id == g.host_id:                        # the host said the word: round void
                g.phase = "between"
                await _offer_host(bot, g, f"🚫 {mention(g.host_id, g.host_name)} typed the secret word <b>{esc(word)}</b> - round cancelled, no points!")
                return
            g.phase = "between"
            cs.add_points(g, m.from_user.id, m.from_user.full_name, C.GUESSER_POINTS)
            cs.add_points(g, g.host_id, g.host_name, C.HOST_POINTS)
            await _offer_host(bot, g, f"🎉 {mention(m.from_user.id, m.from_user.full_name)} guessed it! The word was <b>{esc(word)}</b>\n"
                                      f"+{C.GUESSER_POINTS} for the guesser · +{C.HOST_POINTS} for the host")
