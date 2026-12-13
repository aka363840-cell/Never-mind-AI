"""Arcade & social commands. Plain commands + inline buttons only (no web app).

/arcade (=/games) hub · /scratch · /rps · /ttt · /hangman · /wyr · /riddle · /fact · /horoscope · /fortune · /rep /toprep · /interest
"""
from __future__ import annotations

import asyncio
import json
import logging
import secrets

from aiogram import BaseMiddleware, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, ReactionTypeEmoji, InlineKeyboardButton as B, InlineKeyboardMarkup, Message
from sqlalchemy import select

from database.models import User
from database.session import db
from game.rules import R
from handlers import numdrop as numdrop_h
from handlers import speedgames as speed_h              # ⚡ /tap · 💥 /crash live in their own module; its router is attached below
from keyboards.menus import back, kb
from services import arcade, economy, webtools
from services.errors import GameError
from services.kv import kv
from utils import deck, paging
from utils import repwords as rep_words
from utils.fmt import bar, dur, esc, mention, num, parse_amount
from utils.targets import resolve_target
from utils.telegram import safe_answer, safe_edit

log = logging.getLogger(__name__)
router = Router()
router.include_router(numdrop_h.router)     # 🎯 /numdrop · /g <number> (+ /endgame while it runs)
router.include_router(speed_h.router)      # ⚡ /tap /jointap · 💥 /crash /joincrash · /endgame while a speed game runs
DIV = "┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈"


async def _say(msg: Message, text: str, markup: InlineKeyboardMarkup | None = None, reply: bool = True) -> Message:
    return await (msg.reply if reply else msg.answer)(text, reply_markup=markup)


async def _name(uid: int) -> str:
    async with db.tx() as s:
        return (await s.execute(select(User.first_name).where(User.id == uid))).scalar() or "Player"


def _gid() -> str:
    return secrets.token_urlsafe(5)


# =============================================================== group word & party games (info cards from the hub)
GAME_INFO = {
    "nd": "🎯 <b>Number Drop</b> (groups, win 💎)\nI pick a secret number from 100 to 999. Everybody guesses with /g 250 - 10 guesses each, the range shrinks. First to find it wins (max 5 wins a day).\n/numdrop · /g &lt;number&gt; · /endgame",
    "ws": "🔎 <b>WordSeek</b> (groups &amp; DM)\nA hidden word, everybody guesses by typing. 🟩 right place · 🟨 wrong place · 🟥 not in the word.\n"
          "/new (5 letters) · /new4 · /new5 · /new6 · /endgame · /wlb leaderboard · /myscore · /wordhelp",
    "wl": "🔠 <b>Wordly</b> (word scramble)\nUse the 8 given letters to make as many words as you can in 2 minutes - first to type a word gets it.\n/wordly or /wl · /endgame",
    "hk": "🔐 <b>Hack</b> (password cracking, bets 💎)\nCrack the secret code: 🔓 hacks = right digit, right place · ⚡ glitches = right digit, wrong place. Turn-based, winner takes the pot.\n"
          "/hack3 · /hack4 · /hack5 · /hack6 <i>amount</i> · /joinhack · /hackdaily (daily code) · /hstats · /hlb · /endgame (host)",
    "wc": "⛓ <b>Word Chain</b> (groups, elimination)\nSay a word starting with the last letter of the previous word. Words get longer and the clock shorter - last one standing wins.\n"
          "Modes: /wc classic · /starthard · /startcfl · /startbl · /startrl · /startelim (see /wcmodes)\n"
          "/join · /flee · /forcestart · /forcejoin · /extend · /forceskip · /wcstatus · /wchelp · /wcstats · /wclb · /endgame",
    "jm": "🐙 <b>Word Jumble</b> (rounds or race, rewards 💎)\nUnscramble the word first. Pick difficulty, speed, theme and an optional entry fee.\n"
          "/jumble or /jum · /jskip · /jlb leaderboard · /jstats · /endgame",
    "ch": "🎭 <b>Charades</b> (groups)\nThe host gets a secret word in DM and describes it with emojis, clues or text - everybody else guesses by typing. After each round a button lets anyone become the next host.\n"
          "/charades or /describe · /endgame",
    "pg": "👑 <b>Premium Games</b> (UNO · Ludo · Chess)\nTables play inside the Mini App: create one, share the link or 5-letter code, friends join in one tap, or add computer players. Chess clocks, UNO house rules, Ludo teams. In a group the command posts a live card (waiting / whose turn / winner).\n"
          "/uno 2-6 players · /ludo 2-4 players · /chess 2 players",
}


def _game_info(key: str):
    async def show(msg: Message, user: User, reply: bool = True) -> None:
        await (msg.reply if reply else msg.answer)(GAME_INFO[key] + "\n\n<i>Only one game can run in a chat at a time.</i>")
    return show


async def _dick_info(msg: Message, user: User, reply: bool = True) -> None:
    await (msg.reply if reply else msg.answer)(
        "🍆 <b>Dick game</b>\n/growdick — once every 24 h your dick randomly grows or shrinks (cm)\n"
        "/pvp <i>cm</i> — bet cm in a group, anyone (or the person you reply to) taps ⚔️ Accept: a random winner takes the cm\n"
        "/dicktop — this group's board, button for the overall board, names are clickable")


# =============================================================== hub
async def hub(uid: int) -> tuple[str, InlineKeyboardMarkup]:
    """🕹 Games: every group game with its commands; solo / daily extras are one tap away (ar:solo)."""
    text = (f"🕹 <b>Games</b>\n{DIV}\n"
            "<b>👥 Group games</b> <i>(one game per chat at a time)</i>\n"
            "🔎 /new /new4 /new5 /new6 · /wlb · /myscore · /wordhelp — WordSeek word guessing\n"
            "🔠 /wordly (/wl) — make words from 8 letters\n"
            "🔐 /hack3-6 <i>amount</i> · /joinhack · /hackdaily · /hstats · /hlb — crack the code, win the pot\n"
            "⛓ /wc (+ /starthard /startelim …) · /join · /flee · /wcmodes · /wcstats · /wclb — Word Chain\n"
            "🐙 /jumble (/jum) · /jskip · /jlb · /jstats — unscramble words\n"
            "🎭 /charades (/describe) — describe it, the host rotates\n"
            "👑 /uno · /ludo · /chess — premium tables in the Mini App, invite by link\n"
            "🎯 /numdrop — guess the secret number with /g 250 · first to find it wins 💎\n"
            "⚡ /tap <i>amount</i> — best-of-3 reflex battle (<code>/tap free</code> to practice) · /taptop\n"
            "💥 /crash <i>amount</i> — best-of-3 word-picture count battle (<code>/crash free</code>) · /crashtop\n"
            "⭕ /ttt <i>[reply/@user]</i> — tic-tac-toe with a friend\n"
            "🤔 /wyr — would you rather? the group votes live\n"
            "🍆 /growdick · /pvp <i>cm</i> · /dicktop — grow daily, fight for cm, group &amp; overall board\n"
            "🛑 /endgame — end the running game in the chat\n\n"
            "<i>Tap a game for how to play 👇</i>")
    rows = [[B(text="🔎 WordSeek", callback_data="ar:ws"), B(text="🔠 Wordly", callback_data="ar:wl")],
            [B(text="🔐 Hack", callback_data="ar:hk"), B(text="⛓ Word Chain", callback_data="ar:wc")],
            [B(text="🐙 Jumble", callback_data="ar:jm"), B(text="🎭 Charades", callback_data="ar:ch")],
            [B(text="⚡ Fastest Tap", callback_data="ar:tap"), B(text="💥 Crash Count", callback_data="ar:cr")],
            [B(text="🎯 Number Drop", callback_data="ar:nd"), B(text="⭕ Tic-Tac-Toe", callback_data="ar:ttt")],
            [B(text="🤔 Would you rather", callback_data="ar:wy")],
            [B(text="👑 UNO · Ludo · Chess", callback_data="ar:pg"), B(text="🍆 Dick game", callback_data="ar:dk")],
            [B(text="🎟 Solo & daily fun ➡️", callback_data="ar:solo")],
            [B(text="🎮 Ella Gaming (free games app)", callback_data="ella:app")],
            back()]
    return text, kb(rows)


async def solo(uid: int) -> tuple[str, InlineKeyboardMarkup]:
    st = await arcade.stats_of(uid)
    text = (f"🎟 <b>Solo &amp; daily fun</b>\n{DIV}\n"
            f"🌟 Reputation <b>{st.get('rep', 0)}</b> · 🎟 Cards <b>{st.get('scratch', 0)}</b> · "
            f"⭕ TTT wins <b>{st.get('ttt_win', 0)}</b>/{st.get('ttt_play', 0)} · 🔤 Hangman wins <b>{st.get('hangman_win', 0)}</b>\n\n"
            f"🎟 /scratch — {arcade.SCRATCH_COST} 💎 card, match 3 to win up to <b>3,000</b>\n"
            "✊ /rps <i>[bet]</i> — rock-paper-scissors vs me · reply to someone or <code>/rps open</code> to play a friend\n"
            "🔤 /hangman — guess the word, win 💎\n"
            "🧩 /riddle · 💡 /fact · 🔮 /horoscope · 🥠 /fortune\n"
            "🌟 reply + / thanks to give rep · /rep (yours or a tagged user's) · /toprep top 10\n"
            f"🏦 /interest — daily interest on your bank (from {arcade.INTEREST_MIN_BANK:,} 💎)")
    rows = [[B(text="🎟 Scratch card", callback_data="ar:sc"), B(text="🔤 Hangman", callback_data="ar:hm")],
            [B(text="🧩 Riddle", callback_data="ar:rd"), B(text="💡 Fun fact", callback_data="ar:fc")],
            [B(text="🔮 Horoscope", callback_data="ar:ho"), B(text="🥠 Fortune", callback_data="ar:fo")],
            [B(text="🏦 Bank interest", callback_data="ar:in"), B(text="🌟 Top reputation", callback_data="ar:tr")],
            [B(text="⬅️ Games", callback_data="ar:hub")]]
    return text, kb(rows)


@router.message(Command("arcade", "games"))
async def arcade_cmd(m: Message, db_user: User):
    text, markup = await hub(db_user.id)
    await m.reply(text, reply_markup=markup)


@router.callback_query(F.data.startswith("ar:"))
async def arcade_nav(cb: CallbackQuery, db_user: User):
    what = cb.data.split(":")[1]
    msg = cb.message
    if what in ("solo", "hub"):                                  # page navigation: edit the same message
        text, markup = await (solo if what == "solo" else hub)(db_user.id)
        await safe_answer(cb)
        return await safe_edit(cb, text, markup)
    table = {"dk": _dick_info, "sc": do_scratch, "hm": do_hangman, "ttt": do_ttt, "wy": do_wyr, "rd": do_riddle, "fc": do_fact,
             "ho": do_horoscope, "fo": do_fortune, "in": do_interest, "tr": do_toprep,
             "tap": speed_h.do_tap_info, "cr": speed_h.do_crash_info,
             **{k: _game_info(k) for k in GAME_INFO}}
    fn = table.get(what)
    if fn is None:
        raise GameError("❌ Unknown button.")
    await safe_answer(cb)
    await fn(msg, db_user, reply=False)


# =============================================================== scratch card
def _sc_kb(gid: str, revealed: list[int], cells: list[str], done: bool) -> InlineKeyboardMarkup:
    rows = []
    for r in range(2):
        rows.append([B(text=cells[i] if i in revealed or done else "🎟", callback_data=f"sc:{gid}:{i}") for i in range(r * 3, r * 3 + 3)])
    if not done:
        rows.append([B(text="✨ Scratch all", callback_data=f"sc:{gid}:a")])
    return kb(rows)


def _sc_text(prize: int, done: bool) -> str:
    if not done:
        return f"🎟 <b>Scratch card</b> <i>(−{arcade.SCRATCH_COST} 💎)</i>\n\nTap the squares to scratch.\n<b>Match 3 symbols</b> to win!"
    if prize:
        return (f"🎟 <b>Scratch card</b>\n\n🎉 <b>Three of a kind!</b> You won <b>{num(prize)}</b> 💎\n"
                f"<i>Net {'+' if prize >= arcade.SCRATCH_COST else ''}{num(prize - arcade.SCRATCH_COST)} 💎 — already in your wallet.</i>")
    return "🎟 <b>Scratch card</b>\n\n💨 No match this time. Try another? /scratch"


async def do_scratch(msg: Message, user: User, reply: bool = True) -> None:
    cells, prize = await arcade.scratch_buy(user.id)
    gid = _gid()
    await kv.put(f"sc:{gid}", json.dumps({"u": user.id, "c": cells, "p": prize, "r": []}), 900)
    await _say(msg, _sc_text(prize, False), _sc_kb(gid, [], cells, False), reply)


@router.message(Command("scratch", "scratchcard"))
async def scratch_cmd(m: Message, db_user: User):
    await do_scratch(m, db_user)


@router.callback_query(F.data.startswith("sc:"))
async def scratch_tap(cb: CallbackQuery):
    _, gid, cell = cb.data.split(":")
    raw = await kv.get(f"sc:{gid}")
    if not raw:
        await safe_edit(cb, "🎟 This card expired. Any prize was already added to your wallet.")
        await safe_answer(cb)
        return
    st = json.loads(raw)
    if cb.from_user.id != st["u"]:
        await safe_answer(cb, "This isn't your card — buy your own with /scratch 🎟", alert=True)
        return
    if cell == "a":
        st["r"] = list(range(6))
    elif int(cell) not in st["r"]:
        st["r"].append(int(cell))
    done = len(st["r"]) >= 6
    if done:
        await kv.take(f"sc:{gid}")
    else:
        await kv.put(f"sc:{gid}", json.dumps(st), 900)
    await safe_edit(cb, _sc_text(st["p"], done), _sc_kb(gid, st["r"], st["c"], done))
    await safe_answer(cb)


# =============================================================== rock paper scissors
def _rps_kb(uid: int, bet: int) -> InlineKeyboardMarkup:
    return kb([[B(text=label, callback_data=f"rp:{uid}:{bet}:{k}") for k, label in arcade.RPS.items()]])


# --- rock paper scissors vs another player (reply to them, /rps @name, or /rps open): both pick in secret, free play
def _rpsp_head(st: dict) -> str:
    b = mention(st["b"], st["bn"]) if st["b"] else "<i>…waiting for an opponent</i>"
    return f"✊ <b>Rock · Paper · Scissors</b>\n{mention(st['a'], st['an'])}  vs  {b}"


def _rpsp_kb(gid: str, st: dict) -> InlineKeyboardMarkup:
    if not st["b"]:
        return kb([[B(text="🎮 Join the game", callback_data=f"rpj:{gid}")]])
    return kb([[B(text=label, callback_data=f"rpp:{gid}:{k}") for k, label in arcade.RPS.items()]])


def _rpsp_wait(st: dict, pa: str = "", pb: str = "") -> str:
    tick = lambda p: "✅ locked in" if p else "⏳ choosing…"
    return f"{_rpsp_head(st)}\n\n<i>Both pick in secret 🤫</i>\n{esc(st['an'])}: {tick(pa)}\n{esc(st['bn'])}: {tick(pb)}"


async def _rpsp_start(msg: Message, user: User, target: int | None) -> None:
    st = {"a": user.id, "an": user.first_name, "b": None, "bn": ""}
    if target:
        if target == user.id:
            raise GameError("😅 You can't play against yourself — use <code>/rps</code> to play me, or <code>/rps open</code> for anyone.")
        st["b"], st["bn"] = target, await _name(target)
    gid = _gid()
    await kv.put(f"rpsp:{gid}", json.dumps(st), 1800)
    tail = (f"\n\n{mention(st['b'], st['bn'])}, you've been challenged! Pick your move:" if st["b"] else "\n\n<i>Anyone can tap Join to play against you.</i>")
    await _say(msg, _rpsp_head(st) + tail, _rpsp_kb(gid, st))


@router.message(Command("rps", "rockpaperscissors"))
async def rps_cmd(m: Message, command: CommandObject, db_user: User):
    arg = (command.args or "").strip().split()
    rt = m.reply_to_message
    if (arg and arg[0].lower() in ("open", "pvp", "vs")) or (arg and arg[0].startswith("@")) or (rt and rt.from_user and not rt.from_user.is_bot and rt.from_user.id != db_user.id):
        target = None
        if not (arg and arg[0].lower() in ("open", "pvp", "vs")):
            target, _ = await resolve_target(m, arg)
        return await _rpsp_start(m, db_user, target)
    bet = 0
    if arg:
        w = await economy.balance(db_user.id)
        bet = parse_amount(arg[0], min(w.balance, R.casino_max_bet)) or 0
        if not bet:
            raise GameError("❌ Invalid bet. Try <code>/rps 200</code>, <code>/rps 2k</code> or just <code>/rps</code> for a free round.")
    head = (f"✊ <b>Rock · Paper · Scissors</b>\n{mention(db_user.id, db_user.first_name)} vs me — "
            + (f"bet <b>{num(bet)}</b> 💎 (win pays x{arcade.RPS_WIN_MULT}, tie = refund)" if bet else "free practice round"))
    await m.reply(f"{head}\n\n<i>Pick your move:</i>", reply_markup=_rps_kb(db_user.id, bet))


@router.callback_query(F.data.startswith("rpj:"))
async def rpsp_join(cb: CallbackQuery):
    gid = cb.data.split(":")[1]
    raw = await kv.get(f"rpsp:{gid}")
    if not raw:
        await safe_edit(cb, "⌛ This game expired. Start a new one with /rps")
        return await safe_answer(cb)
    st = json.loads(raw)
    if st["b"]:
        return await safe_answer(cb, "Someone already joined.", alert=True)
    if cb.from_user.id == st["a"]:
        return await safe_answer(cb, "Wait for another player to join 🙂", alert=True)
    st["b"], st["bn"] = cb.from_user.id, cb.from_user.first_name
    await kv.put(f"rpsp:{gid}", json.dumps(st), 1800)
    await safe_edit(cb, _rpsp_wait(st), _rpsp_kb(gid, st))
    await safe_answer(cb)


@router.callback_query(F.data.startswith("rpp:") | F.data.startswith("rpr:"))
async def rpsp_pick(cb: CallbackQuery):
    parts = cb.data.split(":")
    gid, uid = parts[1], cb.from_user.id
    raw = await kv.get(f"rpsp:{gid}")
    if not raw:
        await safe_edit(cb, "⌛ This game expired. Start a new one with /rps")
        return await safe_answer(cb)
    st = json.loads(raw)
    if uid not in (st["a"], st["b"]):
        return await safe_answer(cb, "You're not in this game. Start your own with /rps ✊", alert=True)
    ka, kb_ = f"rpsk:{gid}:{st['a']}", f"rpsk:{gid}:{st['b']}"            # one key per player's pick: two simultaneous taps can't overwrite each other
    if parts[0] == "rpr":                                                 # rematch with the same two players
        if not (await kv.get(ka) and await kv.get(kb_)):
            return await safe_answer(cb)
        await kv.take(ka)
        await kv.take(kb_)
        await safe_edit(cb, _rpsp_wait(st), _rpsp_kb(gid, st))
        return await safe_answer(cb, "Rematch! Pick your move.")
    pick = parts[2]
    if pick not in arcade.RPS:
        return await safe_answer(cb)
    mine = ka if uid == st["a"] else kb_
    if not st["b"]:
        return await safe_answer(cb)
    if not await kv.set_nx(mine, 1800):
        return await safe_answer(cb, f"You already picked {arcade.RPS.get(await kv.get(mine), '')} 🔒", alert=True)
    await kv.put(mine, pick, 1800)
    pa, pb = await kv.get(ka) or "", await kv.get(kb_) or ""
    if not (pa in arcade.RPS and pb in arcade.RPS):
        await safe_edit(cb, _rpsp_wait(st, pa if pa in arcade.RPS else "", pb if pb in arcade.RPS else ""), _rpsp_kb(gid, st))
        return await safe_answer(cb, f"You picked {arcade.RPS[pick]} 🤫 — waiting for your opponent", alert=True)
    res = arcade.rps_outcome(pa, pb)
    verdict = "🤝 <b>Tie!</b>" if res == "tie" else f"🏆 <b>{esc(st['an'] if res == 'win' else st['bn'])} wins!</b>"
    await safe_edit(cb, f"{_rpsp_head(st)}\n\n{esc(st['an'])}: {arcade.RPS[pa]}\n{esc(st['bn'])}: {arcade.RPS[pb]}\n\n{verdict}",
                    kb([[B(text="🔁 Rematch", callback_data=f"rpr:{gid}")]]))
    await safe_answer(cb)


@router.callback_query(F.data.startswith("rp:"))
async def rps_pick(cb: CallbackQuery):
    _, uid, bet, pick = cb.data.split(":")
    if cb.from_user.id != int(uid):
        await safe_answer(cb, "This game isn't yours. Start your own with /rps ✊", alert=True)
        return
    bet = int(bet)
    bot, res, net = await arcade.rps_play(cb.from_user.id, pick, bet)
    verdict = {"win": "🎉 <b>You win!</b>", "lose": "😢 <b>You lose.</b>", "tie": "🤝 <b>Tie!</b>"}[res]
    money = ""
    if bet:
        money = f"\n<b>{'+' if net > 0 else ''}{num(net)}</b> 💎" if net else "\n<i>Bet refunded.</i>" if res == "tie" else ""
    await safe_edit(cb, f"✊ <b>Rock · Paper · Scissors</b>\n\nYou: {arcade.RPS[pick]}\nMe: {arcade.RPS[bot]}\n\n{verdict}{money}\n\n<i>Play again:</i>",
                    _rps_kb(cb.from_user.id, bet))
    await safe_answer(cb)


# =============================================================== tic-tac-toe
_MARK = {"x": "❌", "o": "⭕", " ": "▫️"}


def _ttt_head(st: dict) -> str:
    o = esc(st["on"]) if st["o"] else "…waiting for a player"
    return f"⭕❌ <b>Tic-Tac-Toe</b> · stake {arcade.TTT_STAKE} 💎\n❌ {esc(st['xn'])}  vs  ⭕ {o}"


def _ttt_board_text(b: str) -> str:
    return "\n".join("".join(_MARK[b[r * 3 + c]] for c in range(3)) for r in range(3))


def _ttt_kb(gid: str, st: dict) -> InlineKeyboardMarkup:
    if not st["o"]:
        return kb([[B(text="🎮 Join the game", callback_data=f"tj:{gid}")]])
    return kb([[B(text=_MARK[st["b"][r * 3 + c]], callback_data=f"ttt:{gid}:{r * 3 + c}") for c in range(3)] for r in range(3)])


async def do_ttt(msg: Message, user: User, target: int | None = None, reply: bool = True) -> None:
    st = {"x": user.id, "xn": user.first_name, "o": None, "on": "", "b": " " * 9, "t": "x"}
    if target:
        if target == user.id:
            raise GameError("😅 You can't play against yourself — leave out the name for an open game.")
        st["o"], st["on"] = target, await _name(target)
        await arcade.ttt_check_funds(target, esc(st["on"]))
    await arcade.ttt_check_funds(user.id, esc(user.first_name))
    gid = _gid()
    await kv.put(f"ttt:{gid}", json.dumps(st), 3600)
    tail = (f"\n\n{mention(st['o'], st['on'])}, you've been challenged! ❌ goes first." if st["o"]
            else "\n\n<i>Anyone can tap Join to play against you.</i>")
    await _say(msg, _ttt_head(st) + tail, _ttt_kb(gid, st), reply)


@router.message(Command("ttt", "tictactoe", "xo"))
async def ttt_cmd(m: Message, command: CommandObject, db_user: User):
    target, _ = await resolve_target(m, (command.args or "").split())
    await do_ttt(m, db_user, target)


@router.callback_query(F.data.startswith("tj:"))
async def ttt_join(cb: CallbackQuery):
    gid = cb.data.split(":")[1]
    raw = await kv.get(f"ttt:{gid}")
    if not raw:
        await safe_edit(cb, "⌛ This game expired. Start a new one with /ttt")
        await safe_answer(cb)
        return
    st = json.loads(raw)
    if st["o"]:
        await safe_answer(cb, "Someone already joined.", alert=True)
        return
    if cb.from_user.id == st["x"]:
        await safe_answer(cb, "Wait for another player to join 🙂", alert=True)
        return
    await arcade.ttt_check_funds(cb.from_user.id, esc(cb.from_user.first_name))
    st["o"], st["on"] = cb.from_user.id, cb.from_user.first_name
    await kv.put(f"ttt:{gid}", json.dumps(st), 3600)
    await safe_edit(cb, f"{_ttt_head(st)}\n\n❌ {esc(st['xn'])} goes first.", _ttt_kb(gid, st))
    await safe_answer(cb)


@router.callback_query(F.data.startswith("ttt:"))
async def ttt_move(cb: CallbackQuery):
    _, gid, cell = cb.data.split(":")
    raw = await kv.get(f"ttt:{gid}")
    if not raw:
        await safe_edit(cb, "⌛ This game expired. Start a new one with /ttt")
        await safe_answer(cb)
        return
    st = json.loads(raw)
    uid = cb.from_user.id
    if uid not in (st["x"], st["o"]):
        await safe_answer(cb, "You're not in this game. Start your own with /ttt ⭕", alert=True)
        return
    if uid != (st["x"] if st["t"] == "x" else st["o"]):
        await safe_answer(cb, "It's not your turn ⏳")
        return
    i = int(cell)
    if st["b"][i] != " ":
        await safe_answer(cb, "That square is taken.")
        return
    if not await kv.set_nx(f"ttl:{gid}:{uid}", 0.25):    # tiny per-player lock against double taps (never blocks the opponent)
        await safe_answer(cb)
        return
    b = list(st["b"])
    b[i] = st["t"]
    st["b"] = "".join(b)
    res = arcade.ttt_over(st["b"])
    if res:
        if not await kv.take(f"ttt:{gid}"):
            await safe_answer(cb)
            return
        winner = st["x"] if res == "x" else st["o"] if res == "o" else None
        moved = await arcade.ttt_record(winner, st["x"], st["o"])
        who = (f"🏆 <b>{mention(winner, st['xn'] if res == 'x' else st['on'])} wins!</b>"
               f"{f' +{moved} 💎 (taken from the loser)' if moved else ' (no diamonds moved: daily limit with this player)'}" if winner else "🤝 <b>It's a draw!</b>")
        await safe_edit(cb, f"{_ttt_head(st)}\n\n{_ttt_board_text(st['b'])}\n\n{who}\n<i>Rematch: /ttt</i>")
    else:
        st["t"] = "o" if st["t"] == "x" else "x"
        await kv.put(f"ttt:{gid}", json.dumps(st), 3600)
        nxt = st["xn"] if st["t"] == "x" else st["on"]
        await safe_edit(cb, f"{_ttt_head(st)}\n\nTurn: {_MARK[st['t']]} <b>{esc(nxt)}</b>", _ttt_kb(gid, st))
    await safe_answer(cb)


# =============================================================== hangman
def _hm_text(st: dict, name: str, end: str = "") -> str:
    wrong = [c for c in st["g"] if c not in st["w"]]
    lives = "❤️" * st["l"] + "🖤" * (arcade.HANGMAN_LIVES - st["l"])
    return (f"🔤 <b>Hangman</b> · {st['c']}\n{esc(name)}\n\n<code>{arcade.hangman_mask(st['w'], st['g'])}</code>\n\n"
            f"{lives}\n❌ Wrong: {' '.join(wrong) or '—'}{end}")


def _hm_kb(gid: str, st: dict) -> InlineKeyboardMarkup:
    cells = [B(text="·" if L in st["g"] else L, callback_data="hm:x" if L in st["g"] else f"hm:{gid}:{L}") for L in arcade.ALPHABET]
    return kb([cells[i:i + 7] for i in range(0, 26, 7)])


async def do_hangman(msg: Message, user: User, reply: bool = True) -> None:
    await arcade.hangman_start(user.id)
    cat, word = arcade.hangman_pick()
    st = {"u": user.id, "n": user.first_name, "w": word, "c": cat, "g": "", "l": arcade.HANGMAN_LIVES}
    gid = _gid()
    await kv.put(f"hm:{gid}", json.dumps(st), 1800)
    await _say(msg, _hm_text(st, user.first_name) + "\n\n<i>Pick letters. Fewer mistakes = bigger prize!</i>", _hm_kb(gid, st), reply)


@router.message(Command("hangman", "hang"))
async def hangman_cmd(m: Message, db_user: User):
    await do_hangman(m, db_user)


@router.callback_query(F.data.startswith("hm:"))
async def hangman_pick(cb: CallbackQuery):
    parts = cb.data.split(":")
    if len(parts) < 3:                                  # an already-used letter
        await safe_answer(cb, "You already tried that letter.")
        return
    gid, letter = parts[1], parts[2]
    raw = await kv.get(f"hm:{gid}")
    if not raw:
        await safe_edit(cb, "⌛ This hangman game expired. Start a new one with /hangman")
        await safe_answer(cb)
        return
    st = json.loads(raw)
    if cb.from_user.id != st["u"]:
        await safe_answer(cb, "This isn't your game. Start your own with /hangman 🔤", alert=True)
        return
    if letter not in arcade.ALPHABET or letter in st["g"]:
        await safe_answer(cb)
        return
    st["g"] += letter
    if letter not in st["w"]:
        st["l"] -= 1
    won = all(ch in st["g"] for ch in st["w"])
    lost = st["l"] <= 0
    if won or lost:
        if not await kv.take(f"hm:{gid}"):
            await safe_answer(cb)
            return
        amount = await arcade.hangman_finish(st["u"], gid, won, st["l"])
        end = (f"\n\n🎉 <b>Solved!</b> The word was <b>{st['w']}</b>\nYou won <b>+{num(amount)}</b> 💎" if won
               else f"\n\n💀 <b>Game over.</b> The word was <b>{st['w']}</b>")
        st["g"] += st["w"]                               # reveal everything
        await safe_edit(cb, _hm_text(st, st["n"], end))
    else:
        await kv.put(f"hm:{gid}", json.dumps(st), 1800)
        await safe_edit(cb, _hm_text(st, st["n"]), _hm_kb(gid, st))
    await safe_answer(cb)


# =============================================================== would you rather
def _wy_names(votes: dict, names: dict, side: int) -> str:
    who = [esc(names.get(u, "Player")) for u, v in votes.items() if v == side]
    if not who:
        return ""
    shown = ", ".join(who[:12]) + (f" +{len(who) - 12}" if len(who) > 12 else "")
    return f"\n<i>{shown}</i>"


def _wy_text(q: tuple[str, str], votes: dict, names: dict | None = None) -> str:
    names = names or {}
    a = sum(1 for v in votes.values() if v == 0)
    b = sum(1 for v in votes.values() if v == 1)
    tot = max(1, a + b)
    return (f"🤔 <b>Would you rather…</b>\n\n🅰️ {esc(q[0])}\n{bar(a, tot)} <b>{a}</b> ({round(100 * a / tot) if a + b else 0}%){_wy_names(votes, names, 0)}\n\n"
            f"🅱️ {esc(q[1])}\n{bar(b, tot)} <b>{b}</b> ({round(100 * b / tot) if a + b else 0}%){_wy_names(votes, names, 1)}\n\n"
            f"<i>{a + b} vote{'s' if a + b != 1 else ''} · tap to vote (you can change it)</i>")


def _wy_kb(gid: str) -> InlineKeyboardMarkup:
    return kb([[B(text="🅰️ Option A", callback_data=f"wy:{gid}:0"), B(text="🅱️ Option B", callback_data=f"wy:{gid}:1")],
               [B(text="🔁 Another one", callback_data="ar:wy")]])


async def do_wyr(msg: Message, user: User, reply: bool = True) -> None:
    idx = deck.draw("wyr", len(arcade.WYR), deck.chat_of(msg))      # shuffle-bag: no repeats until all were shown
    gid = _gid()
    await kv.put(f"wy:{gid}", json.dumps({"q": idx, "v": {}, "n": {}}), 86400)
    await _say(msg, _wy_text(arcade.WYR[idx], {}), _wy_kb(gid), reply)


@router.message(Command("wyr", "wouldyourather"))
async def wyr_cmd(m: Message, db_user: User):
    await do_wyr(m, db_user)


@router.callback_query(F.data.startswith("wy:"))
async def wyr_vote(cb: CallbackQuery):
    _, gid, choice = cb.data.split(":")
    raw = await kv.get(f"wy:{gid}")
    if not raw:
        await safe_answer(cb, "This poll expired. Start a new one with /wyr", alert=True)
        return
    st = json.loads(raw)
    uid = str(cb.from_user.id)
    st["v"][uid] = int(choice)
    st.setdefault("n", {})[uid] = cb.from_user.first_name or "Player"
    await kv.put(f"wy:{gid}", json.dumps(st), 86400)
    await safe_edit(cb, _wy_text(arcade.WYR[st["q"]], st["v"], st["n"]), _wy_kb(gid))
    await safe_answer(cb, "Vote saved ✅")


# =============================================================== riddle & fact
RIDDLE_HINT = "<i>Just type your answer in the chat - I'll tell you if it's right!</i>"


_LIVE_RIDDLES = 0                                       # how many live riddles were added to arcade.RIDDLES (capped, so memory stays small)


async def _live_riddle_idx() -> int | None:
    """A fresh riddle from the web, appended to the riddle list so the usual answer check works; None -> use the built-in ones."""
    global _LIVE_RIDDLES
    if _LIVE_RIDDLES >= 300:
        return None
    r = await webtools.live_riddle()
    if not r:
        return None
    for i in range(len(arcade.RIDDLES) - 1, max(len(arcade.RIDDLES) - 1 - _LIVE_RIDDLES, -1), -1):      # same riddle again: reuse it
        if arcade.RIDDLES[i][0] == r[0]:
            return i
    arcade.RIDDLES.append(r)
    _LIVE_RIDDLES += 1
    return len(arcade.RIDDLES) - 1


_TASKS: set = set()
RIDDLE_SECONDS = 30
_AGAIN = kb([[B(text="🔁 Another riddle", callback_data="ar:rd")]])


def _timer_line(left: int) -> str:
    return f"⏳ <b>{left}s</b> left - type your answer in the chat!"


async def _reveal_later(bot, chat_id: int, mid: int, idx: int) -> None:
    """The riddle message counts down (edited every 5 s). At 0, or when nobody solved it: the answer comes as its own message with "Another riddle"."""
    key = f"{idx}:{mid}"
    try:
        left = RIDDLE_SECONDS
        while left > 0:
            await asyncio.sleep(5)
            left -= 5
            if await kv.get(f"rdc:{chat_id}") != key:
                return                                                 # solved already, or a newer riddle replaced it
            if left > 0:
                await safe_edit_msg(bot, chat_id, mid, _riddle_text(idx, _timer_line(left)))
        if await kv.get(f"rdc:{chat_id}") != key or await kv.take(f"rdc:{chat_id}") is None:
            return
        await safe_edit_msg(bot, chat_id, mid, _riddle_text(idx, "⏰ <b>Time's up!</b>"))
        await bot.send_message(chat_id, f"💡 <b>Answer:</b> {esc(arcade.RIDDLES[idx][1])}", reply_markup=_AGAIN, reply_to_message_id=mid)
    except Exception:
        log.debug("riddle timer failed", exc_info=True)


def _riddle_text(idx: int, done: str = "") -> str:
    return f"🧩 <b>Riddle</b>\n\n{esc(arcade.RIDDLES[idx][0])}\n\n" + (done or RIDDLE_HINT)


async def do_riddle(msg: Message, user: User, reply: bool = True) -> None:
    idx = await _live_riddle_idx()
    if idx is None:
        idx = deck.draw("riddle", len(arcade.RIDDLES), deck.chat_of(msg))
    sent = await _say(msg, _riddle_text(idx, _timer_line(RIDDLE_SECONDS)), None, reply)      # no button here: the answer comes as its own message below, with "Another riddle"
    await kv.put(f"rdc:{sent.chat.id}", f"{idx}:{sent.message_id}", 600)       # the chat's open riddle (10 min): a plain message with the right answer solves it
    t = asyncio.create_task(_reveal_later(sent.bot, sent.chat.id, sent.message_id, idx))
    _TASKS.add(t)
    t.add_done_callback(_TASKS.discard)


@router.message(Command("riddle"))
async def riddle_cmd(m: Message, db_user: User):
    await do_riddle(m, db_user)


async def riddle_run(m: Message) -> bool:
    """Any message in a chat with an open riddle is an answer (reply or plain text). True when it solved the riddle."""
    raw = await kv.get(f"rdc:{m.chat.id}")
    if raw is None:
        return False
    idx, mid = (int(x) for x in raw.split(":"))
    rep = m.reply_to_message
    direct = bool(rep and rep.message_id == mid)
    if not direct and len(m.text) > 60:                  # a long chat message is not an answer attempt
        return False
    q, a = arcade.RIDDLES[idx]
    who = esc(m.from_user.first_name or "Player")
    if arcade.riddle_ok(m.text, a):
        if await kv.take(f"rdc:{m.chat.id}") is None:    # somebody else solved it a moment ago
            return False
        await safe_edit_msg(m.bot, m.chat.id, mid, _riddle_text(idx, f"✅ <b>Solved by {who}</b>"))           # the timer stops
        await m.reply(f"✅ <b>Right!</b> {who} got it - {esc(a)}", reply_markup=_AGAIN)         # ONE answer message with the "Another riddle" button
        return True
    if direct:                                            # only a reply to the riddle is marked wrong; ordinary chat is never touched
        await m.reply("❌ <b>Wrong</b> - try again!")
    return False                                          # still normal chat for everybody else


async def safe_edit_msg(bot, chat_id: int, mid: int, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    try:
        await bot.edit_message_text(text, chat_id=chat_id, message_id=mid, reply_markup=markup)
    except Exception:
        pass


async def do_fact(msg: Message, user: User, reply: bool = True) -> None:
    fact = await webtools.live_fact() or deck.pick('fact', arcade.FACTS, deck.chat_of(msg))
    await _say(msg, f"💡 <b>Did you know?</b>\n\n{esc(fact)}",
               kb([[B(text="🔁 Another fact", callback_data="ar:fc")]]), reply)


@router.message(Command("fact", "facts"))
async def fact_cmd(m: Message, db_user: User):
    await do_fact(m, db_user)


# =============================================================== horoscope & fortune
def _ho_kb() -> InlineKeyboardMarkup:
    btns = [B(text=f"{e} {n}", callback_data=f"ho:{n}") for e, n in arcade.SIGNS]
    return kb([btns[i:i + 3] for i in range(0, 12, 3)])


async def _horoscope_text(sign: str) -> str:
    live = await webtools.live_horoscope(sign)
    if not live:
        return arcade.horoscope(sign)
    emoji, name = next((e, n) for e, n in arcade.SIGNS if n.lower() == sign.lower())
    return f"{emoji} <b>{name}</b>\n{esc(live)}"


async def do_horoscope(msg: Message, user: User, reply: bool = True, sign: str | None = None) -> None:
    if sign:
        await _say(msg, "🔮 <b>Daily horoscope</b>\n\n" + await _horoscope_text(sign), kb([[B(text="🔮 Other signs", callback_data="ar:ho")]]), reply)
    else:
        await _say(msg, "🔮 <b>Daily horoscope</b>\n\nPick your sign:", _ho_kb(), reply)


@router.message(Command("horoscope", "zodiac"))
async def horoscope_cmd(m: Message, command: CommandObject, db_user: User):
    sign = arcade.find_sign(command.args or "")
    if command.args and not sign:
        raise GameError("🔮 I don't know that sign. Try <code>/horoscope leo</code> or just <code>/horoscope</code>.")
    await do_horoscope(m, db_user, sign=sign)


@router.callback_query(F.data.startswith("ho:"))
async def horoscope_pick(cb: CallbackQuery):
    sign = arcade.find_sign(cb.data.split(":")[1])
    if not sign:
        raise GameError("❌ Unknown sign.")
    await safe_edit(cb, "🔮 <b>Daily horoscope</b>\n\n" + await _horoscope_text(sign), kb([[B(text="🔮 Other signs", callback_data="ar:ho")]]))
    await safe_answer(cb)


async def do_fortune(msg: Message, user: User, reply: bool = True) -> None:
    text = arcade.fortune(user.id)
    day = arcade.today_ist().isoformat()
    live = await webtools.live_fortune(user.id, day)
    if live:                                              # same cookie layout, the wise line comes from the web
        import re as _re
        text = _re.sub(r"<i>.*?</i>\n\n🍀", lambda _m: f"<i>{esc(live)}</i>\n\n🍀", text, count=1, flags=_re.S)
    await _say(msg, text, None, reply)


@router.message(Command("fortune", "cookie"))
async def fortune_cmd(m: Message, db_user: User):
    await do_fortune(m, db_user)


# =============================================================== reputation
@router.message(Command("rep", "respect"))
async def rep_cmd(m: Message, command: CommandObject, db_user: User):
    """Your own reputation, or - reply / tag / @username / id - somebody else's. (Points are given by replying "+" / "thanks" / "-".)"""
    target, _ = await resolve_target(m, (command.args or "").split())
    uid = target if target is not None else db_user.id
    total = await arcade.rep_of(uid)
    who = "Your" if uid == db_user.id else f"{mention(uid, await _name(uid))}'s"
    await m.reply(f"🌟 {who} reputation: <b>{num(total)}</b>\n<i>Give it by replying to someone's message with + · +1 · thanks (or - · -1 · noob to take it).</i>")


async def rep_run(m: Message) -> None:
    """Replying to someone with + / +1 / thanks gives +1 reputation, - / -1 / noob takes 1."""
    d = rep_words.vote(m.text)
    src = m.reply_to_message
    if not d or not m.from_user or not src.from_user or src.from_user.is_bot or src.from_user.id == m.from_user.id:
        return
    if not await kv.set_nx(f"rp:{m.from_user.id}:{src.from_user.id}", 300):      # same pair: once per 5 min
        return
    try:
        total = await arcade.vote_rep(m.from_user.id, src.from_user.id, d)
    except GameError:
        return
    word = "+1 reputation" if d > 0 else "-1 reputation"
    await m.reply(f"{'🌟' if d > 0 else '👎'} {mention(m.from_user.id, m.from_user.first_name)} gave <b>{word}</b> to {mention(src.from_user.id, src.from_user.first_name)}\n"
                  f"<i>They now have {num(total)} 🌟</i>")


class ChatGamesMiddleware(BaseMiddleware):
    """Outer middleware for things typed as normal group messages (riddle answers, + / thanks reputation). The core middleware drops group
    chatter that isn't addressed to the bot, so these have to look at the message before it. Never changes the message."""

    async def __call__(self, handler, event, data):
        if isinstance(event, Message) and event.text and event.from_user and not event.text.startswith("/") and event.chat.type in ("group", "supergroup"):
            try:
                if await riddle_run(event):
                    return None
                if event.reply_to_message:
                    await rep_run(event)
            except Exception:
                log.exception("chat games middleware error")
        return await handler(event, data)


REP_PER = 10


async def toprep_view(page: int = 0) -> tuple[str, InlineKeyboardMarkup | None]:
    """Reputation board, REP_PER players per page with ◀️ ▶️ (shared: anyone's tap turns the page)."""
    rows, total = await arcade.top_rep_page(0, REP_PER)
    if not total:
        return "🌟 Nobody has reputation yet. Be the first: reply to a friend with /rep", None
    page = paging.clamp(page, total, REP_PER)
    pages = paging.total_pages(total, REP_PER)
    if page:
        rows, _ = await arcade.top_rep_page(page, REP_PER)
    medals = ["🥇", "🥈", "🥉"]
    lines = []
    for i, (uid, name, v) in enumerate(rows):
        rank = page * REP_PER + i + 1
        lines.append(f"{medals[rank - 1] if rank <= 3 else f'{rank}.'} {mention(uid, name)} — <b>{num(v)}</b> 🌟")
    text = f"🌟 <b>Top reputation</b>\n{DIV}\n" + "\n".join(lines) + (paging.footer(page, pages) if pages > 1 else "")
    row = paging.nav(lambda p: f"trp:{p}", page, pages)
    return text, (kb([row]) if row else None)


async def do_toprep(msg: Message, user: User, reply: bool = True) -> None:
    text, markup = await toprep_view(0)
    await _say(msg, text, markup, reply)


@router.callback_query(F.data.startswith("trp:"))
async def toprep_page(cb: CallbackQuery):
    text, markup = await toprep_view(int(cb.data.split(":")[1]))
    await safe_edit(cb, text, markup)
    await safe_answer(cb)


@router.message(Command("toprep", "reps"))
async def toprep_cmd(m: Message, db_user: User):
    await do_toprep(m, db_user)


# =============================================================== bank interest
async def do_interest(msg: Message, user: User, reply: bool = True) -> None:
    amt, bank = await arcade.claim_interest(user.id)
    await _say(msg, f"🏦 <b>Bank interest</b>\n\n+<b>{num(amt)}</b> 💎 added to your bank ({arcade.INTEREST_RATE:.0%}, max {arcade.INTEREST_CAP})\n"
                    f"Bank balance: <b>{num(bank)}</b> 💎\n<i>Come back tomorrow!</i>", None, reply)


@router.message(Command("interest"))
async def interest_cmd(m: Message, db_user: User):
    await do_interest(m, db_user)
