"""Live English words for WordSeek (free, no key): a bigger "is this a real word?" check and a daily-refreshed pool of common answers.

Nothing about the game changes: a guess that our built-in list doesn't know is checked online (dictionaryapi.dev, then Datamuse) before it is
rejected; the answer pool is refreshed from Datamuse word frequencies (only words our own list also knows). Any failure -> the built-in lists."""
from __future__ import annotations

import asyncio
import logging
import re

import aiohttp

from game import livewords as LW, wordseek as W
from game.wordseek_data import VALID

log = logging.getLogger(__name__)
_TIMEOUT = aiohttp.ClientTimeout(total=1.5)         # short: a word lookup must never hold a game up
_HEADERS = {"User-Agent": "EllaBot/1.0 (Telegram bot; word games)", "Accept": "application/json"}
_cache: dict[str, bool] = {}
_sem = asyncio.Semaphore(3)
MIN_POOL = 300
_SLOW = aiohttp.ClientTimeout(total=20)                # the daily pool refresh is in the background, it may take its time


async def _fetch(url: str, timeout: aiohttp.ClientTimeout | None = None) -> tuple[int, object]:
    """(status, json or None); status 0 = network problem."""
    try:
        async with aiohttp.ClientSession(timeout=timeout or _TIMEOUT, headers=_HEADERS) as s:
            async with s.get(url) as r:
                if r.status != 200:
                    return r.status, None
                return 200, await r.json(content_type=None)
    except Exception as e:  # noqa: BLE001
        log.info("wordlive %s: %s", url.split("/")[2], e)
        return 0, None


def freq(tags) -> float:
    for t in tags or ():
        if isinstance(t, str) and t.startswith("f:"):
            try:
                return float(t[2:])
            except ValueError:
                return 0.0
    return 0.0


def datamuse_hit(word: str, data) -> bool:
    """Datamuse returns spelling-lookalikes too: only an exact match counts."""
    return isinstance(data, list) and bool(data) and isinstance(data[0], dict) and data[0].get("word", "").lower() == word


async def exists(word: str) -> bool:
    """Is `word` a real English word? dictionaryapi.dev first, Datamuse second. Unknown (network down) -> False, and is not remembered."""
    w = (word or "").strip().lower()
    if not re.fullmatch(r"[a-z]{3,12}", w):
        return False
    if w in _cache:
        return _cache[w]
    async with _sem:
        (st, _), (st2, data) = await asyncio.gather(_fetch(f"https://api.dictionaryapi.dev/api/v2/entries/en/{w}"),
                                                     _fetch(f"https://api.datamuse.com/words?sp={w}&md=f&max=1"))     # both at once: at most ~1.5 s in all
        ok = st == 200 or (st2 == 200 and datamuse_hit(w, data))
        sure = st in (200, 404) and st2 == 200
    if ok or sure:
        if len(_cache) > 5000:
            _cache.clear()
        _cache[w] = ok
    return ok


def pool_from(data, n: int) -> list[str]:
    """Common n-letter words from a Datamuse list, limited to words our own list also knows (real, non-name words)."""
    known = VALID.get(n, ())
    out = []
    for it in data if isinstance(data, list) else ():
        w = str(it.get("word", "")).lower() if isinstance(it, dict) else ""
        if len(w) == n and w.isalpha() and w in known and freq(it.get("tags")) >= 1.0:
            out.append(w)
    return out


async def learn(word: str) -> bool:
    """Online check; a real word is remembered for all word games."""
    if not await exists(word):
        return False
    w = word.strip().lower()
    if w not in LW.LEARNED:
        LW.LEARNED.add(w)
        await _save(w)
    return True


MAX_SAVED = 60000


async def _save(w: str) -> None:
    """Remember the word in the database (best effort: a failure only means it is looked up again after a restart)."""
    if len(LW.LEARNED) > MAX_SAVED:
        return
    try:
        from database.models import LearnedWord
        from database.session import db
        async with db.tx() as s:
            if await s.get(LearnedWord, w) is None:
                s.add(LearnedWord(word=w))
    except Exception:
        log.debug("could not save learned word", exc_info=True)


async def load_saved() -> None:
    try:
        from sqlalchemy import select
        from database.models import LearnedWord
        from database.session import db
        async with db.tx() as s:
            rows = (await s.execute(select(LearnedWord.word))).scalars().all()
        LW.LEARNED.update(rows)
        log.info("learned words loaded: %d", len(rows))
    except Exception:
        log.exception("could not load learned words (continuing)")


def long_from(data, n: int, known) -> list[str]:
    out = []
    for it in data if isinstance(data, list) else ():
        w = str(it.get("word", "")).lower() if isinstance(it, dict) else ""
        if len(w) == n and w.isalpha() and w in known and freq(it.get("tags")) >= 0.5:
            out.append(w)
    return out


async def refresh() -> None:
    from game import wordchain as WCH
    known = WCH.words()                                # the 112k-word list: keeps names and junk out of the long pools
    for n in range(7, 15):
        st, data = await _fetch(f"https://api.datamuse.com/words?sp={'?' * n}&md=f&max=1000", _SLOW)
        words = long_from(data, n, known) if st == 200 else []
        if len(words) >= 60:
            LW.LONG[n] = tuple(words)
            log.info("live words %d letters: %d", n, len(words))
    for n in (4, 5, 6):
        st, data = await _fetch(f"https://api.datamuse.com/words?sp={'?' * n}&md=f&max=1000", _SLOW)
        words = pool_from(data, n) if st == 200 else []
        if len(words) >= MIN_POOL:
            W.LIVE_ANSWERS[n] = tuple(words)
            log.info("wordseek live pool %d letters: %d words", n, len(words))


async def refresh_loop() -> None:
    await load_saved()
    while True:
        try:
            await refresh()
        except Exception:
            log.exception("wordseek pool refresh failed (built-in list stays)")
        await asyncio.sleep(24 * 3600)
