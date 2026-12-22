"""Second song source: our own Unified Music API (ella_gaming/unified_api/; by default it runs inside the mini-app container).

UNIFIED_API=https://<that service>.up.railway.app  (comma separated list = fail-over). Nothing is called until the user taps "More songs".
Songs carry u = "<source>:<id>" and via = the site the song came from (shown as a badge in the app). The audio always goes through OUR server
(/api/u/audio) only RESOLVES the link and redirects to the site's CDN (like JioSaavn songs, no audio passes through our server). UNIFIED_PROXY=1 switches to downloading + caching the file here instead."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import time
from pathlib import Path

log = logging.getLogger("ella.unified")
SOURCES = {"jiosaavn": "JioSaavn", "gaana": "Gaana", "pagalworld": "PagalWorld", "apple": "Apple", "spotify": "Spotify", "wynk": "Wynk"}
KEY = re.compile(r"^(" + "|".join(SOURCES) + r"):([\w\-.~%:/+]{1,160})$")
CACHE = Path(os.getenv("UNIFIED_CACHE_DIR", "/tmp/ella-u"))
MAX_FILES, MAX_BYTES = 60, 60 * 1024 * 1024
_cache: dict[str, tuple[float, list]] = {}
_locks: dict[str, asyncio.Lock] = {}
_bad: dict[str, float] = {}
_down: dict[str, float] = {}


# Without UNIFIED_API the API runs inside this container: unified_api/server.js on a local port, started on the first "More songs" tap (node comes with Playwright).
APP_DIR = Path(__file__).resolve().parent.parent / "unified_api"
SIDECAR = "http://127.0.0.1:18787"
_proc = None


def _node() -> str | None:
    import shutil
    n = shutil.which("node")
    if n:
        return n
    try:
        import playwright
        p = Path(playwright.__file__).parent / "driver" / "node"
        return str(p) if p.exists() else None
    except Exception:  # noqa: BLE001
        return None


def _sidecar_possible() -> bool:
    return (APP_DIR / "server.js").exists() and os.getenv("UNIFIED_SIDECAR", "1") != "0" and bool(_node())


async def _ensure_sidecar() -> None:
    global _proc
    if _proc is not None and _proc.poll() is None:
        return
    import subprocess
    env = {**os.environ, "PORT": "18787", "NODE_OPTIONS": "--max-old-space-size=96"}
    _proc = subprocess.Popen([_node(), "server.js"], cwd=str(APP_DIR), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log.warning("unified API started inside this container (pid %s)", _proc.pid)
    import httpx
    for _ in range(20):
        await asyncio.sleep(0.25)
        try:
            async with httpx.AsyncClient(timeout=1) as c:
                if (await c.get(SIDECAR + "/health")).status_code == 200:
                    return
        except Exception:  # noqa: BLE001
            pass


def stop_sidecar() -> None:
    if _proc is not None and _proc.poll() is None:
        _proc.terminate()


def apis() -> list[str]:
    raw = (os.getenv("UNIFIED_API") or "").strip().strip("\"'").lstrip("=")
    out = [a.strip().rstrip("/") for a in re.split(r"[,\s]+", raw) if a.strip().startswith("http")]
    return out or ([SIDECAR] if _sidecar_possible() else [])


def enabled() -> bool:
    return bool(apis())


def valid(u: str) -> bool:
    return bool(KEY.match(u or ""))


async def _get(path: str, params: dict, timeout: float):
    import httpx
    last = "no host"
    for base in sorted(apis(), key=lambda b: _down.get(b, 0)):
        if _down.get(base, 0) > time.time():
            continue
        try:
            if base == SIDECAR:
                await _ensure_sidecar()
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as c:
                r = await c.get(base + path, params=params, headers={"User-Agent": "Ella/1.0"})
            if r.status_code >= 500 or r.status_code in (401, 402, 403, 429):
                raise RuntimeError(f"HTTP {r.status_code}")
            return r
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {str(e)[:80]}"
            _down[base] = time.time() + 120
            log.warning("unified %s failed: %s", base, last)
    raise RuntimeError(last)


def _to_song(r: dict) -> dict | None:
    src, sid = str(r.get("source") or ""), str(r.get("sourceId") or "")
    u = f"{src}:{sid}"
    if not valid(u) or r.get("isPreview"):
        return None
    try:
        dur = int(float(r.get("duration") or 0))
    except (TypeError, ValueError):
        dur = 0
    if dur > 1200:
        return None
    art = str(r.get("artwork") or "").replace("http://", "https://", 1)
    return {"id": "u:" + u, "u": u, "title": str(r.get("title") or "Unknown")[:100], "artist": str(r.get("artist") or ", ".join(r.get("artists") or []))[:100],
            "album": str(r.get("album") or "")[:80], "duration": dur, "image": art if art.startswith("https://") else "", "url": "u:" + u, "hq": "u:" + u,
            "src": "unified", "via": SOURCES[src]}


async def search(q: str, limit: int = 12) -> list[dict]:
    if not enabled():
        return []
    key = re.sub(r"\s+", " ", q.lower().strip())
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 1800:
        return hit[1][:limit]
    try:
        r = await _get("/search", {"q": q, "source": "all", "limit": 15}, 30)
        rows = r.json().get("songs") or []
    except Exception as e:  # noqa: BLE001
        log.warning("unified search failed: %s", str(e)[:120])
        return []
    out, seen = [], set()
    for x in rows:
        s = _to_song(x) if isinstance(x, dict) else None
        k = s and re.sub(r"\W+", "", s["title"].lower()) + "|" + re.sub(r"\W+", "", s["artist"].lower().split(",")[0])
        if s and k not in seen:
            seen.add(k)
            out.append(s)
    log.warning("unified search %r -> %d songs", q[:40], len(out))
    if len(_cache) > 300:
        _cache.clear()
    _cache[key] = (time.time(), out)
    return out[:limit]


def _path(u: str) -> Path | None:
    h = hashlib.sha1(u.encode()).hexdigest()[:20]
    for p in CACHE.glob(h + ".*"):
        if p.suffix != ".part" and p.stat().st_size > 20_000:
            return p
    return None


def _trim() -> None:
    files = sorted((p for p in CACHE.glob("*.*") if p.suffix != ".part"), key=lambda p: p.stat().st_mtime)
    while len(files) > MAX_FILES:
        files.pop(0).unlink(missing_ok=True)


_links: dict[str, tuple[float, str]] = {}


async def audio_link(u: str) -> str:
    """The direct HTTPS link of the full-length audio (what the API's /stream gives). Only this tiny lookup runs here: the player then loads the
    file straight from the site's CDN, exactly like JioSaavn songs, so no audio bytes pass through our server (no bandwidth, disk or CPU cost)."""
    if not valid(u) or not enabled():
        raise RuntimeError("unavailable")
    hit = _links.get(u)
    if hit and time.time() - hit[0] < 1500:
        return hit[1]
    if time.time() - _bad.get(u, 0) < 60:
        raise RuntimeError("recently failed")
    src, sid = u.split(":", 1)
    for q in ("320", "160"):
        try:
            r = await _get("/stream", {"source": src, "id": sid, "quality": q}, 30)
            link = str((r.json().get("audio") or {}).get("url") or "")
            if link.startswith("https://"):
                if len(_links) > 500:
                    _links.clear()
                _links[u] = (time.time(), link)
                return link
        except Exception:  # noqa: BLE001
            continue
    _bad[u] = time.time()
    raise RuntimeError("no full-length audio")


async def _fetch(u: str) -> Path:
    import httpx
    link = await audio_link(u)
    ext = ".m4a" if (".mp4" in link or ".m4a" in link) else ".mp3"
    h = hashlib.sha1(u.encode()).hexdigest()[:20]
    out, tmp, n = CACHE / (h + ext), CACHE / (h + ext + ".part"), 0
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
        async with c.stream("GET", link, headers={"User-Agent": "Mozilla/5.0 Ella/1.0"}) as s:
            s.raise_for_status()
            with tmp.open("wb") as f:
                async for chunk in s.aiter_bytes(65536):
                    n += len(chunk)
                    if n > MAX_BYTES:
                        raise RuntimeError("too big")
                    f.write(chunk)
    tmp.replace(out)
    return out


async def audio_file(u: str) -> Path:
    """Cached audio file of a song (downloaded first if needed). RuntimeError = cannot be streamed."""
    if not valid(u) or not enabled():
        raise RuntimeError("unavailable")
    CACHE.mkdir(parents=True, exist_ok=True)
    p = _path(u)
    if p:
        p.touch()
        return p
    if time.time() - _bad.get(u, 0) < 60:
        raise RuntimeError("recently failed")
    async with _locks.setdefault(u, asyncio.Lock()):
        p = _path(u)
        if p:
            return p
        try:
            p = await asyncio.wait_for(_fetch(u), 90)
            if p.stat().st_size < 20_000:
                p.unlink(missing_ok=True)
                raise RuntimeError("empty file")
            log.warning("unified audio %s ok (%d KB)", u, p.stat().st_size // 1024)
            _trim()
            return p
        except asyncio.CancelledError:
            raise
        except BaseException as e:  # noqa: BLE001
            _bad[u] = time.time()
            log.warning("unified audio %s failed: %s: %s", u, type(e).__name__, str(e)[:160])
            raise RuntimeError("unavailable")
        finally:
            _locks.pop(u, None)


_health: tuple[float, dict] = (0.0, {})


async def health() -> dict:
    """Per-source state for the bot's /livetest (one real search, remembered for 5 minutes so it cannot be used to hammer the sources)."""
    global _health
    if time.time() - _health[0] < 300 and _health[1]:
        return _health[1]
    if not enabled():
        res = {"enabled": False, "sources": []}
    else:
        try:
            r = await _get("/search", {"q": "kesariya", "source": "all", "limit": 5}, 45)
            res = {"enabled": True, "inside": not (os.getenv("UNIFIED_API") or "").strip(), "sources": [
                {"source": x.get("source"), "ok": bool(x.get("ok")), "count": int(x.get("count") or 0)} for x in (r.json().get("sources") or []) if isinstance(x, dict)]}
        except Exception as e:  # noqa: BLE001
            res = {"enabled": True, "sources": [], "error": f"{type(e).__name__}: {str(e)[:60]}"}
    _health = (time.time(), res)
    return res


def bot_key() -> str:
    """Shared secret between the bot and this server, derived from the bot token both already have (no new variable)."""
    import hmac
    tok = (os.getenv("ELLA_BOT_TOKEN") or "").strip()
    return hmac.new(tok.encode(), b"unified-api-for-bot", hashlib.sha256).hexdigest()[:40] if tok else ""


# ------------------------------------------------------------------ mixing into the normal lists
_tasks: dict[str, "asyncio.Task"] = {}
_direct: dict[str, tuple[float, bool]] = {}
OWN_AUDIO = ("jiosaavn", "pagalworld")          # these sites have the full file themselves; the others are only a catalogue matched to one of them


def dkey(title: str, artist: str) -> str:
    return re.sub(r"\W+", "", (title or "").lower()) + "|" + re.sub(r"\W+", "", (artist or "").lower().split(",")[0])


async def search_wait(q: str, wait: float = 14.0) -> list[dict]:
    """The unified search, but never longer than `wait` seconds for the caller: a slow search carries on in the background and is cached for the next time."""
    if not enabled():
        return []
    key = re.sub(r"\s+", " ", q.lower().strip())
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 1800:
        return hit[1]
    t = _tasks.get(key)
    if t is None or t.done():
        t = _tasks[key] = asyncio.ensure_future(search(q, 40))
        t.add_done_callback(lambda _t, k=key: _tasks.pop(k, None))
    try:
        return await asyncio.wait_for(asyncio.shield(t), wait)
    except Exception:  # noqa: BLE001
        return []


async def playable_only(songs: list[dict], limit: int = 8) -> list[dict]:
    """Catalogue-only songs (Gaana, Apple, Spotify, Wynk) play only when the API finds the full file on JioSaavn / PagalWorld. Those are checked here, so the list
    never shows a song that then says 'can't play'. Songs of JioSaavn / PagalWorld themselves have the file and are kept as they are."""
    own = [x for x in songs if x["u"].split(":", 1)[0] in OWN_AUDIO]
    meta = [x for x in songs if x["u"].split(":", 1)[0] not in OWN_AUDIO][:limit]

    async def ok(x):
        try:
            await asyncio.wait_for(audio_link(x["u"]), 10)
            return True
        except Exception:  # noqa: BLE001
            return False
    flags = await asyncio.gather(*(ok(x) for x in meta)) if meta else []
    good = {x["u"] for x, f in zip(meta, flags) if f}
    return [x for x in songs if x["u"] in good or x in own]


async def mix(q: str, saavn: list[dict], limit: int = 20) -> list[dict]:
    """The unified API's songs that are NOT already in the JioSaavn list and that really play."""
    uni = await search_wait(q)
    have = {dkey(x.get("title"), x.get("artist")) for x in saavn}
    fresh = [x for x in uni if dkey(x["title"], x["artist"]) not in have]
    return (await playable_only(fresh))[:limit]


async def direct_ok(link: str, origin: str) -> bool:
    """Can a browser play this link straight from its site? (some sites refuse other sites' players). Remembered for 30 minutes per host."""
    import httpx
    from urllib.parse import urlparse
    host = urlparse(link).hostname or ""
    hit = _direct.get(host)
    if hit and time.time() - hit[0] < 1800:
        return hit[1]
    ok = False
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=True) as c:
            r = await c.get(link, headers={"Range": "bytes=0-1", "Referer": origin + "/", "Origin": origin, "User-Agent": "Mozilla/5.0"})
        ctype = r.headers.get("content-type", "").lower()
        ok = r.status_code in (200, 206) and (ctype.startswith("audio/") or "octet-stream" in ctype or "mpeg" in ctype or "mp4" in ctype)
    except Exception:  # noqa: BLE001
        ok = False
    _direct[host] = (time.time(), ok)
    log.warning("unified: %s plays directly in the player: %s", host, ok)
    return ok
