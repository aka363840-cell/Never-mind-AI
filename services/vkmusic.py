"""VK Music: `/getsong <song>` finds a track through a music source bot with the owner's own Telegram account(s) (Telethon) and sends
it as audio. Ported from the standalone vkmusic bot so it runs INSIDE this bot (same Bot, same polling, no second token).

Everything is optional and secret-free in the code. Railway -> Variables:
    VK_SESSION           Telethon string session of the account that talks to the source bot   (required, keep it secret)
    VK_EXTRA_SESSIONS    more sessions (comma / space / newline separated) - the pool shares the load (optional)
    VK_ALLOWED_USERS     comma separated user ids allowed to use /getsong (empty = everybody)
    VK_BOT               the source bot (default @vkmusic_bot)
    TELEGRAM_API_ID, TELEGRAM_API_HASH   the same two variables the member-list module uses
Without VK_SESSION the command just says it is not set up and nothing else changes."""
import asyncio
import contextvars
import hashlib
import html
import json
import logging
import os
import random
import re
import shutil
import subprocess
import tempfile
import aiohttp
import time
import uuid

from aiogram import F, Router
from aiogram.exceptions import TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from telethon import TelegramClient, events, functions
from telethon.errors import FloodWaitError
from telethon.network import MTProtoSender
from telethon.sessions import StringSession
from telethon.tl.alltlobjects import LAYER

log = logging.getLogger("vkmusic")


def env_str(name: str, default: str = "") -> str:
    v = (os.getenv(name) or default).strip().strip('"').strip("'")
    return v.lstrip("= ").strip()            # a value pasted as "=300" must not crash the bot at start-up


OWNER_SESSION = env_str("VK_SESSION")
API_HASH = env_str("TELEGRAM_API_HASH")
try:
    API_ID = int(env_str("TELEGRAM_API_ID") or 0)
except ValueError:
    API_ID = 0

ALLOWED_IDS = {
    int(x)
    for x in env_str("VK_ALLOWED_USERS").replace(" ", "").split(",")
    if x.isdigit()
}

VK_BOT = env_str("VK_BOT", "@vkmusic_bot") or "@vkmusic_bot"


def _split_sessions(raw: str):
    """VK_EXTRA_SESSIONS can be one per line, comma or semicolon separated."""
    out = []
    for part in re.split(r"[\s,;]+", raw or ""):
        part = part.strip()
        if len(part) > 40 and part not in out:
            out.append(part)
    return out


SESSION_LIST = ([OWNER_SESSION] if OWNER_SESSION else []) + [
    s for s in _split_sessions(env_str("VK_EXTRA_SESSIONS")) if s != OWNER_SESSION
]


def configured() -> bool:
    return bool(API_ID and API_HASH and SESSION_LIST)


_DATA = env_str("VK_DATA_DIR") or ("/data/vkmusic" if os.path.isdir("/data") else "vkmusic_data")
try:
    os.makedirs(_DATA, exist_ok=True)
except OSError:
    _DATA = tempfile.gettempdir()
CACHE_FILE = os.path.join(_DATA, "audio_cache_v4.json")
EXPORT_FILE = os.path.join(_DATA, "exported_auths.json")
DOWNLOAD_DIR = os.path.join(tempfile.gettempdir(), "vkmusic_downloads")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

MAX_PARALLEL = max(1, int(env_str("MAX_PARALLEL", "2") or 2))
ACC_MIN_INTERVAL = max(0.0, float(env_str("ACC_MIN_INTERVAL", "1.0") or 1.0))
ACC_BURST = max(1.0, float(env_str("ACC_BURST", "3") or 3.0))

BOTAPI_MAX_BYTES = 19_500_000

SEND_LANES = max(1, min(8, int(env_str("SEND_LANES", "3") or 3)))
SEND_FLOOD_PAD = max(0.0, float(env_str("SEND_FLOOD_PAD", "1.5") or 1.5))
SEND_MAX_TRIES = max(1, min(8, int(env_str("SEND_MAX_TRIES", "4") or 4)))
SEND_MAX_WAIT = max(5.0, float(env_str("SEND_MAX_WAIT", "180") or 180))

bot = None                       # set by setup(bot) at start-up
_tasks: list = []
router = Router(name="getsong")  # /getsong + its buttons
relay_router = Router(name="getsong_relay")   # must be FIRST in the dispatcher (see _is_relay)

button_registry = {}
session_locks = {}

NUMBERED_LIST_RE = re.compile(r"(?m)^\s*[1-8][\.\)]\s+")
QUALITY_RE = re.compile(r"(\d{2,4})\s*(?:kbps|kb/s|kbit/s|kbit|кб/с|кбит)", re.IGNORECASE)


def best_quality_button(texts):
    """Pick the highest-quality option the source bot offers (320 > 192 > 128)."""
    best, best_k = None, -1.0
    for t in texts:
        low = (t or "").lower()
        m = QUALITY_RE.search(low)
        k = float(m.group(1)) if m else 0.0
        if any(w in low for w in ("flac", "lossless", "original", "hq")):
            k = max(k, 999.0)
        if k > best_k:
            best, best_k = t, k
    return best
BRAND_RE = re.compile(r"@?vkmusic_bot|vk\s*music\s*bot", re.I)
DIGITS = {str(i) for i in range(1, 10)}

BLOCKED_BUTTON_KEYWORDS = [
    "br:", "br：", "lossless", "title",
    "tiktok", "instagram", "download video",
    "find music", "vkmusic", "vk music",
]


# ================= DELIVERY LANES =================
class DeliveryBusy(RuntimeError):
    """Every send lane is throttled and waiting longer would just look frozen."""

    def __init__(self, wait: float):
        self.wait = max(1.0, float(wait))
        super().__init__(f"delivery throttled for {int(self.wait)}s")


class DeliveryLane:
    __slots__ = ("idx", "lock", "not_before", "floods", "jobs", "sends")

    def __init__(self, idx: int):
        self.idx = idx
        self.lock = asyncio.Lock()
        self.not_before = 0.0
        self.floods = 0
        self.jobs = 0
        self.sends = 0

    def flood(self, seconds: float) -> None:
        self.floods += 1
        self.not_before = max(self.not_before, time.time() + seconds + SEND_FLOOD_PAD)


LANES = [DeliveryLane(i) for i in range(SEND_LANES)]


async def _lane_take():
    """Take the first lane that is free and not cooling.

    If every lane is busy or cooling, wait for the soonest one - never for the
    slowest, which is what a single global lock used to do.
    """
    while True:
        now = time.time()
        soonest = None
        busy = False
        for lane in sorted(LANES, key=lambda l: (l.not_before, l.idx)):
            if lane.lock.locked():
                busy = True
                continue
            if lane.not_before > now:
                wait = lane.not_before - now
                soonest = wait if soonest is None else min(soonest, wait)
                continue
            await lane.lock.acquire()
            return lane
        await asyncio.sleep(min(2.0, max(0.05, soonest if soonest is not None else 0.05)))


_REQ: contextvars.ContextVar = contextvars.ContextVar("vk_requester", default=None)
LIST_CLOSE_AFTER = max(0.0, float(env_str("VK_LIST_CLOSE", "300") or 300))      # seconds the result list stays open


def _requester(user) -> None:
    """Remember who asked, for the 'Requested by' line under the song (same task = same context)."""
    _REQ.set((user.id, user.full_name) if user else None)


def _caption() -> dict:
    r = _REQ.get()
    if not r:
        return {}
    return {"caption": f'🎧 Requested by <a href="tg://user?id={int(r[0])}">{html.escape((r[1] or "User")[:40])}</a>', "parse_mode": "HTML"}


def _spawn(coro) -> None:
    t = asyncio.create_task(coro)
    _tasks.append(t)
    t.add_done_callback(lambda x: _tasks.remove(x) if x in _tasks else None)


def _close_list(msg) -> None:
    """The results list is deleted after VK_LIST_CLOSE seconds (default 5 min)."""
    if not LIST_CLOSE_AFTER or msg is None:
        return

    async def _later():
        await asyncio.sleep(LIST_CLOSE_AFTER)
        try:
            await msg.delete()
        except Exception:
            pass
    _spawn(_later())


DELETE_AFTER = max(0.0, float(env_str("VK_DELETE_AFTER", "60") or 60))     # seconds; 0 = keep the song


def _expire(sent) -> None:
    """The song message is removed after VK_DELETE_AFTER seconds (default 60) and a short note takes its place."""
    if not DELETE_AFTER or sent is None or bot is None:
        return
    chat_id, msg_id = sent.chat.id, sent.message_id

    async def _later():
        await asyncio.sleep(DELETE_AFTER)
        try:
            await bot.delete_message(chat_id, msg_id)
        except Exception:
            return
        try:
            await bot.send_message(
                chat_id, "🗑 Song removed (copyright / keeping the chat clean). Send /getsong <song name> to get it again.",
                parse_mode=None)
        except Exception:
            pass
    _spawn(_later())


async def deliver(factory):
    """Run one Bot API send on a lane, honouring that lane's own retry_after.

    `factory` is called fresh on every attempt, so a retry re-issues the call
    instead of replaying a half-consumed one.
    """
    last = None
    for attempt in range(1, SEND_MAX_TRIES + 1):
        lane = await _lane_take()
        lane.jobs += 1
        try:
            sent = await factory()
            lane.sends += 1
            _expire(sent)
            return sent
        except (TelegramRetryAfter, FloodWaitError) as e:
            wait = float(getattr(e, "retry_after", None) or getattr(e, "seconds", None) or 30)
            lane.flood(wait)
            last = e
            log.warning(
                "send lane %d throttled for %ss (attempt %d/%d)",
                lane.idx, int(wait), attempt, SEND_MAX_TRIES,
            )
            # A wait this long is a Telegram-wide penalty; holding the request
            # open would just look like a hang. Tell the user instead.
            if wait > SEND_MAX_WAIT:
                raise DeliveryBusy(wait) from e
        finally:
            lane.lock.release()

    raise DeliveryBusy(getattr(last, "seconds", 60) or 60) from last


def lane_stats() -> dict:
    now = time.time()
    cooling = sum(1 for l in LANES if l.not_before > now)
    return {
        "lanes": len(LANES),
        "cooling": cooling,
        "floods": sum(l.floods for l in LANES),
        "sends": sum(l.sends for l in LANES),
    }


def busy_text(wait: float) -> str:
    mins = max(1, int(float(wait) // 60) + 1)
    return (
        f"⏳ Telegram is throttling delivery right now (~{mins} min). "
        "Nothing was lost — send it again in a moment."
    )


# ================= USER RATE LIMITS =================
# The account pool protects Telegram from *us*. This protects the pool from a
# single user. Sliding window, not a daily quota: a hit only counts while it is
# still inside the window and the window is rechecked on every request, so the
# budget refills continuously and nothing carries over into the next day.
#
# Four layers, in the order they are checked:
#   1. busy   - this user's previous request is still running (hard serialisation)
#   2. gap    - last request was < N seconds ago (double-taps, bursts)
#   3. window - N requests already inside the last M seconds (sustained spam)
#   4. global - optional shared ceiling so many users cannot pile up at once
#
# The window alone is not enough: requests are slow (download + upload), so a
# user who waits for each result never reaches N starts per M seconds no matter
# how many songs they pull. That is why `busy` exists - one job per user at a
# time means the ceiling is the ceiling, whether the user waits or not.
#
# A blocked request is dropped before an account, download or upload is touched,
# so it costs nothing. The notice itself is throttled (NOTICE_EVERY): answering
# every spam attempt would just be the flood we are trying to prevent. After
# SPAM_STRIKES blocks in a row the user gets one plain "this is being dropped"
# warning instead of the regular hint.
SEARCH_LIMIT = max(1, int(env_str("SEARCH_LIMIT", "5") or 5))           # searches ...
SEARCH_WINDOW = max(5.0, float(env_str("SEARCH_WINDOW", "180") or 180)) # ... per seconds
SEARCH_GAP = max(0.0, float(env_str("SEARCH_GAP", "5") or 5))           # between two searches
TAP_LIMIT = max(1, int(env_str("TAP_LIMIT", "10") or 10))               # button taps ...
TAP_WINDOW = max(5.0, float(env_str("TAP_WINDOW", "120") or 120))       # ... per seconds
TAP_GAP = max(0.0, float(env_str("TAP_GAP", "1.5") or 1.5))             # between two taps
# A job that has been "running" for longer than this is treated as dead and the
# user is let through again, so one crash cannot lock somebody out forever.
INFLIGHT_STALE = max(30.0, float(env_str("INFLIGHT_STALE", "180") or 180))
# Shared ceiling for searches across everyone (0 = off). Worth turning on with a
# small account pool: 6 users searching at once is still 36 source-bot calls.
GLOBAL_LIMIT = max(0, int(env_str("GLOBAL_LIMIT", "0") or 0))
GLOBAL_WINDOW = max(5.0, float(env_str("GLOBAL_WINDOW", "60") or 60))
NOTICE_EVERY = max(1.0, float(env_str("NOTICE_EVERY", "7") or 7))
SPAM_STRIKES = max(1, int(env_str("SPAM_STRIKES", "6") or 6))

_search_hits = {}
_tap_hits = {}
_strikes = {}
_global_hits = []
_noticed_at = {}
_inflight = {}   # uid -> (kind, started_at): the job this user is running now


class Limited:
    """Why a request was dropped, and how long until the next one fits."""

    __slots__ = ("kind", "reason", "wait")

    def __init__(self, kind: str, reason: str, wait: float):
        self.kind = kind      # "search" | "tap"
        self.reason = reason  # "gap" | "window" | "global"
        self.wait = max(0.0, float(wait))


def _trim(hits, now, window):
    while hits and hits[0] <= now - window:
        hits.pop(0)


def _peek(hits, uid, limit, window, gap):
    """(reason, wait) for one user. Records nothing."""
    now = time.time()
    lst = hits.setdefault(uid, [])
    _trim(lst, now, window)
    if lst and gap and now - lst[-1] < gap:
        return "gap", gap - (now - lst[-1])
    if len(lst) >= limit:
        return "window", max(1.0, window - (now - lst[0]))
    return None, 0.0


def _peek_global():
    if GLOBAL_LIMIT <= 0:
        return None, 0.0
    now = time.time()
    _trim(_global_hits, now, GLOBAL_WINDOW)
    if len(_global_hits) >= GLOBAL_LIMIT:
        return "global", max(1.0, GLOBAL_WINDOW - (now - _global_hits[0]))
    return None, 0.0


def _prune_hits():
    """Forget idle users so a long-running bot does not grow dicts forever."""
    if len(_inflight) > 500:
        now = time.time()
        for uid in [u for u, v in _inflight.items() if now - v[1] >= INFLIGHT_STALE]:
            _inflight.pop(uid, None)
    if len(_search_hits) + len(_tap_hits) < 2000:
        return
    now = time.time()
    for hits, window in ((_search_hits, SEARCH_WINDOW), (_tap_hits, TAP_WINDOW)):
        for uid in [u for u, lst in hits.items() if not lst or lst[-1] <= now - window]:
            hits.pop(uid, None)


def _strike(uid) -> None:
    now = time.time()
    lst = [t for t in _strikes.get(uid, []) if t > now - max(120.0, SEARCH_WINDOW)]
    lst.append(now)
    _strikes[uid] = lst
    if len(_strikes) > 5000:
        for u in [u for u, v in _strikes.items() if not v or v[-1] < now - 300]:
            _strikes.pop(u, None)


def strikes(uid) -> int:
    try:
        return len(_strikes.get(int(uid), []))
    except (TypeError, ValueError):
        return 0


def allow(kind: str, uid):
    """None = go ahead, otherwise a Limited describing the block."""
    try:
        uid = int(uid)
    except (TypeError, ValueError):
        return None
    _prune_hits()
    now = time.time()

    # One job per user, always: a second search fired while the first is still
    # downloading would queue a second account, a second download and a second
    # upload for the same person - exactly the pile-up this is meant to stop.
    prev = _inflight.get(uid)
    if prev is not None:
        if now - prev[1] < INFLIGHT_STALE:
            _strike(uid)
            return Limited(kind, "busy", 0.0)
        _inflight.pop(uid, None)  # the running job died; let the user back in

    if kind == "search":
        hits, limit, window, gap = _search_hits, SEARCH_LIMIT, SEARCH_WINDOW, SEARCH_GAP
    else:
        hits, limit, window, gap = _tap_hits, TAP_LIMIT, TAP_WINDOW, TAP_GAP

    reason, wait = _peek(hits, uid, limit, window, gap)
    if reason is None and kind == "search":
        # Only searches eat into the shared source-bot quota; taps are already
        # serialised per account by the pool.
        reason, wait = _peek_global()
    if reason is not None:
        _strike(uid)
        return Limited(kind, reason, wait)

    hits.setdefault(uid, []).append(now)
    if kind == "search" and GLOBAL_LIMIT > 0:
        _global_hits.append(now)
    _inflight[uid] = (kind, now)
    _strikes.pop(uid, None)
    return None


def end_job(uid) -> None:
    """Free the slot this request took.

    Only the handler that got through `allow` calls this (in a finally), and a
    refused request returns before it ever reaches that point - so one user's
    rejected request can never free the slot of the job that rejected it.
    """
    try:
        _inflight.pop(int(uid), None)
    except (TypeError, ValueError):
        pass


def inflight_of(uid) -> float:
    """Seconds the user's running job has been going, or 0 if idle."""
    try:
        prev = _inflight.get(int(uid))
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if not prev else max(0.0, time.time() - prev[1])


def window_used(kind: str, uid) -> int:
    """How much of the user's current window is spent (for /status)."""
    try:
        uid = int(uid)
    except (TypeError, ValueError):
        return 0
    hits, window = (
        (_search_hits, SEARCH_WINDOW) if kind == "search" else (_tap_hits, TAP_WINDOW)
    )
    now = time.time()
    return sum(1 for t in hits.get(uid, []) if t > now - window)


def wait_text(seconds: float) -> str:
    s = int(round(max(1.0, float(seconds))))
    return f"{s}s" if s < 60 else f"{s // 60}m{s % 60:02d}s"


def limit_text(lim: "Limited") -> str:
    w = wait_text(lim.wait)
    if lim.kind == "search":
        if lim.reason == "busy":
            return (
                "⏳ Your last search is still running.\n"
                "One at a time — I'll send that one, then you can search again."
            )
        if lim.reason == "global":
            return (
                "⏳ The bot is handling a lot of searches right now.\n"
                f"Yours was not counted — try again in {w}."
            )
        if lim.reason == "gap":
            return (
                "🐢 One search at a time — your last one went through a moment ago.\n"
                f"Next search in {w}.\n"
                f"Limit: {SEARCH_LIMIT} per {int(SEARCH_WINDOW)}s."
            )
        return (
            f"🐢 Search limit reached: {SEARCH_LIMIT} searches per {int(SEARCH_WINDOW)}s.\n"
            f"Next one unlocks in {w}.\n"
            "Tip: tap a numbered button to pick a version instead of searching again."
        )
    if lim.reason == "busy":
        return "⏳ Still fetching your last tap — wait for it to land."
    if lim.reason == "gap":
        return "🐢 Too fast — one tap at a time."
    return (
        f"🐢 Tap limit reached: {TAP_LIMIT} taps per {int(TAP_WINDOW)}s.\n"
        f"You can tap again in {w}."
    )


def spam_text(lim: "Limited") -> str:
    """Blunt warning once someone keeps hammering after being told."""
    if lim.reason == "busy":
        return (
            "🚦 Your request is still running, so the new ones are being dropped "
            "without a reply.\nWait for the current song, then continue."
        )
    w = wait_text(lim.wait)
    if lim.kind == "search":
        return (
            "🚦 You keep hitting the limit, so requests are being dropped "
            f"without a reply.\nWait {w}, then send one search."
        )
    return (
        "🚦 Your taps are being dropped now.\n"
        f"Wait {w} and tap once — the list is still there."
    )


def quiet(uid) -> bool:
    """True only when it is fair to send a notice; keeps refusals from spamming."""
    try:
        uid = int(uid)
    except (TypeError, ValueError):
        return True
    now = time.time()
    if now - _noticed_at.get(uid, 0.0) < NOTICE_EVERY:
        return False
    _noticed_at[uid] = now
    if len(_noticed_at) > 5000:
        for u in [u for u, ts in _noticed_at.items() if ts < now - 3600]:
            _noticed_at.pop(u, None)
    return True


def notice_for(uid, lim) -> str:
    """Warning text to send, or "" when this user is too noisy to answer."""
    if strikes(uid) >= SPAM_STRIKES:
        return spam_text(lim) if quiet(uid) else ""
    return limit_text(lim) if quiet(uid) else ""


# ================= HELPERS =================
def load_json(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def may_use(uid) -> bool:
    """Access check only - which account is used is decided by the pool."""
    try:
        uid = int(uid)
    except (TypeError, ValueError):
        return False
    return not ALLOWED_IDS or uid in ALLOWED_IDS


def get_session(uid):
    """Kept for compatibility: an allowed user gets a session back, else None."""
    if not may_use(uid):
        return None
    return OWNER_SESSION


def normalize_query(q: str) -> str:
    return re.sub(r"\s+", " ", (q or "").strip().lower())


def answers_query(text: str, query: str) -> bool:
    """Does this result list plausibly belong to *our* query?

    The bridge account can be shared with other programs, so a list that shows
    up right after our command may be the reply to somebody else's search.
    Compare on the meaningful words only, and stay forgiving: one hit is enough.
    """
    if not query:
        return True
    body = (text or "").lower()
    words = [w for w in re.split(r"[^0-9a-z\u0900-\u097F]+", query.lower()) if len(w) >= 3]
    if not words:
        return True
    return any(w in body for w in words)


def sanitize_filename(name: str) -> str:
    name = re.sub(r'[\\/*?:"<>|]', "", name or "").strip()
    return name[:80] or "audio"


def strip_md(s: str) -> str:
    """Turn source markdown into clean readable text (no stray * or _)."""
    s = s or ""
    s = BRAND_RE.sub("", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = s.replace("**", "").replace("__", "")
    s = re.sub(r"[`*]", "", s)
    s = s.replace("_", " ")
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


STAT_RE = re.compile(
    r"\s+(\d{1,2}:\d{2})\s+([\d.,]+\s?[KMB]?)\s*([\d.,]+\s?[KMB]?)?\s*$",
    re.I,
)
LINE_RE = re.compile(r"^(\d{1,2})[\.\)]\s*(.+)$")


def format_results(text: str) -> str:
    """Render the track list as clean numbered lines: 1. Title · 4:27 · 4.2M"""
    out = []
    for raw in (text or "").splitlines():
        s = strip_md(raw)
        m = LINE_RE.match(s)
        if not m:
            continue
        num, rest = m.group(1), m.group(2).strip()
        st = STAT_RE.search(rest)
        if st:
            bits = [rest[: st.start()].strip(), st.group(1)]
            for g in (st.group(2), st.group(3)):
                if g:
                    bits.append(g.replace(" ", ""))
            rest = " · ".join(b for b in bits if b)
        out.append(f"{num}. {rest}")

    if not out:
        return strip_md(text)
    return "\n".join(out)


def parse_tracks(text: str) -> dict:
    """{'1': 'title|4:27', ...} - identity of each numbered track on the CURRENT page.

    Used as the cache key. Keying the cache by button number alone made page 2's
    button "1" return page 1's track 1 (the "same audio on different buttons" bug).
    """
    tracks = {}
    for raw in (text or "").splitlines():
        s = strip_md(raw)
        m = LINE_RE.match(s)
        if not m:
            continue
        rest = m.group(2).strip()
        dur = ""
        st = STAT_RE.search(rest)
        if st:
            dur = st.group(1)
            rest = rest[: st.start()]
        key = normalize_query(rest)
        if key:
            tracks[m.group(1)] = f"t|{key}|{dur}"
    return tracks


def prune_dict(d, limit=5000):
    while len(d) > limit:
        d.pop(next(iter(d)), None)


def get_lock(session_string: str) -> asyncio.Lock:
    key = hashlib.sha256(session_string.encode()).hexdigest()
    if key not in session_locks:
        session_locks[key] = asyncio.Lock()
        if len(session_locks) > 500:
            for k in list(session_locks)[:100]:
                if not session_locks[k].locked():
                    session_locks.pop(k, None)
    return session_locks[key]


# ================= BUTTONS =================
NAV_OK = {"⬅", "➡", "◀", "▶", "«", "»", "←", "→", "⏪", "⏩", "🔙", "🔜", "↩", "↪"}


def is_blocked_button(text: str) -> bool:
    t = (text or "").lower().strip()
    if t in {"br", "br:*", "br: *", "title"}:
        return True
    return any(k in t for k in BLOCKED_BUTTON_KEYWORDS)


def is_bad_button(text: str) -> bool:
    """Block junk buttons (delete/close + decorative emoji-only ones)."""
    t = (text or "").strip()
    if not t:
        return True
    if t in {"❌", "✖️", "✖", "❎", "×", "🗑", "🚫"}:
        return True
    if is_blocked_button(t):
        return True
    t_nov = t.replace("\ufe0f", "")
    if t in NAV_OK or t_nov in NAV_OK:
        return False
    core = re.sub(r"[\W_]+", "", t, flags=re.UNICODE)
    return not core


def register_button(vk_msg_id, text, query_key, pos, track_key, session=None):
    token = uuid.uuid4().hex[:12]
    button_registry[token] = {
        "vk_msg_id": vk_msg_id,
        "text": text,
        "query_key": query_key,
        "pos": pos,              # (row, col) in the ORIGINAL source keyboard
        "track_key": track_key,  # identity of the track this number points to
        "session": session,      # the account that owns this list (tap must reuse it)
    }
    prune_dict(button_registry)
    return token


def filter_keyboard(tl_msg, vk_msg_id: int, query_key: str, tracks: dict, session=None):
    reply_markup = getattr(tl_msg, "reply_markup", None)
    if not reply_markup:
        return None

    kb_rows = []
    for i, row in enumerate(getattr(reply_markup, "rows", None) or []):
        new_row = []
        for j, btn in enumerate(getattr(row, "buttons", None) or []):
            txt = btn.text or ""
            if is_bad_button(txt):
                continue

            url = getattr(btn, "url", None)
            if url:
                new_row.append(InlineKeyboardButton(text=txt, url=url))
                continue

            track_key = tracks.get(txt.strip()) if txt.strip() in DIGITS else None
            token = register_button(vk_msg_id, txt, query_key, (i, j), track_key, session)
            new_row.append(
                InlineKeyboardButton(text=txt, callback_data=f"vb|{token}")
            )
        if new_row:
            kb_rows.append(new_row)

    if not kb_rows:
        return None
    return InlineKeyboardMarkup(inline_keyboard=kb_rows)


# ================= ACCOUNT POOL =================
ACCOUNT_COOLDOWN_PAD = 5.0


class SourceBusy(RuntimeError):
    """Every music account is cooling down after a Telegram rate limit."""

    def __init__(self, wait: float):
        self.wait = max(1.0, float(wait))
        super().__init__(f"all accounts cooling for {int(self.wait)}s")


def _acc_key(session_string: str) -> str:
    return hashlib.sha256(session_string.encode()).hexdigest()[:16]


ACCOUNTS = [
    {
        "session": s,
        "key": _acc_key(s),
        "label": f"acc{i + 1}",
        "cooldown_until": 0.0,
        "busy": 0,
        "last_used": 0.0,
        "jobs": 0,
        "floods": 0,
        "tokens": 0.0,
        "refill_ts": 0.0,
    }
    for i, s in enumerate(SESSION_LIST)
]
_BY_SESSION = {a["session"]: a for a in ACCOUNTS}


def account_of(session_string: str):
    return _BY_SESSION.get(session_string)


_job_sem = None


def job_sem():
    """One queue for all source-bot traffic (lazily built: a Semaphore must not
    be bound to a loop that is not running yet)."""
    global _job_sem
    if _job_sem is None:
        _job_sem = asyncio.Semaphore(MAX_PARALLEL)
    return _job_sem


async def wait_turn(acc) -> None:
    """Per-account token bucket: ACC_BURST taps back to back, then one every
    ACC_MIN_INTERVAL seconds. Keeps a single account under Telegram's radar."""
    while True:
        now = time.time()
        if not acc["refill_ts"]:
            acc["refill_ts"] = now
            acc["tokens"] = ACC_BURST
        if ACC_MIN_INTERVAL <= 0:
            acc["tokens"] = ACC_BURST
        else:
            acc["tokens"] = min(
                ACC_BURST, acc["tokens"] + (now - acc["refill_ts"]) / ACC_MIN_INTERVAL
            )
        acc["refill_ts"] = now
        if acc["tokens"] >= 1.0:
            acc["tokens"] -= 1.0
            return
        await asyncio.sleep(
            min(2.0, max(0.05, (1.0 - acc["tokens"]) * ACC_MIN_INTERVAL))
        )


def pick_account(prefer: str = None):
    """Least-busy account that is not rate-limited; sticky when *prefer* is set.

    Sticky matters: a button can only be tapped by the account that received the
    list, so a tap re-uses its own account even if that account is cooling.
    """
    now = time.time()
    if prefer and prefer in _BY_SESSION:
        acc = _BY_SESSION[prefer]
        acc["busy"] += 1
        acc["last_used"] = now
        acc["jobs"] += 1
        return acc

    alive = [a for a in ACCOUNTS if not a.get("dead")]
    ready = [a for a in alive if a["cooldown_until"] <= now]
    if not ready:
        wait = min((a["cooldown_until"] for a in alive), default=now + 3600) - now
        raise SourceBusy(wait)

    ready.sort(key=lambda a: (a["busy"], a["last_used"]))
    acc = ready[0]
    acc["busy"] += 1
    acc["last_used"] = now
    acc["jobs"] += 1
    return acc


def release_account(acc) -> None:
    if acc:
        acc["busy"] = max(0, acc["busy"] - 1)


def cool_down(acc, seconds: float, why: str = "") -> None:
    if not acc:
        return
    seconds = max(1.0, float(seconds or 60))
    acc["cooldown_until"] = max(
        acc["cooldown_until"], time.time() + seconds + ACCOUNT_COOLDOWN_PAD
    )
    acc["floods"] += 1
    log.warning(
        "account %s rate-limited for %ss (%s)", acc["label"], int(seconds), why or "flood"
    )


def note_flood(session_string: str, exc) -> None:
    cool_down(account_of(session_string), getattr(exc, "seconds", 60), "telegram flood wait")


# ---- media-DC authorisations, kept on disk ----
# ExportAuthorizationRequest is what Telegram throttles (the "wait of 1071
# seconds" the user saw). Telethon keeps the exported authorisation in memory
# only and throws it away on every reconnect, so a flaky link meant export ->
# flood wait -> export -> flood wait, forever. The id/bytes stay valid for about
# a day, so we keep them on disk and import them instead of asking again.
EXPORT_TTL = 20 * 3600
_export_state = {}


def _export_cache():
    global _export_state
    if not _export_state:
        _export_state = load_json(EXPORT_FILE) or {}
    return _export_state


def cached_export(account_key: str, dc_id: int):
    """(auth_id, raw_bytes) that is still worth importing, or None."""
    entry = (_export_cache().get(account_key) or {}).get(str(int(dc_id)))
    if not isinstance(entry, dict):
        return None
    try:
        if time.time() - float(entry.get("ts") or 0) > EXPORT_TTL:
            return None
        return int(entry["id"]), bytes.fromhex(entry["bytes"])
    except Exception:
        return None


def store_export(account_key: str, dc_id: int, auth_id: int, raw: bytes) -> None:
    state = _export_cache()
    bucket = state.setdefault(account_key, {})
    bucket[str(int(dc_id))] = {
        "id": int(auth_id),
        "bytes": bytes(raw).hex(),
        "ts": time.time(),
    }
    try:
        save_json(EXPORT_FILE, state)
    except Exception:
        log.warning("could not persist media-DC authorisation", exc_info=True)


def forget_export(account_key: str, dc_id: int = None) -> None:
    """Drop a stored authorisation Telegram no longer accepts."""
    state = _export_cache()
    bucket = state.get(account_key) or {}
    if dc_id is None:
        bucket.clear()
    else:
        bucket.pop(str(int(dc_id)), None)
    state[account_key] = bucket
    try:
        save_json(EXPORT_FILE, state)
    except Exception:
        pass


class CachedAuthClient(TelegramClient):
    """TelegramClient that imports a stored media-DC authorisation instead of
    asking Telegram for a fresh one on every reconnect.

    Telethon caches these per client instance and clears them on disconnect, so
    the only way to survive a dropped connection is to own the exchange.
    """

    def __init__(self, *args, account_key: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self._account_key = account_key

    async def _fresh_sender(self, dc):
        sender = MTProtoSender(None, loggers=self._log)
        await sender.connect(
            self._connection(
                dc.ip_address,
                dc.port,
                dc.id,
                loggers=self._log,
                proxy=self._proxy,
                local_addr=self._local_addr,
            )
        )
        return sender

    async def _import_authorisation(self, sender, dc_id) -> bool:
        stored = cached_export(self._account_key, dc_id)
        if not stored:
            return False
        auth_id, raw = stored
        try:
            self._init_request.query = functions.auth.ImportAuthorizationRequest(
                id=auth_id, bytes=raw
            )
            await sender.send(
                functions.InvokeWithLayerRequest(LAYER, self._init_request)
            )
            return True
        except Exception:
            log.warning(
                "media DC %s: stored authorisation rejected, exporting fresh", dc_id
            )
            return False

    async def _create_exported_sender(self, dc_id):
        dc = await self._get_dc(dc_id)
        sender = await self._fresh_sender(dc)

        if await self._import_authorisation(sender, dc_id):
            log.info("media DC %s: reused stored authorisation", dc_id)
            return sender

        try:
            auth = await self(functions.auth.ExportAuthorizationRequest(dc_id))
        except Exception:
            try:
                await sender.disconnect()
            except Exception:
                pass
            raise

        store_export(self._account_key, dc_id, auth.id, auth.bytes)
        self._init_request.query = functions.auth.ImportAuthorizationRequest(
            id=auth.id, bytes=auth.bytes
        )
        await sender.send(
            functions.InvokeWithLayerRequest(LAYER, self._init_request)
        )
        log.info("media DC %s: exported fresh authorisation (stored for reuse)", dc_id)
        return sender


# ================= TELETHON BRIDGE =================
def get_client(session_string: str):
    return CachedAuthClient(
        StringSession(session_string),
        API_ID,
        API_HASH,
        flood_sleep_threshold=10,
        account_key=_acc_key(session_string),
    )


_client_pool = {}
POOL_IDLE_PING = 90.0


async def get_pooled_client(session_string: str):
    """Keep one live client per account: no handshake on every tap = fast."""
    key = hashlib.sha256(session_string.encode()).hexdigest()
    slot = _client_pool.get(key)

    if slot:
        client = slot["client"]
        fresh = False
        try:
            fresh = client.is_connected()
            if fresh and time.time() - slot["ts"] > POOL_IDLE_PING:
                await asyncio.wait_for(client.get_me(), timeout=8)
        except Exception:
            fresh = False

        if fresh:
            slot["ts"] = time.time()
            return client

        _client_pool.pop(key, None)
        try:
            await client.disconnect()
        except Exception:
            pass

    client = get_client(session_string)
    await client.connect()
    if not await client.is_user_authorized():
        await client.disconnect()
        raise RuntimeError("account session is not authorised")

    _client_pool[key] = {"client": client, "ts": time.time()}
    return client


async def drop_pooled_client(session_string: str):
    key = hashlib.sha256(session_string.encode()).hexdigest()
    slot = _client_pool.pop(key, None)
    if slot:
        try:
            await slot["client"].disconnect()
        except Exception:
            pass


def is_audio_msg(m) -> bool:
    if getattr(m, "audio", None):
        return True
    doc = getattr(m, "document", None)
    return bool(doc and (getattr(doc, "mime_type", "") or "").startswith("audio"))


def extract_audio_meta(audio_msg):
    """Read title/performer/duration from the document attributes.

    Telethon's message.audio is a Document, which has no .title/.performer itself -
    those live in its DocumentAttributeAudio. Reading them off the document gave
    "Unknown Title / 0:00" on every file.
    """
    title = None
    performer = None
    duration = 0
    fname = None

    doc = getattr(audio_msg, "document", None) or getattr(audio_msg, "audio", None)
    for attr in getattr(doc, "attributes", None) or []:
        if getattr(attr, "title", None):
            title = attr.title
        if getattr(attr, "performer", None):
            performer = attr.performer
        if getattr(attr, "duration", None):
            duration = int(attr.duration)
        if getattr(attr, "file_name", None):
            fname = attr.file_name

    if not title and fname:
        title = os.path.splitext(fname)[0]

    return title or "Unknown Title", performer or "Unknown Artist", duration


async def download_cover(client, audio_msg):
    """Download the artwork Telegram attached to the audio document, if any."""
    doc = getattr(audio_msg, "document", None) or getattr(audio_msg, "audio", None)
    if doc is None or not getattr(doc, "thumbs", None):
        return None
    try:
        return await client.download_media(
            doc,
            file=os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex + ".cover"),
            thumb=-1,
        )
    except Exception:
        log.warning("cover download failed", exc_info=True)
        return None


async def _pull_via_media_dc(client, audio_msg, session_string: str):
    """Download through the account, healing a stale media-DC authorisation.

    Only files past the Bot API ceiling come here. A stored authorisation can be
    revoked; when that happens we forget it and let Telethon export a new one
    instead of failing the tap forever.
    """

    async def _once(cl):
        path = await cl.download_media(
            audio_msg,
            file=os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex + ".mp3"),
        )
        if not path:
            raise RuntimeError("Failed to download audio")
        return path, await download_cover(cl, audio_msg)

    try:
        return await _once(client)
    except Exception:
        log.warning(
            "media-DC lane failed, clearing the stored authorisation", exc_info=True
        )
        forget_export(_acc_key(session_string))
        await drop_pooled_client(session_string)
        return await _once(await get_pooled_client(session_string))


# ---- Bot API lane: under 20 MB we never touch the media DC ----
# Downloading through the account needs an ExportAuthorizationRequest, and that
# is exactly what Telegram floods. The Bot API can fetch any document up to
# 20 MB with no export at all, so the bridge account forwards the track to us
# and the bot pulls it down itself.
_pending_pulls = {}
_bot_username = None
_account_ids = {}


async def _bot_username_cached():
    global _bot_username
    if not _bot_username:
        me = await bot.get_me()
        _bot_username = me.username
    return _bot_username


def _is_relay(message: Message) -> bool:
    u = message.from_user
    if not u or message.chat.type != "private" or not (message.document or message.audio):
        return False
    fut = _pending_pulls.get(u.id)
    return fut is not None and not fut.done()


@relay_router.message(_is_relay)
async def on_relay(message: Message):
    """Resolve the awaitable of whichever account just forwarded a track."""
    if not message.from_user:
        return
    fut = _pending_pulls.get(message.from_user.id)
    if fut is None or fut.done():
        return
    fut.set_result(message)


async def _account_user_id(client, session_string: str) -> int:
    key = _acc_key(session_string)
    if key not in _account_ids:
        me = await client.get_me()
        _account_ids[key] = int(me.id)
    return _account_ids[key]


async def relay_via_bot_api(client, audio_msg, session_string: str):
    """Hand the track to the bot as a file_id, moving not a single byte.

    A forward is only transport: the bot gets its own valid file_id for the
    document, so the actual delivery is Telegram's own server-side copy. No
    download, no ffmpeg, no upload - which is both instantaneous and exactly
    the source bytes, so the audio quality cannot drift.
    """
    user_id = await _account_user_id(client, session_string)
    loop = asyncio.get_running_loop()
    fut = loop.create_future()
    _pending_pulls[user_id] = fut
    try:
        username = await _bot_username_cached()
        await client.forward_messages(username, audio_msg, silent=True)
        relayed = await asyncio.wait_for(fut, timeout=25)
    except Exception:
        log.warning("relay failed, falling back to a byte download", exc_info=True)
        return None
    finally:
        _pending_pulls.pop(user_id, None)

    payload = getattr(relayed, "audio", None) or getattr(relayed, "document", None)
    if payload is None:
        return None
    return {
        "file_id": payload.file_id,
        "relay": {"chat_id": relayed.chat.id, "message_id": relayed.message_id},
    }


async def _download_by_file_id(file_id: str) -> str:
    """Last-resort bytes fetch, only if re-sending the file_id is refused."""
    dest = os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex + ".mp3")
    await asyncio.wait_for(bot.download(file_id, destination=dest), timeout=180)
    if not os.path.exists(dest) or os.path.getsize(dest) == 0:
        raise RuntimeError("could not fetch the track")
    return dest


async def vk_exchange(session_string, trigger, *, expect, query_key, edit_id=None, timeout=30):
    """Put the job through the global queue and its account's token bucket first.

    Everything that talks to the source bot funnels through here, so parallel
    taps become a fair rotation instead of a pile-up.
    """
    async with job_sem():
        acc = account_of(session_string)
        if acc is not None:
            await wait_turn(acc)
        return await _vk_exchange(
            session_string,
            trigger,
            expect=expect,
            query_key=query_key,
            edit_id=edit_id,
            timeout=timeout,
        )


async def _vk_exchange(session_string, trigger, *, expect, query_key, edit_id=None, timeout=30):
    """Do one action on the source bot (send text / click) and wait for ITS reply.

    Two fixes live here:
      * the event handler is registered BEFORE the action. Previously the click
        happened first, so a fast reply (page edit, instant audio) was lost and the
        tap "did nothing" until it timed out.
      * only messages newer than the last message seen BEFORE the action are
        accepted as audio. Previously a late audio from an earlier tap could be
        picked up by the next tap, so different buttons returned the same file.

    expect: "list"   -> wait for a track list (new search)
            "audio"  -> wait for an mp3 (number button)
            "edited" -> wait for the list to change (arrows)
            "any"    -> short wait, reply is optional
    """
    async with get_lock(session_string):
        client = await get_pooled_client(session_string)
        handler = None

        try:
            vk_id = (await client.get_entity(VK_BOT)).id
            last = await client.get_messages(VK_BOT, limit=1)
            baseline = last[0].id if last else 0

            queue = asyncio.Queue()

            async def handler(event):
                m = event.message
                if getattr(m, "out", False):
                    return
                if getattr(m, "chat_id", None) != vk_id:
                    return
                if m.id > baseline or (edit_id and m.id == edit_id):
                    await queue.put(m)

            client.add_event_handler(handler, events.NewMessage())
            client.add_event_handler(handler, events.MessageEdited())

            pre = await trigger(client)
            if pre == "deleted":
                return {"kind": "deleted"}

            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout

            while True:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    if expect == "any":
                        return {"kind": "none"}
                    raise TimeoutError("Timed out waiting for the music source")

                try:
                    m = await asyncio.wait_for(queue.get(), timeout=remaining)
                except asyncio.TimeoutError:
                    continue

                is_new = m.id > baseline

                # ---- audio file ----
                if is_new and is_audio_msg(m):
                    if expect not in ("audio", "list"):
                        continue
                    title, performer, duration = extract_audio_meta(m)
                    meta = {
                        "kind": "audio",
                        "title": title,
                        "performer": performer,
                        "duration": duration,
                    }

                    # Fast lane: the bot re-sends Telegram's own copy of the
                    # file. Nothing is transferred, so this is instant and the
                    # audio is bit-for-bit the source.
                    relay = await relay_via_bot_api(client, m, session_string)
                    if relay:
                        meta["file_id"] = relay["file_id"]
                        meta["relay"] = relay["relay"]
                        return meta

                    # Slow lane (relay refused): pull the bytes ourselves.
                    meta["file_path"], meta["cover_path"] = await _pull_via_media_dc(
                        client, m, session_string
                    )
                    return meta

                txt = m.text or ""
                markup_rows = getattr(getattr(m, "reply_markup", None), "rows", None) or []

                # ---- quality picker (audio mode): choose a quality button ----
                if expect == "audio" and markup_rows and m.id != edit_id:
                    btn_texts = [
                        b.text for row in markup_rows
                        for b in getattr(row, "buttons", [])
                        if getattr(b, "text", None)
                    ]
                    quality = [
                        t for t in btn_texts
                        if any(q in t.lower() for q in ["128", "192", "320", "kbps", "mp3", "original"])
                    ]
                    if quality:
                        pick = best_quality_button(quality) or quality[0]
                        await m.click(text=pick)
                        continue

                # ---- track list (new search, or arrows) ----
                if expect in ("list", "edited", "any"):
                    has_numbered = bool(NUMBERED_LIST_RE.search(txt))
                    has_num_buttons = any(
                        (getattr(b, "text", "") or "").strip() in DIGITS
                        for row in markup_rows
                        for b in getattr(row, "buttons", [])
                    )
                    is_target = (
                        (has_numbered or has_num_buttons)
                        if expect == "list"
                        else ((m.id == edit_id and (markup_rows or has_numbered)) or (is_new and has_numbered))
                    )
                    if is_target:
                        # If the bridge account is shared with another program,
                        # another search's list can land here. Skip it and keep
                        # waiting, but never refuse a real answer at the end.
                        if expect == "list" and not answers_query(txt, query_key):
                            if loop.time() < deadline - 12:
                                log.warning("ignoring a list that answers a different query")
                                continue
                        tracks = parse_tracks(txt)
                        return {
                            "kind": "list",
                            "msg_id": m.id,
                            "text": format_results(txt),
                            "keyboard": filter_keyboard(
                                m, m.id, query_key, tracks, session_string
                            ),
                        }

        except FloodWaitError as e:
            # Telegram throttled this account: take its lane out of the pool and
            # let the caller fall back to another one.
            note_flood(session_string, e)
            raise
        except (ConnectionError, OSError):
            await drop_pooled_client(session_string)
            raise
        finally:
            if handler is not None:
                try:
                    client.remove_event_handler(handler)
                except Exception:
                    pass


async def vk_search(session_string: str, query: str):
    async def trigger(client):
        await client.send_message(VK_BOT, query)

    return await vk_exchange(
        session_string, trigger, expect="list", query_key=query, timeout=30
    )


async def vk_search_any(query: str) -> dict:
    """Search on whichever account is free, and hop lanes on a rate limit."""
    last = None
    for _ in range(max(1, len(ACCOUNTS))):
        acc = pick_account()
        try:
            result = await vk_search(acc["session"], query)
            result["session"] = acc["session"]
            result["account"] = acc["label"]
            return result
        except FloodWaitError as e:
            last = e
            if acc["cooldown_until"] <= time.time():
                cool_down(acc, getattr(e, "seconds", 60), "search")
        except RuntimeError as e:
            if "not authorised" in str(e).lower():
                acc["dead"] = True
                log.error("account %s is not authorised - taken out of the pool", acc["label"])
                last = e
            else:
                raise
        finally:
            release_account(acc)

    alive = [a for a in ACCOUNTS if not a.get("dead")]
    ready = [a for a in alive if a["cooldown_until"] <= time.time()]
    if not ready:
        raise SourceBusy(min((a["cooldown_until"] for a in alive), default=time.time() + 3600) - time.time())
    raise last or RuntimeError("Search failed")


async def vk_click(session_string: str, entry: dict, expect: str):
    vk_msg_id = entry["vk_msg_id"]
    text = entry["text"]
    pos = entry.get("pos")

    async def trigger(client):
        msg = await client.get_messages(VK_BOT, ids=vk_msg_id)
        if isinstance(msg, list):
            msg = msg[0] if msg else None
        if not msg:
            return "deleted"

        # Click by position first (exact button), fall back to its text.
        try:
            i, j = pos
            btn = msg.reply_markup.rows[i].buttons[j]
            if (btn.text or "") == text:
                await msg.click(i, j)
                return None
        except Exception:
            pass
        await msg.click(text=text)
        return None

    timeout = {"audio": 45, "edited": 20, "any": 8}.get(expect, 20)
    return await vk_exchange(
        session_string,
        trigger,
        expect=expect,
        query_key=entry.get("query_key"),
        edit_id=vk_msg_id,
        timeout=timeout,
    )


# ================= SEND AUDIO + CACHE =================
# The cheapest call is the one you never make. A track delivered once is re-sent
# by file_id afterwards: Telegram copies it server-side, so a repeat costs zero
# downloads, zero uploads and a fraction of a second. That is what keeps a burst
# of the same popular song off the rate limit entirely.
CACHE_LIMIT = int(env_str("CACHE_LIMIT", "5000") or 5000)
CACHE_TTL = max(1.0, float(env_str("CACHE_TTL_DAYS", "14") or 14)) * 86400
_cache_state = {"data": None, "hits": 0, "misses": 0, "writes": 0, "task": None, "dirty": False}


def _cache():
    """The cache lives in RAM; the file is only a restart-safe copy."""
    if _cache_state["data"] is None:
        data = load_json(CACHE_FILE)
        data = data if isinstance(data, dict) else {}
        # Entries written by older builds carry no timestamp. They are still
        # valid file_ids, so stamp them instead of expiring the whole cache.
        now = time.time()
        for entry in data.values():
            if isinstance(entry, dict) and not entry.get("ts"):
                entry["ts"] = now
                _cache_state["dirty"] = True
        _cache_state["data"] = data
    return _cache_state["data"]


def audio_key(title, performer):
    """Identity of a song, independent of the search that found it."""
    t = normalize_query(title or "")
    if not t:
        return None
    return f"a|{t}|{normalize_query(performer or '')}"


def cache_get(key):
    if not key:
        return None
    entry = _cache().get(key)
    if not entry or not entry.get("file_id"):
        _cache_state["misses"] += 1
        return None
    if time.time() - float(entry.get("ts") or 0) > CACHE_TTL:
        # file_ids do expire; a stale one is worse than a fresh fetch.
        _cache_state["misses"] += 1
        return None
    _cache_state["hits"] += 1
    return entry


def _cache_persist():
    """Write behind: a delivery must never wait on the disk."""
    if _cache_state["task"] and not _cache_state["task"].done():
        return
    _cache_state["dirty"] = False
    snapshot = dict(_cache())
    try:
        _cache_state["task"] = asyncio.create_task(
            asyncio.to_thread(save_json, CACHE_FILE, snapshot)
        )
    except RuntimeError:
        save_json(CACHE_FILE, snapshot)


def cache_flush(force: bool = False):
    """Periodic housekeeping: drop expired file_ids, then write if anything moved."""
    data = _cache()
    cutoff = time.time() - CACHE_TTL
    for key in [k for k, v in data.items() if float((v or {}).get("ts") or 0) < cutoff]:
        data.pop(key, None)
    if force or _cache_state["dirty"]:
        _cache_persist()


def cache_put(key, file_id, thumb, title, performer, duration):
    if not key or not file_id:
        return
    data = _cache()
    data[key] = {
        "file_id": file_id,
        "thumb": thumb,
        "title": title,
        "performer": performer,
        "duration": duration,
        "ts": time.time(),
    }
    prune_dict(data, CACHE_LIMIT)
    _cache_state["writes"] += 1
    _cache_state["dirty"] = True
    _cache_persist()


def cache_stats() -> dict:
    hits, misses = _cache_state["hits"], _cache_state["misses"]
    total = hits + misses
    return {
        "entries": len(_cache()),
        "hits": hits,
        "misses": misses,
        "rate": (hits / total * 100) if total else 0.0,
    }


def remember_audio(cache_k, sent, title, performer, duration):
    audio = getattr(sent, "audio", None)
    if not audio:
        return
    file_id = audio.file_id
    thumb = _thumb_of(audio)
    # Two keys on purpose: the tap/query that produced it, and the song itself -
    # so the same track found through another search or another page still hits.
    for key in (cache_k, audio_key(title, performer)):
        cache_put(key, file_id, thumb, title, performer, duration)


def _fallback_cover(title: str, performer: str):
    """Draw a simple 320x320 cover so the track never shows an empty square."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return None
    W = H = 320
    img = Image.new("RGB", (W, H), (18, 20, 28))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / (H - 1)
        d.line(
            [(0, y), (W, y)],
            fill=(int(26 + 62 * t), int(22 + 34 * t), int(52 + 108 * t)),
        )
    # little music note
    d.ellipse([104, 118, 150, 164], fill=(240, 240, 250))
    d.rectangle([144, 58, 156, 144], fill=(240, 240, 250))
    d.polygon([(156, 58), (204, 42), (204, 66), (156, 82)], fill=(240, 240, 250))

    font = None
    for pth in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.exists(pth):
            try:
                font = ImageFont.truetype(pth, 22)
                break
            except Exception:
                font = None
    if font is None:
        try:
            font = ImageFont.load_default(22)
        except Exception:
            font = ImageFont.load_default()

    def fit(text, limit=22):
        text = (text or "").strip()
        return text if len(text) <= limit else text[: limit - 1] + "…"

    d.text((20, 232), fit(title or "Unknown Title"), font=font, fill=(255, 255, 255))
    d.text((20, 268), fit(performer or "", 26), font=font, fill=(200, 200, 215))
    return img


def prepare_cover(cover_path, title, performer):
    """Return a JPEG (<=320x320, <=200kB) cover path, or None."""
    try:
        from PIL import Image
    except Exception:
        return None
    try:
        if cover_path and os.path.exists(cover_path):
            img = Image.open(cover_path).convert("RGB")
        else:
            img = _fallback_cover(title, performer)
        if img is None:
            return None
        img.thumbnail((320, 320))
        out = os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex + ".jpg")
        for quality in (88, 80, 70, 60, 50):
            img.save(out, "JPEG", quality=quality, optimize=True)
            if os.path.getsize(out) <= 200 * 1024:
                break
        return out
    except Exception:
        log.warning("cover preparation failed", exc_info=True)
        return None


def embed_cover(mp3_path, cover_jpeg, title, performer):
    """Write the artwork + tags into the mp3 itself, so downloads show it too."""
    try:
        from mutagen.id3 import APIC, ID3, TIT2, TPE1, error as ID3Error
    except Exception:
        return
    try:
        try:
            tags = ID3(mp3_path)
        except ID3Error:
            tags = ID3()
        with open(cover_jpeg, "rb") as fh:
            data = fh.read()
        tags.delall("APIC")
        tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=data))
        if title:
            tags.add(TIT2(encoding=3, text=title))
        if performer:
            tags.add(TPE1(encoding=3, text=performer))
        tags.save(mp3_path)
    except Exception:
        log.warning("cover embed failed", exc_info=True)


def _thumb_of(audio):
    if not audio:
        return None
    thumb = getattr(audio, "thumbnail", None) or getattr(audio, "thumb", None)
    return getattr(thumb, "file_id", None)


async def send_cached_audio(chat_id: int, entry: dict):
    """Re-send a track we already uploaded: instant, no download."""
    kwargs = {}
    thumb_id = entry.get("thumb")
    if thumb_id:
        kwargs["thumbnail"] = thumb_id
    return await deliver(lambda: bot.send_audio(
        chat_id=chat_id,
        audio=entry["file_id"],
        title=(entry.get("title") or "")[:100] or None,
        performer=(entry.get("performer") or "")[:100] or None,
        duration=int(entry.get("duration") or 0),
        **kwargs, **_caption(),
    ))


def detect_audio_ext(path: str) -> str:
    """Extension of the REAL bytes, not the name we saved the file under.

    The music source does not always send an mp3 - m4a/aac and opus turn up too.
    Naming an m4a ".mp3" (or slapping an ID3 tag on it) is exactly what makes a
    download arrive but refuse to play, so everything downstream uses this sniff.
    """
    try:
        with open(path, "rb") as fh:
            head = fh.read(12)
    except OSError:
        return ".mp3"
    if head[:3] == b"ID3":
        return ".mp3"
    if len(head) >= 8 and head[4:8] == b"ftyp":
        return ".m4a"
    if head[:4] == b"OggS":
        return ".ogg"
    if head[:4] == b"fLaC":
        return ".flac"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return ".wav"
    if len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0:
        return ".mp3"
    return ".mp3"


def mp3_frames_ok(path: str) -> bool:
    """True only if a real MPEG frame follows the (optional) ID3 header."""
    try:
        if os.path.getsize(path) < 2048:
            return False
        with open(path, "rb") as fh:
            head = fh.read(10)
            start = 0
            if head[:3] == b"ID3" and len(head) == 10:
                size = (
                    ((head[6] & 0x7F) << 21)
                    | ((head[7] & 0x7F) << 14)
                    | ((head[8] & 0x7F) << 7)
                    | (head[9] & 0x7F)
                )
                start = 10 + size + (10 if head[5] & 0x10 else 0)
            fh.seek(start)
            data = fh.read(131072)
    except OSError:
        return False
    for i in range(len(data) - 1):
        if data[i] == 0xFF and (data[i + 1] & 0xE0) == 0xE0:
            return True
    return False


# ================= AUDIO NORMALISATION =================
# Anything that arrives from the source is decoded once and, unless it is a
# genuinely playable mp3, re-encoded into a clean 192k MP3. Fragmented-mp4 /
# odd containers are the classic "file lands but never plays" case.
def ffmpeg_bin():
    p = shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def audio_duration(path: str) -> float:
    try:
        from mutagen import File as MutagenFile

        f = MutagenFile(path)
        info = getattr(f, "info", None)
        if info is not None:
            return float(getattr(info, "length", 0) or 0)
    except Exception:
        pass
    return 0.0


def decodes_cleanly(ff: str, path: str) -> bool:
    """Decode the whole file to /dev/null: proves it is playable, not just sniffable."""
    if not ff:
        return False
    try:
        r = subprocess.run(
            [ff, "-v", "error", "-threads", "1", "-i", path, "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=240,
        )
        return r.returncode == 0 and not (r.stderr or "").strip()
    except Exception:
        return False


def _is_mp3_bytes(path: str) -> bool:
    try:
        with open(path, "rb") as fh:
            head = fh.read(3)
    except OSError:
        return False
    return head == b"ID3" or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)


MP3_STEPS = (128, 160, 192, 224, 256, 320)


def source_bitrate(ff: str, path: str) -> int:
    """Source bitrate in kbps, or 0 when it cannot be determined."""
    try:
        from mutagen import File as MutagenFile

        info = getattr(MutagenFile(path), "info", None)
        v = getattr(info, "bitrate", None)
        if v:
            return int(round(float(v) / 1000.0))
    except Exception:
        pass
    if not ff:
        return 0
    try:
        r = subprocess.run(
            [ff, "-hide_banner", "-i", path],
            capture_output=True, text=True, timeout=60,
        )
        best = 0
        for line in (r.stderr or "").splitlines():
            if "Audio:" in line:
                for m in re.finditer(r"(\d+)\s*kb/s", line):
                    best = max(best, int(m.group(1)))
        if best:
            return best
        m = re.search(r"bitrate:\s*(\d+)\s*kb/s", r.stderr or "")
        if m:
            return int(m.group(1))
    except Exception:
        pass
    return 0


def source_shape(ff: str, path: str):
    """(sample_rate, channels) of the source, so we never resample it downwards.

    Forcing 44.1 kHz on a 48 kHz source throws away real samples; keeping the
    source rate is strictly better and every player handles 48k fine.
    """
    rate, ch = 0, 0
    try:
        from mutagen import File as MutagenFile

        info = getattr(MutagenFile(path), "info", None)
        rate = int(getattr(info, "sample_rate", 0) or 0)
        ch = int(getattr(info, "channels", 0) or 0)
    except Exception:
        pass
    if (not rate or not ch) and ff:
        try:
            r = subprocess.run([ff, "-hide_banner", "-i", path],
                               capture_output=True, text=True, timeout=60)
            m = re.search(r"(\d{4,6})\s*Hz", r.stderr or "")
            if m and not rate:
                rate = int(m.group(1))
            if not ch:
                if "mono" in (r.stderr or ""):
                    ch = 1
                elif "stereo" in (r.stderr or ""):
                    ch = 2
        except Exception:
            pass
    if rate <= 0 or rate > 48000:
        rate = 44100 if rate <= 0 else 48000
    if ch not in (1, 2):
        ch = 2
    return rate, ch


def target_bitrate(kbps: int) -> int:
    """Never encode below the source. 320k stays 320k (no quality ceiling)."""
    if kbps <= 0:
        return 320
    for step in MP3_STEPS:
        if step >= kbps:
            return step
    return 320


def head_decodes(ff: str, path: str, seconds: int = 20) -> bool:
    """Decode only the first N seconds: cheap, still catches garbage bytes."""
    if not ff:
        return True
    try:
        r = subprocess.run(
            [ff, "-v", "error", "-threads", "1", "-t", str(seconds),
             "-i", path, "-f", "null", "-"],
            capture_output=True, text=True, timeout=90,
        )
        return r.returncode == 0 and not (r.stderr or "").strip()
    except Exception:
        return False


def quick_mp3_ok(path: str, ff: str = None):
    """(duration, True) only when the file is already a clean playable mp3.

    Re-encoding a file that is already a valid mp3 costs seconds of CPU on the
    bot container and gains nothing but waiting. Everything suspicious (wrong
    container, truncated bytes, undecodable head) still goes down the full
    pipeline - this only skips work that is provably unnecessary.
    """
    if detect_audio_ext(path) != ".mp3":
        return 0.0, False
    try:
        size = os.path.getsize(path)
    except OSError:
        return 0.0, False
    if size < 16 * 1024 or not mp3_frames_ok(path):
        return 0.0, False
    try:
        from mutagen import File as MutagenFile

        info = getattr(MutagenFile(path), "info", None)
        if info is None:
            return 0.0, False
        length = float(getattr(info, "length", 0) or 0)
        brate = float(getattr(info, "bitrate", 0) or 0)
    except Exception:
        return 0.0, False
    if length <= 1 or brate <= 0:
        return 0.0, False
    # size has to match bitrate x duration, else the file is truncated - a
    # half-transferred mp3 still carries valid headers, which is exactly the
    # "lands but never plays" case worth re-encoding.
    expected = brate * length / 8.0
    if expected > 0 and not (0.55 <= size / expected <= 1.7):
        return 0.0, False
    if not head_decodes(ff or ffmpeg_bin(), path):
        return 0.0, False
    return length, True


def normalize_audio(path: str):
    """Return (playable_path, duration, ext). Falls back to the original file."""
    dur = audio_duration(path)
    ff = ffmpeg_bin()
    started = time.time()

    # ---- fast path: it is already a good mp3, send it untouched ----
    fast_dur, is_clean = quick_mp3_ok(path, ff)
    if is_clean:
        log.info("fast path: clean mp3 already (%.1fs) - no re-encode, %.0f ms",
                 fast_dur, (time.time() - started) * 1000)
        return path, fast_dur, ".mp3"
    log.info("fast path not applicable -> full normalisation")

    # NOTE: every track is re-encoded on purpose. Even an mp3 can carry a broken
    # VBR header / odd frame chain that the source hands us, which shows up as
    # "the file arrives but nothing plays". The re-encode keeps the source's own
    # bitrate (up to 320k), so a 320k source stays 320k.

    if not ff:
        log.warning("no ffmpeg available, sending source file as-is")
        return path, dur, detect_audio_ext(path)

    def _give_up():
        # if the bytes are not audio at all (error page, truncated download),
        # do not hand the user a file that can never play
        if not decodes_cleanly(ff, path):
            raise RuntimeError("source audio could not be decoded")
        return path, dur, detect_audio_ext(path)

    src_kbps = source_bitrate(ff, path)
    br = target_bitrate(src_kbps)
    rate, ch = source_shape(ff, path)
    log.info("source %s kbps / %s Hz / %sch -> encoding %s kbps (no downscale)",
             src_kbps or "?", rate, ch, br)

    out = os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex + ".mp3")
    cmd = [
        ff, "-v", "error", "-y", "-threads", "1",
        "-i", path,
        "-vn", "-map_metadata", "-1",
        "-ac", str(ch), "-ar", str(rate),
        "-c:a", "libmp3lame", "-b:a", f"{br}k",
        "-f", "mp3", out,
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        ok = r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 8192
        if not ok:
            log.warning("re-encode failed rc=%s err=%s", r.returncode, (r.stderr or "")[:300])
            return _give_up()
        # Bot API caps audio uploads at 50 MB: drop to the highest bitrate that fits
        if os.path.getsize(out) > 45 * 1024 * 1024:
            total_dur = audio_duration(out) or dur
            fit = 128
            if total_dur > 0:
                fit = int((45 * 1024 * 1024 * 8) / total_dur / 1000) - 8
            fit = max(128, min(br, fit))
            small = os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex + ".mp3")
            r2 = subprocess.run(
                [ff, "-v", "error", "-y", "-threads", "1", "-i", path, "-vn",
                 "-map_metadata", "-1", "-ac", str(ch), "-ar", str(rate),
                 "-c:a", "libmp3lame", "-b:a", f"{fit}k", "-f", "mp3", small],
                capture_output=True, text=True, timeout=420,
            )
            if r2.returncode == 0 and os.path.exists(small) and 8192 < os.path.getsize(small) <= 45 * 1024 * 1024:
                try:
                    os.remove(out)
                except OSError:
                    pass
                out = small
                log.info("shrunk to fit upload limit (%d bytes)", os.path.getsize(out))

        new_dur = audio_duration(out)
        if new_dur <= 1 or not decodes_cleanly(ff, out):
            log.warning("re-encoded file failed verification")
            try:
                os.remove(out)
            except OSError:
                pass
            return _give_up()
        log.info("re-encoded to mp3 (%d bytes, %.1fs)", os.path.getsize(out), new_dur)
        return out, new_dur, ".mp3"
    except RuntimeError:
        raise
    except Exception:
        log.warning("re-encode crashed", exc_info=True)
        return _give_up()


async def send_audio_result(chat_id: int, result: dict, cache_k: str = None):
    relay = result.get("relay")
    try:
        # The same song, found through a different query, is already stored: no
        # download, no upload, no rate limit.
        if not result.get("file_id"):
            hit = cache_get(audio_key(result.get("title"), result.get("performer")))
            if hit:
                try:
                    sent = await send_cached_audio(chat_id, hit)
                    log.info("delivered from cache by track identity")
                    return sent
                except DeliveryBusy:
                    raise
                except Exception:
                    log.warning("identity cache send failed, fetching fresh")
        if result.get("file_id"):
            title = (result.get("title") or "Unknown Title")[:100]
            performer = (result.get("performer") or "Unknown Artist")[:100]
            duration = int(result.get("duration") or 0)
            try:
                await bot.send_chat_action(chat_id=chat_id, action="upload_voice")
            except Exception:
                pass
            t_fast = time.time()
            try:
                # Telegram copies the document server-side: no bytes travel from
                # us, so both the wait and the quality loss disappear.
                sent = await deliver(
                    lambda: bot.send_audio(chat_id=chat_id, audio=result["file_id"], **_caption())
                )
                log.info("delivered by file_id in %.0f ms (no transfer)",
                         (time.time() - t_fast) * 1000)
                if getattr(sent, "audio", None):
                    remember_audio(cache_k, sent, title, performer, duration)
                return sent
            except DeliveryBusy:
                # Throttled on every lane: uploading the bytes instead would be
                # slower AND hit the same limit. Let the caller tell the user.
                raise
            except Exception:
                log.warning(
                    "file_id delivery refused, fetching the bytes instead",
                    exc_info=True,
                )
                result = dict(result)
                result["file_path"] = await _download_by_file_id(result.pop("file_id"))
    finally:
        if relay:
            try:
                await bot.delete_message(relay["chat_id"], relay["message_id"])
            except Exception:
                pass

    file_path = result.get("file_path")
    if not file_path or not os.path.exists(file_path):
        raise RuntimeError("Audio file missing")
    title = (result.get("title") or "Unknown Title")[:100]
    performer = (result.get("performer") or "Unknown Artist")[:100]
    duration = int(result.get("duration") or 0)

    cover_path = result.get("cover_path")
    thumb_path = None
    backup_path = None
    extra = []

    try:
        # 1) check the bytes AND build the cover at the same time - they work on
        #    different files, so doing them one after the other was pure waiting
        t_prep = time.time()
        norm, cover = await asyncio.gather(
            asyncio.to_thread(normalize_audio, file_path),
            asyncio.to_thread(prepare_cover, cover_path, title, performer),
            return_exceptions=True,
        )
        if isinstance(norm, BaseException):
            raise norm if isinstance(norm, Exception) else RuntimeError(str(norm))
        playable, real_dur, ext = norm
        thumb_path = None if isinstance(cover, BaseException) else cover
        log.info("audio prepared in %.0f ms", (time.time() - t_prep) * 1000)
        if playable != file_path:
            extra.append(playable)
        if real_dur and real_dur > 1:
            duration = int(round(real_dur))

        # A cover tag is only safe on a genuine mp3, and only if it still decodes.
        if thumb_path and ext == ".mp3":
            try:
                backup_path = playable + ".raw"
                shutil.copyfile(playable, backup_path)
                embed_cover(playable, thumb_path, title, performer)
                if not mp3_frames_ok(playable) or os.path.getsize(playable) < 2048:
                    raise RuntimeError("tagging damaged the file")
                log.info("cover embedded (%d bytes)", os.path.getsize(playable))
            except Exception:
                log.warning("cover embed rolled back", exc_info=True)
                if backup_path and os.path.exists(backup_path):
                    shutil.copyfile(backup_path, playable)
                    os.remove(backup_path)
                    backup_path = None

        name = f"{sanitize_filename(title)}{ext}"
        # show "uploading…" in the chat so a slow upload never looks frozen
        try:
            await bot.send_chat_action(chat_id=chat_id, action="upload_voice")
        except Exception:
            pass
        t_up = time.time()
        try:
            sent = await deliver(
                lambda: bot.send_audio(
                    chat_id=chat_id,
                    audio=FSInputFile(playable, filename=name),
                    title=title,
                    performer=performer,
                    duration=duration,
                    thumbnail=FSInputFile(thumb_path) if thumb_path else None,
                    **_caption(),
                )
            )
        except DeliveryBusy:
            raise
        except Exception:
            log.warning("send_audio rejected %s, sending as file", ext, exc_info=True)
            sent = await deliver(
                lambda: bot.send_document(
                    chat_id=chat_id,
                    document=FSInputFile(playable, filename=name),
                    thumbnail=FSInputFile(thumb_path) if thumb_path else None,
                    **_caption(),
                )
            )
        log.info("uploaded in %.0f ms (%d bytes)", (time.time() - t_up) * 1000,
                 os.path.getsize(playable))

        if getattr(sent, "audio", None):
            remember_audio(cache_k, sent, title, performer, duration)
        return sent
    finally:
        for tmp in [file_path, cover_path, thumb_path, backup_path] + extra:
            if not tmp:
                continue
            try:
                os.remove(tmp)
            except OSError:
                pass


# ================= /start =================
# ================= /getsong (the only trigger) =================
@router.message(Command("getsong"))
async def cmd_search(message: Message, command: CommandObject):
    if not message.from_user:
        return

    # Front door: one user, one job, and no more than the window allows. This
    # runs before the cache, so even instant hits cannot be used to flood chat.
    lim = allow("search", message.from_user.id)
    if lim is not None:
        text = notice_for(message.from_user.id, lim)
        if text:
            await message.reply(text, parse_mode=None)
        return

    # The slot is ours from here. It is handed back whatever happens below, so
    # a crash mid-download cannot lock the user out of their own bot.
    try:
        await _search_job(message, command)
    finally:
        end_job(message.from_user.id)


async def _search_job(message: Message, command: CommandObject):
    query = (command.args or "").strip()
    if not query:
        await message.reply("Use: /getsong song name", parse_mode=None)
        return

    if not may_use(message.from_user.id):
        await message.reply("🔒 You are not allowed to use this bot.", parse_mode=None)
        return
    # A direct hit we already uploaded before: instant.
    cached = cache_get("q|" + normalize_query(query))
    if cached:
        try:
            await send_cached_audio(message.chat.id, cached)
            return
        except DeliveryBusy as e:
            await message.reply(busy_text(e.wait), parse_mode=None)
            return
        except Exception:
            log.warning("cached audio failed, searching fresh")

    _requester(message.from_user)
    status = await message.reply(f"🔍 Searching: {query}", parse_mode=None)

    songs = await saavn_search(query)                    # JioSaavn first ...
    if songs:
        body, kb = saavn_list(query, songs)
        try:
            await status.edit_text(body, reply_markup=kb, parse_mode=None)
            _close_list(status)
        except Exception:
            _close_list(await message.answer(body, reply_markup=kb, parse_mode=None))
        return
    if not configured():                                 # ... the VK accounts only when JioSaavn gave nothing
        await status.edit_text("❌ Nothing found right now. Try again in a minute.", parse_mode=None)
        return

    try:
        result = await vk_search_any(query)

        if result["kind"] == "list":
            body = f"🎵 {query}\n\n{result['text'] or 'No results.'}"
            try:
                await status.edit_text(body, reply_markup=result.get("keyboard"), parse_mode=None)
                _close_list(status)
            except Exception:
                _close_list(await message.answer(body, reply_markup=result.get("keyboard"), parse_mode=None))

        elif result["kind"] == "audio":
            await status.edit_text(f"⏬ Sending: {result['title']}...", parse_mode=None)
            await send_audio_result(
                message.chat.id, result, "q|" + normalize_query(query)
            )
            await status.delete()

    except SourceBusy as e:
        mins = max(1, int(e.wait // 60) + 1)
        try:
            await status.edit_text(
                f"⏳ All music accounts are rate-limited right now (~{mins} min). Try again shortly.",
            parse_mode=None,
        )
        except Exception:
            pass

    except DeliveryBusy as e:
        try:
            await status.edit_text(busy_text(e.wait), parse_mode=None)
        except Exception:
            pass

    except Exception as e:
        log.exception("search failed")
        try:
            await status.edit_text(f"❌ Search failed: {e}", parse_mode=None)
        except Exception:
            pass



# ================= JioSaavn first (SAAVN_API), the VK accounts are the fallback =================
SAAVN_API = env_str("SAAVN_API", "https://jiosaavn-api-privatecvc2.vercel.app").rstrip("/")
saavn_registry: dict = {}        # key -> {"songs": [...], "ts": time}


def saavn_parse(data) -> list[dict]:
    """Up to 5 songs out of a /search/songs answer (both the old `primaryArtists` / `link` shape and the newer `artists` / `url` one)."""
    res = (((data or {}).get("data") or {}).get("results")) or []
    out = []
    for r in res:
        if not isinstance(r, dict):
            continue
        link = None
        for d in reversed(r.get("downloadUrl") or []):               # the last entry is the best quality (320 kbps)
            if isinstance(d, dict):
                link = d.get("link") or d.get("url")
            elif isinstance(d, str):
                link = d
            if link:
                break
        if not link:
            continue
        artists = r.get("primaryArtists")
        if not isinstance(artists, str) or not artists:
            prim = ((r.get("artists") or {}).get("primary")) or []
            artists = ", ".join(str(a.get("name")) for a in prim if isinstance(a, dict) and a.get("name"))
        try:
            dur = int(float(r.get("duration") or 0))
        except (TypeError, ValueError):
            dur = 0
        out.append({"title": html.unescape(str(r.get("name") or "Unknown"))[:100], "artist": html.unescape(artists or "Unknown")[:100], "duration": dur, "url": link})
        if len(out) >= 5:
            break
    return out


async def saavn_search(query: str) -> list[dict]:
    """[] when JioSaavn is down / has nothing - the caller then uses the VK accounts."""
    if not SAAVN_API:
        return []
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as sess:
            async with sess.get(f"{SAAVN_API}/search/songs", params={"query": query, "limit": 5}, headers={"User-Agent": "Mozilla/5.0"}) as r:
                if r.status != 200:
                    log.info("saavn search HTTP %s", r.status)
                    return []
                data = await r.json(content_type=None)
        return saavn_parse(data)
    except Exception as e:  # noqa: BLE001
        log.info("saavn search failed: %s", e)
        return []


def saavn_list(query: str, songs: list[dict]) -> tuple[str, InlineKeyboardMarkup]:
    key = uuid.uuid4().hex[:8]
    saavn_registry[key] = {"songs": songs, "ts": time.time()}
    for k in [k for k, v in saavn_registry.items() if time.time() - v["ts"] > 1800]:
        saavn_registry.pop(k, None)
    lines = [f"🎵 {query}", ""]
    for n, sg in enumerate(songs, 1):
        d = f" ({sg['duration'] // 60}:{sg['duration'] % 60:02d})" if sg["duration"] else ""
        lines.append(f"{n}. {sg['title']} - {sg['artist']}{d}")
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=str(n), callback_data=f"js|{key}|{n - 1}") for n in range(1, len(songs) + 1)]])
    return "\n".join(lines), kb


async def saavn_send(chat_id: int, sg: dict):
    """Telegram fetches the file from the link itself; if it refuses, the bytes are downloaded and uploaded."""
    cap = _caption()
    meta = dict(title=sg["title"], performer=sg["artist"], duration=sg["duration"] or None, **cap)
    try:
        await bot.send_chat_action(chat_id=chat_id, action="upload_voice")
    except Exception:
        pass
    try:
        return await deliver(lambda: bot.send_audio(chat_id=chat_id, audio=sg["url"], **meta))
    except DeliveryBusy:
        raise
    except Exception:
        log.info("saavn: Telegram could not fetch the link, uploading the bytes")
    path = os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex + ".m4a")
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as sess:
            async with sess.get(sg["url"], headers={"User-Agent": "Mozilla/5.0"}) as r:
                if r.status != 200:
                    raise RuntimeError(f"file HTTP {r.status}")
                size = 0
                with open(path, "wb") as f:
                    async for chunk in r.content.iter_chunked(256 * 1024):
                        size += len(chunk)
                        if size > 45 * 1024 * 1024:
                            raise RuntimeError("file too big")
                        f.write(chunk)
        name = sanitize_filename(f"{sg['artist']} - {sg['title']}")[:80] + ".m4a"
        return await deliver(lambda: bot.send_audio(chat_id=chat_id, audio=FSInputFile(path, filename=name), **meta))
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


@router.callback_query(F.data.startswith("js|"))
async def on_saavn_button(cb: CallbackQuery):
    if not cb.message:
        await cb.answer()
        return
    try:
        _, key, idx = cb.data.split("|")
        sg = saavn_registry[key]["songs"][int(idx)]
    except (ValueError, KeyError, IndexError):
        await cb.answer("Expired. Search again.", show_alert=True)
        return
    if not may_use(cb.from_user.id):
        await cb.answer("🔒 Not allowed.", show_alert=True)
        return
    lim = allow("tap", cb.from_user.id)
    if lim is not None:
        text = notice_for(cb.from_user.id, lim)
        await cb.answer(text[:200], show_alert=True) if text else await cb.answer()
        return
    await cb.answer("⏬")
    _requester(cb.from_user)
    status = None
    try:
        status = await cb.message.answer(f"⏬ {sg['title']}…", parse_mode=None)
        await saavn_send(cb.message.chat.id, sg)
    except DeliveryBusy as e:
        await cb.message.answer(busy_text(e.wait), parse_mode=None)
    except Exception as e:  # noqa: BLE001
        log.exception("saavn send failed")
        await cb.message.answer(f"❌ Could not send it: {type(e).__name__}", parse_mode=None)
    finally:
        end_job(cb.from_user.id)
        if status is not None:
            try:
                await status.delete()
            except Exception:
                pass


# ================= PROXY BUTTONS =================
@router.callback_query(F.data.startswith("vb|"))
async def on_vk_button(cb: CallbackQuery):
    if not cb.message:
        await cb.answer()
        return

    entry = button_registry.get(cb.data.split("|", 1)[1])
    if not entry:
        await cb.answer("Expired. Search again.", show_alert=True)
        return

    if not configured() or not may_use(cb.from_user.id):
        await cb.answer("🔒 Not allowed.", show_alert=True)
        return

    # Tap budget. Recorded at the moment of the tap, so two queries fired by a
    # double-tap (same millisecond) and any burst of versions/pages all land in
    # the same window and get dropped here - before an account is touched.
    lim = allow("tap", cb.from_user.id)
    if lim is not None:
        text = notice_for(cb.from_user.id, lim)
        if text:
            # Telegram caps alert text at 200 chars - the notices are built
            # short on purpose.
            await cb.answer(text[:200], show_alert=True)
        else:
            await cb.answer()  # silently close the spinner, no alert spam
        return

    try:
        await _tap_job(cb, entry)
    finally:
        end_job(cb.from_user.id)


async def _tap_job(cb: CallbackQuery, entry: dict):
    _requester(cb.from_user)
    # A tap must run on the account that received this list, otherwise the
    # message id is not visible to it.
    acc = account_of(entry.get("session")) or (ACCOUNTS[0] if ACCOUNTS else None)
    if acc is None:
        await cb.answer("Not ready, try again.", show_alert=True)
        return
    acc["busy"] += 1
    acc["jobs"] += 1
    session_string = acc["session"]

    chat_id = cb.message.chat.id
    t = entry["text"].strip()
    track_key = entry.get("track_key")
    is_number = t in DIGITS

    # Instant reply: this exact track (not just this number) was fetched before.
    if is_number and track_key:
        cached = cache_get(track_key)
        if cached:
            try:
                await cb.answer("⚡")
                await send_cached_audio(chat_id, cached)
                release_account(acc)
                return
            except DeliveryBusy as e:
                release_account(acc)
                await cb.answer()
                await cb.message.answer(busy_text(e.wait), parse_mode=None)
                return
            except Exception:
                log.warning("cached audio failed, fetching fresh")

    await cb.answer("⏳")

    # A tap is not instant (the source bot has to hand the file over), so show
    # one small status line instead of a silent pause. It is removed again the
    # moment the track is delivered.
    status = None
    if is_number:
        hint = ""
        if track_key and track_key.count("|") >= 2:
            hint = track_key.split("|")[1]
        try:
            status = await cb.message.answer(f"⏬ {hint}…" if hint else "⏬ Getting it…", parse_mode=None)
        except Exception:
            status = None

    if is_number:
        expect = "audio"
    elif any(x in t for x in ["⬅", "➡", "◀", "▶", "«", "»", "←", "→"]):
        expect = "edited"
    else:
        expect = "any"

    try:
        result = await vk_click(session_string, entry, expect)
        kind = result.get("kind")

        if kind == "audio":
            if status is not None:
                try:
                    await status.edit_text(f"⚙️ Sending: {result.get('title') or 'track'}…", parse_mode=None)
                except Exception:
                    pass
            await send_audio_result(chat_id, result, track_key if is_number else None)

        elif kind == "list":
            query_key = entry.get("query_key") or ""
            text = f"🎵 {query_key}\n\n{result.get('text') or 'Updated'}"
            kb = result.get("keyboard")
            try:
                await cb.message.edit_text(text, reply_markup=kb, parse_mode=None)
            except Exception:
                # "message is not modified" etc. - nothing more to do
                log.info("edit skipped", exc_info=True)

        elif kind == "deleted":
            try:
                await cb.message.delete()
            except Exception:
                pass

        # kind == "none": button had no visible effect, stay quiet

    except TimeoutError:
        await cb.message.answer("⏱ Timed out, tap again.", parse_mode=None)
    except FloodWaitError as e:
        wait = int(getattr(e, "seconds", 60) or 60)
        mins = max(1, wait // 60 + 1)
        await cb.message.answer(
            f"⏳ This account hit a Telegram rate limit (~{mins} min). "
            "Search the song again instead — the search will go out on another account.",
            parse_mode=None,
        )
    except SourceBusy as e:
        mins = max(1, int(e.wait // 60) + 1)
        await cb.message.answer(f"⏳ All accounts are rate-limited right now (~{mins} min).", parse_mode=None)
    except DeliveryBusy as e:
        await cb.message.answer(busy_text(e.wait), parse_mode=None)
    except Exception as e:
        log.exception("button action failed")
        await cb.message.answer(f"❌ Button action failed: {type(e).__name__}: {e}", parse_mode=None)
    finally:
        release_account(acc)
        if status is not None:
            try:
                await status.delete()
            except Exception:
                pass


# ================= MAIN =================
def cleanup_downloads(max_age: int = 3600):
    """Drop leftovers of crashed downloads so the disk stays clean."""
    now = time.time()
    try:
        for name in os.listdir(DOWNLOAD_DIR):
            path = os.path.join(DOWNLOAD_DIR, name)
            try:
                if now - os.path.getmtime(path) > max_age:
                    os.remove(path)
            except OSError:
                pass
    except OSError:
        pass


async def janitor():
    while True:
        await asyncio.sleep(300)
        cleanup_downloads()
        try:
            cache_flush()
        except Exception:
            log.warning("cache flush failed", exc_info=True)


async def setup(the_bot) -> None:
    """Called once at start-up: hands over the bot and starts the background jobs. Does nothing without VK_SESSION."""
    global bot
    bot = the_bot
    if not configured():
        log.info("vkmusic: VK_SESSION / TELEGRAM_API_ID / TELEGRAM_API_HASH not set - /getsong is off")
        return
    cleanup_downloads(0)
    _tasks.append(asyncio.create_task(janitor()))
    _tasks.append(asyncio.create_task(warm_accounts()))
    log.info("vkmusic: %d account(s)", len(ACCOUNTS))


async def warm_accounts():
    """Connect every account once at startup.

    Surfaces a dead session immediately (visible in /status) instead of on the
    first tap, and the first search skips the handshake.
    """
    for acc in ACCOUNTS:
        if acc.get("dead"):
            continue
        try:
            await get_pooled_client(acc["session"])
            log.info("account %s ready", acc["label"])
        except RuntimeError as e:
            if "not authorised" in str(e).lower():
                acc["dead"] = True
                log.error("account %s is not authorised - removed from the pool", acc["label"])
            else:
                log.warning("account %s warmup failed: %s", acc["label"], e)
        except Exception as e:
            log.warning("account %s warmup failed: %s", acc["label"], e)




def status_text() -> str:
    """Owner-only report: how the work is split between the accounts + the caps that are set."""
    now = time.time()
    lanes = lane_stats()
    cache = cache_stats()
    lines = [
        f"👥 Music accounts: {len(ACCOUNTS)}  (pool {'ON' if len(ACCOUNTS) > 1 else 'off - one account'})",
        f"🚦 {MAX_PARALLEL} at a time · {ACC_MIN_INTERVAL:g}s between taps per account",
        f"🐢 Caps per user: {SEARCH_LIMIT} searches/{int(SEARCH_WINDOW)}s ({SEARCH_GAP:g}s apart) · {TAP_LIMIT} taps/{int(TAP_WINDOW)}s · 1 job at a time"
        + (f" · bot-wide {GLOBAL_LIMIT}/{int(GLOBAL_WINDOW)}s" if GLOBAL_LIMIT else " · no bot-wide cap"),
        f"📤 Send lanes: {lanes['lanes']} · " + (f"{lanes['cooling']} cooling" if lanes["cooling"] else "all clear") + f" · {lanes['floods']} throttle(s)",
        f"💾 Cache: {cache['entries']} tracks · {cache['rate']:.0f}% hits",
        f"🗑 Song message deletes itself after {int(DELETE_AFTER)}s" if DELETE_AFTER else "🗑 Songs are kept (auto-delete off)",
    ]
    total = sum(a["jobs"] for a in ACCOUNTS) or 0
    for a in ACCOUNTS:
        if a.get("dead"):
            state = "❌ not authorised"
        else:
            left = int(max(0, a["cooldown_until"] - now))
            state = f"⏳ cooling {left // 60}m{left % 60:02d}s" if left else "✅ ready"
        share = f"{100 * a['jobs'] // total}%" if total else "-"
        lines.append(f"• {a['label']}: {state} · {a['jobs']} jobs ({share}) · {a['floods']} flood(s)")
    return "\n".join(lines)


@router.message(Command("vkstatus"))
async def cmd_vkstatus(message: Message):
    """Secret, owner only: silent for everybody else."""
    from services import admin as admin_svc
    if not message.from_user or admin_svc.role(message.from_user.id) != "owner":
        return
    await message.reply(status_text() if configured() else "VK_SESSION is not set.", parse_mode=None)
