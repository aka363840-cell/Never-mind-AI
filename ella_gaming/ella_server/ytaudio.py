"""YouTube songs for the Listen tab / Bedroom: SEARCH only (ytmusicapi = YouTube Music's own search, no key, no login).
Playing happens in each phone with YouTube's embedded player (web/js/engine.js), from the phone's own IP - so the server never downloads
anything and YouTube's "confirm you're not a bot" check never applies. A YouTube song has url "yt:<videoId>"."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from pathlib import Path

log = logging.getLogger("ella.ytaudio")
VID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_ytm = []


def _secs(v) -> int:
    try:
        parts = [int(x) for x in str(v).split(":")]
    except ValueError:
        return 0
    n = 0
    for p in parts:
        n = n * 60 + p
    return n


def _search_sync(q: str, limit: int) -> list[dict]:
    if not _ytm:
        from ytmusicapi import YTMusic
        _ytm.append(YTMusic())
    out = []
    for r in _ytm[0].search(q, filter="songs", limit=limit)[:limit]:
        vid = r.get("videoId")
        if not vid or not VID.match(vid):
            continue
        dur = r.get("duration_seconds") or _secs(r.get("duration"))
        th = (r.get("thumbnails") or [{}])[-1].get("url", "")
        alb = r.get("album") or {}
        out.append({"id": "yt:" + vid, "yt": vid, "title": str(r.get("title") or "Unknown")[:100],
                    "artist": ", ".join(a.get("name", "") for a in (r.get("artists") or []) if a.get("name"))[:100] or "YouTube",
                    "album": str(alb.get("name") or "")[:80], "duration": int(dur or 0), "image": th if th.startswith("https://") else "",
                    "url": "yt:" + vid, "hq": "yt:" + vid, "src": "youtube"})
    return out


async def search(q: str, limit: int = 10) -> list[dict]:
    """YouTube songs for a query; [] when YouTube Music is unreachable (never breaks the JioSaavn results)."""
    try:
        out = await asyncio.wait_for(asyncio.to_thread(_search_sync, q, limit), 8)
        log.warning("youtube search %r -> %d songs", q[:40], len(out))          # warning level on purpose: visible in the Railway logs
        return out
    except BaseException as e:  # noqa: BLE001
        log.warning("youtube search failed: %s: %s", type(e).__name__, str(e)[:160])
        return []


# ---------------------------------------------------------------- real audio file (so it keeps playing with the screen off)
# The server fetches the audio once (cobalt first, then yt-dlp), keeps it in a small disk cache and serves it as an ordinary audio file
# with Range support. The phone plays it in a normal <audio> element, which Android/iOS keep alive in the background.
# If neither source works (YouTube's bot check), the endpoint answers 502 and the app falls back to the embedded player.
CACHE = Path(os.getenv("YT_CACHE_DIR", "/tmp/ella-yt"))
MAX_FILES = 40
MAX_BYTES = 40 * 1024 * 1024
COBALT = os.getenv("COBALT_API_URL", "http://cobalt.railway.internal:9000").rstrip("/")
_locks: dict[str, asyncio.Lock] = {}
_bad: dict[str, float] = {}          # vid -> time of the last failure (don't hammer YouTube for a video that just failed)


def cached(vid: str) -> Path | None:
    for p in CACHE.glob(vid + ".*"):
        if p.suffix not in (".part", ".ytdl") and p.stat().st_size > 20_000:
            return p
    return None


def _trim():
    files = sorted((p for p in CACHE.glob("*.*") if p.suffix not in (".part", ".ytdl")), key=lambda p: p.stat().st_mtime)
    while len(files) > MAX_FILES:
        files.pop(0).unlink(missing_ok=True)


async def _from_cobalt(vid: str) -> Path | None:
    import httpx
    async with httpx.AsyncClient(timeout=40, follow_redirects=True) as c:
        r = await c.post(COBALT + "/", json={"url": "https://www.youtube.com/watch?v=" + vid, "downloadMode": "audio", "audioFormat": "mp3"},
                         headers={"Accept": "application/json", "Content-Type": "application/json"})
        j = r.json()
        if j.get("status") not in ("tunnel", "redirect", "stream") or not j.get("url"):
            raise RuntimeError("cobalt: " + str((j.get("error") or {}).get("code") or j.get("status")))
        tmp = CACHE / (vid + ".mp3.part")
        n = 0
        async with c.stream("GET", j["url"]) as s:
            s.raise_for_status()
            with tmp.open("wb") as f:
                async for chunk in s.aiter_bytes(65536):
                    n += len(chunk)
                    if n > MAX_BYTES:
                        raise RuntimeError("too big")
                    f.write(chunk)
        if n < 20_000:
            raise RuntimeError("cobalt: empty file")
        out = CACHE / (vid + ".mp3")
        tmp.replace(out)
        return out


def _ytdlp_sync(vid: str) -> Path:
    last = None
    for clients in (None, ["tv_embedded"]):
        try:
            return _ytdlp_once(vid, clients)
        except Exception as e:  # noqa: BLE001
            last = e
    raise last


def _ytdlp_once(vid: str, clients) -> Path:
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "socket_timeout": 15, "retries": 1,
            "format": "bestaudio[ext=m4a]/bestaudio/best", "outtmpl": str(CACHE / "%(id)s.%(ext)s"),
            "max_filesize": MAX_BYTES}
    if clients:
        opts["extractor_args"] = {"youtube": {"player_client": clients}}
    proxy = os.getenv("YTDLP_PROXY", "").strip()
    if proxy:
        opts["proxy"] = proxy
    with yt_dlp.YoutubeDL(opts) as y:
        y.download(["https://www.youtube.com/watch?v=" + vid])
    p = cached(vid)
    if not p:
        raise RuntimeError("yt-dlp: no file")
    return p


async def audio_file(vid: str) -> Path:
    """Path of the cached audio file for a video (downloads it if needed). Raises RuntimeError when no source works."""
    if not VID.match(vid):
        raise RuntimeError("bad id")
    CACHE.mkdir(parents=True, exist_ok=True)
    p = cached(vid)
    if p:
        p.touch()
        return p
    if time.time() - _bad.get(vid, 0) < 120:
        raise RuntimeError("recently failed")
    lock = _locks.setdefault(vid, asyncio.Lock())
    async with lock:
        p = cached(vid)
        if p:
            return p
        errs = []
        for name, fn in (("cobalt", _from_cobalt), ("yt-dlp", lambda v: asyncio.to_thread(_ytdlp_sync, v))):
            try:
                p = await asyncio.wait_for(fn(vid), 35)
                log.warning("youtube audio %s via %s ok (%d KB)", vid, name, p.stat().st_size // 1024)
                _trim()
                return p
            except BaseException as e:  # noqa: BLE001
                if isinstance(e, asyncio.CancelledError):
                    raise
                errs.append(f"{name}: {type(e).__name__}: {str(e)[:120]}")
        _bad[vid] = time.time()
        log.warning("youtube audio %s failed: %s", vid, " | ".join(errs))
        raise RuntimeError("no source")
