"""Extra song catalogue next to JioSaavn (Listen tab + Bedroom): a bigger library that JioSaavn alone does not have.

Search  : GET {EXTRA_API_URL}/api/search?query=..   (key(s) in EXTRA_API_KEY, comma separated, sent as X-API-Key; the key never goes to the browser)
Audio   : GET {EXTRA_API_URL}/api/track?url=..  -> a file link: either a normal https link or a Telegram message link (t.me/<channel>/<id>).
          The server fetches the file once (Telegram links through the bot account: needs TELEGRAM_API_ID / TELEGRAM_API_HASH), keeps it in a
          small disk cache and serves it as an ordinary audio file with Range support (seek + background play work like any <audio>).
Without EXTRA_API_KEY this module does nothing and Listen stays JioSaavn-only. A song here has id/url "x:<id>" and the field x = <id>."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from pathlib import Path

log = logging.getLogger("ella.extra")
VID = re.compile(r"^[A-Za-z0-9_-]{11}$")
TME = re.compile(r"^https?://t\.me/(?:c/)?([A-Za-z0-9_]+)/(\d+)")
CACHE = Path(os.getenv("EXTRA_CACHE_DIR", "/tmp/ella-x"))
MAX_FILES, MAX_BYTES = 60, 60 * 1024 * 1024
_locks: dict[str, asyncio.Lock] = {}
_bad: dict[str, float] = {}
_tg = []


# The free plan allows 200 API calls a day, so: identical searches are answered from memory for 12 h, and we stop calling at DAILY_MAX.
DAILY_MAX = int(os.getenv("EXTRA_DAILY_MAX", "170") or 170)
_used = {"day": "", "n": 0}
_cache: dict[str, tuple[float, list]] = {}


def keys() -> list[str]:
    return [k.strip() for k in re.split(r"[,\s;]+", os.getenv("EXTRA_API_KEY") or "") if k.strip()]


_used: dict[str, int] = {}          # key -> calls today
_dead: set[str] = set()             # keys the API refused today (limit reached / invalid)


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 19800 - 3600))     # the plan resets at 01:00 IST


def _pick() -> str | None:
    """The key with the fewest calls today that is still usable (spreads the load over all keys)."""
    day = _today()
    if _used.get("_day") != day:
        _used.clear(); _dead.clear(); _used["_day"] = day
    ok = [k for k in keys() if k not in _dead and _used.get(k, 0) < DAILY_MAX]
    if not ok:
        return None
    k = min(ok, key=lambda x: _used.get(x, 0))
    _used[k] = _used.get(k, 0) + 1
    return k


def calls_today() -> int:
    return sum(v for k, v in _used.items() if k != "_day")


async def _get(path: str, params: dict, timeout: float):
    """GET on the API with the next free key; a key the API refuses (401/402/403/429) is set aside for today and the next one is tried."""
    import httpx
    last = None
    for _ in range(max(1, len(keys()))):
        k = _pick()
        if not k:
            break
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as c:
            r = await c.get(api_url() + path, params=params, headers={"X-API-Key": k, "User-Agent": "Ella/1.0"})
        if r.status_code in (401, 402, 403, 429):
            _dead.add(k)
            last = r
            continue
        r.raise_for_status()
        return r
    raise RuntimeError("no usable key" if last is None else f"all keys refused ({last.status_code})")


def api_url() -> str:
    return (os.getenv("EXTRA_API_URL") or "https://api.onegrab.fun").strip().rstrip("/")


def enabled() -> bool:
    return bool(keys())


def _clean_title(t: str) -> str:
    t = re.sub(r"\s*[\[(](official|lyric|lyrics|audio|video|full|hd|4k|8k)[^\])]*[\])]", "", str(t), flags=re.I)
    t = re.sub(r"\s*\|.*$", "", t)
    return t.strip(" -|") or str(t)


def _to_song(r: dict) -> dict | None:
    vid = str(r.get("id") or "")
    if not VID.match(vid):
        return None
    thumb = str(r.get("thumbnail") or "")
    try:
        dur = int(float(r.get("duration") or 0))
    except (TypeError, ValueError):
        dur = 0
    return {"id": "x:" + vid, "x": vid, "title": _clean_title(r.get("title") or "Unknown")[:100], "artist": str(r.get("channel") or "")[:100],
            "album": "", "duration": dur, "image": thumb if thumb.startswith("https://") else "", "url": "x:" + vid, "hq": "x:" + vid, "src": "extra"}


async def search(q: str, limit: int = 8) -> list[dict]:
    if not enabled():
        return []
    key = re.sub(r"\s+", " ", q.lower().strip())
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 43200:
        return hit[1][:limit]
    try:
        r = await _get("/api/search", {"query": q, "limit": limit}, 8)
        rows = r.json().get("results") or []
    except Exception as e:  # noqa: BLE001
        log.warning("extra search failed: %s: %s", type(e).__name__, str(e)[:120])
        return []
    out = [s for s in (_to_song(x) for x in rows if isinstance(x, dict) and (x.get("duration") or 0) <= 1200) if s]   # skip 20 min+ (mixes, films)
    log.warning("extra search %r -> %d songs (calls today: %d)", q[:40], len(out), calls_today())
    if len(_cache) > 500:
        _cache.clear()
    _cache[key] = (time.time(), out)
    return out[:limit]


def cached(vid: str) -> Path | None:
    for p in CACHE.glob(vid + ".*"):
        if p.suffix != ".part" and p.stat().st_size > 20_000:
            return p
    return None


def _trim() -> None:
    files = sorted((p for p in CACHE.glob("*.*") if p.suffix != ".part"), key=lambda p: p.stat().st_mtime)
    while len(files) > MAX_FILES:
        files.pop(0).unlink(missing_ok=True)


async def _telegram():
    if _tg:
        return _tg[0]
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    c = TelegramClient(StringSession(), int(os.environ["TELEGRAM_API_ID"]), os.environ["TELEGRAM_API_HASH"].strip())
    await c.start(bot_token=os.environ["ELLA_BOT_TOKEN"].strip())
    _tg.append(c)
    return c


async def _fetch(vid: str) -> Path:
    import httpx
    CACHE.mkdir(parents=True, exist_ok=True)
    r = await _get("/api/track", {"url": "https://www.youtube.com/watch?v=" + vid}, 30)
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
        link = str(r.json().get("cdnurl") or "")
        if not link:
            raise RuntimeError("no file link")
        m = TME.match(link)
        if m:
            chan, mid = m.group(1), int(m.group(2))
            cl = await _telegram()
            msg = await cl.get_messages(chan if not link.startswith("https://t.me/c/") else int("-100" + chan), ids=mid)
            if not msg or not getattr(msg, "media", None):
                raise RuntimeError("telegram message has no file")
            ext = ".m4a" if "mp4" in str(getattr(getattr(msg, "file", None), "mime_type", "")) else (getattr(msg.file, "ext", None) or ".mp3")
            out = CACHE / (vid + ext)
            tmp = CACHE / (vid + ext + ".part")
            await cl.download_media(msg, file=str(tmp))
            tmp.replace(out)
            return out
        if not link.startswith("https://"):
            raise RuntimeError("bad file link")
        ext = ".m4a" if ".m4a" in link else ".mp3"
        out, tmp, n = CACHE / (vid + ext), CACHE / (vid + ext + ".part"), 0
        async with c.stream("GET", link, headers={"User-Agent": "Ella/1.0"}) as s:
            s.raise_for_status()
            with tmp.open("wb") as f:
                async for chunk in s.aiter_bytes(65536):
                    n += len(chunk)
                    if n > MAX_BYTES:
                        raise RuntimeError("too big")
                    f.write(chunk)
        tmp.replace(out)
        return out


async def audio_file(vid: str) -> Path:
    """Cached audio file of a song (downloads it first if needed). RuntimeError = cannot be streamed."""
    if not VID.match(vid) or not enabled():
        raise RuntimeError("unavailable")
    CACHE.mkdir(parents=True, exist_ok=True)
    p = cached(vid)
    if p:
        p.touch()
        return p
    if time.time() - _bad.get(vid, 0) < 60:
        raise RuntimeError("recently failed")
    async with _locks.setdefault(vid, asyncio.Lock()):
        p = cached(vid)
        if p:
            return p
        try:
            p = await asyncio.wait_for(_fetch(vid), 90)
            if p.stat().st_size < 20_000:
                p.unlink(missing_ok=True)
                raise RuntimeError("empty file")
            log.warning("extra audio %s ok (%d KB)", vid, p.stat().st_size // 1024)
            _trim()
            return p
        except asyncio.CancelledError:
            raise
        except BaseException as e:  # noqa: BLE001
            _bad[vid] = time.time()
            log.warning("extra audio %s failed: %s: %s", vid, type(e).__name__, str(e)[:160])
            raise RuntimeError("unavailable")
