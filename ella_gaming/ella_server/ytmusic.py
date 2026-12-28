"""YouTube Music source (search + audio) for the Listen tab, the home page and the music room.

Needs one Railway variable on the MINI APP service:  YT_COOKIES  = the content of a cookies.txt (Netscape format) of a logged-in YouTube
account (or YT_COOKIES_B64 = the same, base64). Without it the source stays off. When YouTube stops accepting the cookies (they expire) the
source answers with nothing, the /livetest row "YT Music" turns red and says "cookies expired": paste fresh cookies into the variable and redeploy.
Search: ytmusicapi (YouTube Music). Audio: yt-dlp downloads the audio once to a small cache and OUR server plays it (the googlevideo
links are tied to the server's IP, so the player cannot use them directly). Songs carry y=<videoId>, via "YT Music", src "ytmusic".
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import os
import re
import tempfile
import time
from pathlib import Path

log = logging.getLogger("ella.ytmusic")

VID = re.compile(r"^[A-Za-z0-9_-]{11}$")
CACHE = Path(os.getenv("YTMUSIC_CACHE") or Path(tempfile.gettempdir()) / "ella-yt")
MAX_FILES = 40
AUTH_WORDS = ("sign in", "cookies", "not a bot", "login", "confirm you", "account", "403")

_state = {"expired": False, "error": "", "at": 0.0, "ok_at": 0.0}
_cache: dict[str, tuple[float, list]] = {}
_bad: dict[str, float] = {}
_locks: dict[str, asyncio.Lock] = {}
_cookie_file: tuple[str, Path] | None = None


def cookies_text() -> str:
    raw = (os.getenv("YT_COOKIES_B64") or "").strip()
    if raw:
        try:
            return base64.b64decode(raw).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return ""
    txt = (os.getenv("YT_COOKIES") or "").strip().strip("\"'")
    return txt.replace("\\n", "\n").replace("\\t", "\t")        # a one-line paste with literal \n works too


def enabled() -> bool:
    return os.getenv("YTMUSIC_OFF", "0") != "1" and bool(cookies_text())


def valid(v: str) -> bool:
    return bool(VID.match(v or ""))


def _netscape(txt: str) -> str:
    """Rebuild the cookie lines with real tabs: pasting into a variable editor often turns them into spaces, and yt-dlp then skips
    every line. Lines that are still not cookies are dropped, so yt-dlp never prints a secret value into the logs."""
    out = ["# Netscape HTTP Cookie File"]
    for line in txt.splitlines():
        line = line.strip("\r\n ")
        if not line or line.startswith("#") and not line.startswith("#HttpOnly_"):
            continue
        f = line.split("\t")
        if len(f) != 7:
            f = line.split(None, 6)
        if len(f) == 6:                                   # an empty value
            f.append("")
        if len(f) == 7 and f[1] in ("TRUE", "FALSE") and f[3] in ("TRUE", "FALSE") and (not f[4] or f[4].isdigit()):
            out.append("\t".join(f))
    return "\n".join(out) + "\n"


def _cookiefile() -> str:
    """The cookies as a file for yt-dlp (rewritten when the variable changes; yt-dlp may update it while it runs)."""
    global _cookie_file
    txt = _netscape(cookies_text())
    h = hashlib.sha1(txt.encode()).hexdigest()
    if _cookie_file and _cookie_file[0] == h and _cookie_file[1].exists():
        return str(_cookie_file[1])
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / "cookies.txt"
    p.write_text(txt)
    p.chmod(0o600)
    _cookie_file = (h, p)
    return str(p)


def _opts(**extra) -> dict:
    o = {"quiet": True, "no_warnings": True, "cookiefile": _cookiefile(), "socket_timeout": 15, "noplaylist": True, "retries": 1,
         "remote_components": ["ejs:github"]}          # the challenge solver YouTube needs now (ignored by older yt-dlp)
    try:
        from . import unified
        node = unified._node()
        if node:
            o["js_runtimes"] = {"node": {"path": node}}
    except Exception:  # noqa: BLE001
        pass
    o.update(extra)
    return o


def _mark(err: Exception | None) -> None:
    now = time.time()
    if err is None:
        _state.update(expired=False, error="", at=now, ok_at=now)
        return
    msg = str(err)
    _state.update(error=msg[:160], at=now, expired=any(w in msg.lower() for w in AUTH_WORDS))
    if _state["expired"]:
        log.warning("YT Music: YouTube refused the cookies (expired?): %s", msg[:160])


def _artist(e: dict) -> str:
    a = e.get("artists")
    if isinstance(a, list) and a:
        return ", ".join(str(x) for x in a[:3])
    return re.sub(r"\s*-\s*Topic$", "", str(e.get("channel") or e.get("uploader") or ""), flags=re.I).strip() or "Unknown"


def _song(e: dict) -> dict | None:
    vid = str(e.get("id") or "")
    if not valid(vid):
        return None
    try:
        dur = int(float(e.get("duration") or 0))
    except (TypeError, ValueError):
        dur = 0
    if e.get("is_live") or dur and (dur < 45 or dur > 1200):          # shorts and hour-long mixes are not songs
        return None
    fallback = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
    img = _album_art(e.get("thumbnails")) or f"https://i.ytimg.com/vi/{vid}/maxresdefault.jpg"      # the official square cover, not a frame of the video
    return {"id": "y:" + vid, "y": vid, "title": re.sub(r"\s+", " ", str(e.get("title") or "Unknown")).strip()[:100], "artist": _artist(e)[:100], "album": "",
            "duration": dur, "image": img, "imageFallback": fallback, "url": "y:" + vid, "hq": "y:" + vid, "via": "YT Music", "src": "ytmusic"}


def _album_art(thumbs) -> str:
    """YT Music's own square album art (lh3.googleusercontent.com/...=w544-h544), upscaled to 600px; "" when there is none."""
    best, area = "", 0
    for t in thumbs if isinstance(thumbs, list) else []:
        u = t.get("url") if isinstance(t, dict) else None
        if not isinstance(u, str) or not u.startswith("https://") or "googleusercontent.com" not in u and "ggpht.com" not in u:
            continue
        a = int(t.get("width") or 0) * int(t.get("height") or 0)
        if a >= area:
            best, area = u, a
    return re.sub(r"=w\d+-h\d+[^/]*$", "=w600-h600-l90-rj", best) if best else ""


_ytm: list = []


def _search_sync(q: str, n: int) -> list[dict]:
    """YouTube Music's own song search (ytmusicapi: artist + duration included). yt-dlp has no "ytmsearch" prefix, so it cannot do this."""
    if not _ytm:
        from ytmusicapi import YTMusic
        _ytm.append(YTMusic())
    out = []
    for r in _ytm[0].search(q, filter="songs", limit=n):
        vid = r.get("videoId")
        if not valid(vid):
            continue
        out.append(_song({"id": vid, "title": r.get("title"), "artists": [a.get("name") for a in (r.get("artists") or []) if a.get("name")],
                          "duration": r.get("duration_seconds") or 0, "thumbnails": r.get("thumbnails") or []}))
    return [x for x in out if x]


def _radio_sync(seed: str, q: str, n: int) -> list[dict]:
    """YT Music's own "radio" of a song = songs with the same vibe (any artist). The seed is a video id, or a text that is searched first."""
    if not _ytm:
        from ytmusicapi import YTMusic
        _ytm.append(YTMusic())
    yt = _ytm[0]
    vid = seed if valid(seed) else ""
    if not vid:
        for r in yt.search(q, filter="songs", limit=3):
            if valid(r.get("videoId")):
                vid = r["videoId"]
                break
    if not vid:
        return []
    out = []
    for r in (yt.get_watch_playlist(videoId=vid, radio=True, limit=n + 5).get("tracks") or []):
        v = r.get("videoId")
        if not valid(v) or v == vid:
            continue
        out.append(_song({"id": v, "title": r.get("title"), "artists": [a.get("name") for a in (r.get("artists") or []) if a.get("name")],
                          "duration": r.get("length_seconds") or _secs(r.get("length")), "thumbnails": r.get("thumbnail") or r.get("thumbnails") or []}))
    return [x for x in out if x]


def _secs(t) -> int:
    try:
        n = 0
        for part in str(t or "").split(":"):
            n = n * 60 + int(part)
        return n
    except ValueError:
        return 0


async def radio(seed: str, q: str, limit: int = 15) -> list[dict]:
    """Same-vibe songs from YT Music (never raises)."""
    if not enabled():
        return []
    key = f"radio|{seed}|{q.lower().strip()}|{limit}"
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 1800:
        return [dict(x) for x in hit[1]]
    try:
        rows = (await asyncio.wait_for(asyncio.to_thread(_radio_sync, seed, q, limit), 25))[:limit]
    except Exception as e:  # noqa: BLE001
        log.warning("yt music radio failed: %s: %s", type(e).__name__, str(e)[:140])
        return []
    _cache[key] = (time.time(), rows)
    return [dict(x) for x in rows]


async def search(q: str, limit: int = 12) -> list[dict]:
    """Songs of YouTube Music for a query. Never raises: a broken source just returns nothing (and marks the cookies as expired when that is why)."""
    if not enabled():
        return []
    key = f"{q.lower().strip()}|{limit}"
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 1800:
        return [dict(x) for x in hit[1]]
    try:
        rows = await asyncio.wait_for(asyncio.to_thread(_search_sync, q, limit + 6), 25)
        _mark(None)
    except Exception as e:  # noqa: BLE001
        _mark(e)
        log.warning("yt music search failed: %s: %s", type(e).__name__, str(e)[:140])
        return []
    rows = rows[:limit]
    if len(_cache) > 300:
        _cache.clear()
    _cache[key] = (time.time(), rows)
    return [dict(x) for x in rows]


async def search_page(q: str, page: int = 1, limit: int = 5) -> list[dict]:
    """Five songs per page from one cached YouTube Music search; the pool is fetched once."""
    page = max(1, int(page))
    rows = await search(q, 30)
    start = (page - 1) * max(1, limit)
    return rows[start:start + max(1, limit)]


def _path(vid: str) -> Path | None:
    for p in CACHE.glob(vid + ".*"):
        if p.suffix not in (".part", ".ytdl") and p.stat().st_size > 20_000:
            return p
    return None


def _trim() -> None:
    files = sorted((p for p in CACHE.glob("*.*") if p.suffix not in (".part", ".ytdl", ".txt")), key=lambda p: p.stat().st_mtime)
    while len(files) > MAX_FILES:
        files.pop(0).unlink(missing_ok=True)


def _download_sync(vid: str) -> None:
    from yt_dlp import YoutubeDL
    with YoutubeDL(_opts(format="bestaudio/best", format_sort=["abr"], outtmpl=str(CACHE / "%(id)s.%(ext)s"), noprogress=True)) as ydl:
        ydl.download([f"https://music.youtube.com/watch?v={vid}"])


async def audio_file(vid: str) -> Path:
    """The song's audio as a cached file (downloaded on first play, ~10 s). RuntimeError = cannot be played."""
    if not valid(vid) or not enabled():
        raise RuntimeError("unavailable")
    CACHE.mkdir(parents=True, exist_ok=True)
    p = _path(vid)
    if p:
        p.touch()
        return p
    if time.time() - _bad.get(vid, 0) < 60:
        raise RuntimeError("recently failed")
    async with _locks.setdefault(vid, asyncio.Lock()):
        p = _path(vid)
        if p:
            return p
        try:
            await asyncio.wait_for(asyncio.to_thread(_download_sync, vid), 120)
            p = _path(vid)
            if not p:
                raise RuntimeError("no file")
            _mark(None)
            _trim()
            return p
        except asyncio.CancelledError:
            raise
        except BaseException as e:  # noqa: BLE001
            _bad[vid] = time.time()
            _mark(e if isinstance(e, Exception) else RuntimeError(str(e)))
            log.warning("yt music audio %s failed: %s: %s", vid, type(e).__name__, str(e)[:160])
            raise RuntimeError("unavailable")
        finally:
            _locks.pop(vid, None)


_health: tuple[float, dict] = (0.0, {})


async def health() -> dict:
    """For the bot's /livetest. Cached for 5 minutes; a real search is the test."""
    global _health
    if not enabled():
        return {"enabled": False}
    if time.time() - _health[0] < 300 and _health[1]:
        return _health[1]
    _cache.pop("arijit singh|3", None)
    rows = await search("arijit singh", 3)
    d = {"enabled": True, "ok": bool(rows), "count": len(rows), "expired": bool(_state["expired"]) and not rows, "error": "" if rows else _state["error"]}
    _health = (time.time(), d)
    return d
