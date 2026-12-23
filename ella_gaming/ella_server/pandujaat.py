"""Pandujaat (PenduJatt) catalogue source for the Listen tab.

Search is public (search.php?q=...); each song page exposes a direct 320 kbps MP3
on the PenduJatt CDN. Album pages list every track, so search results also offer
the album/playlist cards. Audio is cached and served by this server. Songs are
tagged "Apple Music" in the UI.
"""
from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, unquote, urlencode, urljoin, urlparse

from .catalogue import http_get

log = logging.getLogger("ella.pandujaat")

BASE = (os.getenv("ELLA_PENDUJATT_URL") or "https://pendujatt.com.se").strip().rstrip("/")
UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"
_cache: dict[str, tuple[float, list[dict]]] = {}
_links: dict[str, tuple[float, str]] = {}
_bad: dict[str, float] = {}
_ANCHOR = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.S | re.I)
_IMG = re.compile(r"<img\b[^>]*\bsrc=\"([^\"]+)\"", re.I)
_TITLE = re.compile(r'class="[^"]*\bpj-chart-t\b[^"]*"[^>]*>(.*?)</span>', re.S | re.I)
_ARTIST = re.compile(r'class="[^"]*\bpj-chart-a\b[^"]*"[^>]*>(.*?)</span>', re.S | re.I)
_DL = re.compile(r'href="([^"]*?/load/(320|128|96)/[^"]+?\.mp3)"', re.I)
_STREAM = re.compile(r'data-src="([^"]+?\.mp3)"', re.I)
_HERO_COVER = re.compile(r'<img[^>]*class="[^"]*\bpj-hero-cover\b[^"]*"[^>]*\bsrc="([^"]+)"', re.S | re.I)
_CRUMB = re.compile(r'<span[^>]*class="[^"]*\bpj-crumb-current\b[^"]*"[^>]*>(.*?)</span>', re.S | re.I)
_SUB = re.compile(r'<p[^>]*class="[^"]*\bpj-hero-sub\b[^"]*"[^>]*>\s*by\s*<a[^>]*>(.*?)</a>', re.S | re.I)
_BADGE = re.compile(r'<span[^>]*class="[^"]*\bpj-hero-badge\b[^"]*"[^>]*>(.*?)</span>', re.S | re.I)
_TRACKS = re.compile(r'(\d+)\s*Tracks?', re.I)
_NON_OFFICIAL = re.compile(r"\b(remix|re-?mix|mix|cover|lo-?fi|slowed|reverb|mashup|medley|instrumental|karaoke|8d|bass ?boosted|trap|dj|edit|nightcore|sped ?up|jhankar)\b", re.I)
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,140}$", re.I)
CACHE = Path(tempfile.gettempdir()) / "ella-pandujaat"
MAX_FILES = 30
_locks: dict[str, asyncio.Lock] = {}


def valid_slug(slug: str) -> bool:
    return bool(_SLUG.fullmatch((slug or "").strip()))


def enabled() -> bool:
    return os.getenv("ELLA_PENDUJATT_ENABLED", "1").strip() != "0"


def _text(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", value or "")).strip()


def _headers() -> dict:
    return {"Accept": "text/html,application/xhtml+xml", "User-Agent": UA}


def _absolute(url: str) -> str:
    return urljoin(BASE + "/", html.unescape(url or "").strip())


def album(href: str, block: str) -> dict | None:
    path = urlparse(html.unescape(href or "")).path
    if "/album/" not in path:
        return None
    slug = unquote(path.split("/album/", 1)[1]).strip("/")
    if not valid_slug(slug):
        return None
    title = _TITLE.search(block)
    if not title:
        return None
    artist = _ARTIST.search(block)
    img = _IMG.search(block)
    return {"id": slug, "kind": "palbum", "title": _text(title.group(1))[:100],
            "subtitle": _text(artist.group(1))[:100] if artist else "",
            "track": _text(title.group(1))[:100],
            "image": _absolute(img.group(1)) if img else "", "via": "Apple Music"}


def track(href: str, block: str) -> dict | None:
    path = urlparse(html.unescape(href or "")).path
    if "/song/" not in path:
        return None
    slug = unquote(path.split("/song/", 1)[1]).strip("/")
    if not valid_slug(slug):
        return None
    title = _TITLE.search(block)
    if not title:
        return None
    artist = _ARTIST.search(block)
    img = _IMG.search(block)
    return {"id": ("p:" + slug)[:48], "p": slug, "title": _text(title.group(1))[:100],
            "artist": _text(artist.group(1))[:100] if artist else "", "album": "", "duration": 0,
            "image": _absolute(img.group(1)) if img else "", "url": "", "hq": "",
            "src": "pandujaat", "via": "Apple Music"}


async def search(query: str = "", limit: int = 20) -> list[dict]:
    q = (query or "").strip()
    if not enabled() or len(q) < 2 or _bad.get("search", 0) > time.time():
        return []
    key = "p|" + q.lower()
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1][:limit]
    url = BASE + "/search.php?" + urlencode({"q": q})
    try:
        status, _h, body = await asyncio.to_thread(http_get, url, _headers(), 12, 2 * 1024 * 1024)
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        page = body.decode("utf-8", "replace")
        rows, seen = [], set()
        for m in _ANCHOR.finditer(page):
            attrs = m.group(1)
            if "pj-chart-row" not in attrs:
                continue
            href = re.search(r'href="([^"]+)"', attrs, re.I)
            row = track(href.group(1), m.group(2)) if href else None
            if row and row["p"] not in seen:
                seen.add(row["p"])
                rows.append(row)
                if len(rows) >= max(1, min(limit, 30)):
                    break
        _cache[key] = (time.time(), rows)
        if len(_cache) > 300:
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:100]:
                _cache.pop(k, None)
        return rows
    except Exception as e:  # noqa: BLE001
        _bad["search"] = time.time() + 60
        log.warning("pandujaat search failed: %s", e)
        return []


async def album_info(slug: str) -> dict:
    slug = (slug or "").strip().strip("/")
    if not valid_slug(slug) or not enabled():
        return {}
    key = "ai|" + slug
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    url = BASE + "/album/" + quote(slug, safe="-._~")
    try:
        status, _h, body = await asyncio.to_thread(http_get, url, _headers(), 12, 3 * 1024 * 1024)
        if status != 200:
            return {}
        page = body.decode("utf-8", "replace")
        title = _CRUMB.search(page)
        artist = _SUB.search(page)
        cover = _HERO_COVER.search(page)
        badge = _BADGE.search(page)
        tracks = _TRACKS.search(_text(badge.group(1))) if badge else None
        out = {"title": _text(title.group(1))[:100] if title else "", "subtitle": _text(artist.group(1))[:100] if artist else "",
               "image": _absolute(cover.group(1)) if cover else "", "tracks": int(tracks.group(1)) if tracks else 0}
        _cache[key] = (time.time(), out)
        return out
    except Exception as e:  # noqa: BLE001
        log.warning("pandujaat album info failed for %s: %s", slug, e)
        return {}


async def search_albums(query: str = "", limit: int = 20) -> list[dict]:
    q = (query or "").strip()
    if not enabled() or len(q) < 2 or _bad.get("albums", 0) > time.time():
        return []
    key = "a|" + q.lower()
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1][:limit]
    url = BASE + "/search.php?" + urlencode({"q": q})
    try:
        status, _h, body = await asyncio.to_thread(http_get, url, _headers(), 12, 2 * 1024 * 1024)
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        page = body.decode("utf-8", "replace")
        rows, seen = [], set()
        for m in _ANCHOR.finditer(page):
            attrs = m.group(1)
            if "pj-chart-row" not in attrs:
                continue
            href = re.search(r'href="([^"]+)"', attrs, re.I)
            row = album(href.group(1), m.group(2)) if href else None
            if row and row["id"] not in seen:
                seen.add(row["id"])
                rows.append(row)
                if len(rows) >= max(1, min(limit, 40)):
                    break
        rows = rows[:max(1, min(limit, 40))]
        async def enrich(row):
            info = await album_info(row["id"])
            if info:
                row.update({k: info[k] for k in ("title", "subtitle", "image") if info.get(k)})
                row["tracks"] = info.get("tracks", 0)
            return row
        await asyncio.gather(*(enrich(r) for r in rows), return_exceptions=True)

        def relevance(row):
            track = str(row.get("track") or row.get("title") or "").lower()
            words = [w for w in re.split(r"\W+", q.lower()) if w]
            score = sum(1 for w in words if w in track)
            if q.lower() in track:
                score += 3
            if track.startswith(q.lower()):
                score += 2
            return score

        rows.sort(key=lambda r: (1 if _NON_OFFICIAL.search(str(r.get("track") or "")) else 0,
                                 -relevance(r), -(r.get("tracks") or 0), r.get("title") or ""))
        _cache[key] = (time.time(), rows)
        return rows
    except Exception as e:  # noqa: BLE001
        _bad["albums"] = time.time() + 60
        log.warning("pandujaat album search failed: %s", e)
        return []


def _matches(title: str, query: str) -> bool:
    words = [w for w in re.split(r"\W+", (query or "").lower()) if w]
    text = (title or "").lower()
    return bool(words) and all(w in text for w in words)


async def search_deep(query: str, limit: int = 20) -> list[dict]:
    """Direct search first; when it misses a song that only lives inside an album/playlist, open matching album rows and pull that track out."""
    rows = await search(query, limit)
    if any(_matches(r.get("title", ""), query) for r in rows):
        return rows
    albums = await search_albums(query, min(10, max(4, limit)))
    candidates = [a for a in albums if _matches(a.get("track", ""), query)][:4]
    if not candidates:
        return rows
    found: list[dict] = []
    seen = {r.get("p") for r in rows if r.get("p")}

    async def pull(a: dict) -> None:
        try:
            data = await album_songs(a["id"])
        except Exception:  # noqa: BLE001
            return
        for song in data.get("songs") or []:
            if song.get("p") in seen or not _matches(song.get("title", ""), query):
                continue
            seen.add(song.get("p"))
            song["album"] = data.get("title") or a.get("title") or ""
            found.append(song)

    await asyncio.gather(*(pull(a) for a in candidates), return_exceptions=True)
    return rows + found


async def album_songs(slug: str) -> dict:
    slug = (slug or "").strip().strip("/")
    if not valid_slug(slug) or not enabled():
        raise RuntimeError("unavailable")
    key = "al|" + slug
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    url = BASE + "/album/" + quote(slug, safe="-._~")
    try:
        status, _h, body = await asyncio.to_thread(http_get, url, _headers(), 15, 3 * 1024 * 1024)
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        page = body.decode("utf-8", "replace")
        title = _CRUMB.search(page)
        artist = _SUB.search(page)
        cover = _HERO_COVER.search(page)
        title = _text(title.group(1))[:100] if title else "Album"
        image = _absolute(cover.group(1)) if cover else ""
        songs, seen = [], set()
        for m in _ANCHOR.finditer(page):
            attrs = m.group(1)
            if "pj-track-link" not in attrs and "pj-chart-row" not in attrs:
                continue
            href = re.search(r'href="([^"]+)"', attrs, re.I)
            row = track(href.group(1), m.group(2)) if href else None
            if row and row["p"] not in seen:
                seen.add(row["p"])
                row["album"] = title
                row["image"] = row["image"] or image
                songs.append(row)
        if not songs:
            raise RuntimeError("no tracks")
        out = {"title": title, "subtitle": _text(artist.group(1))[:100] if artist else "", "image": image, "songs": songs[:200]}
        _cache[key] = (time.time(), out)
        return out
    except Exception as e:  # noqa: BLE001
        log.warning("pandujaat album failed for %s: %s", slug, e)
        raise RuntimeError("unavailable") from e


async def audio_link(slug: str) -> str:
    """Best available direct MP3 (320 first) from a PenduJatt song page."""
    slug = (slug or "").strip().strip("/")
    if not valid_slug(slug) or not enabled():
        raise RuntimeError("unavailable")
    hit = _links.get(slug)
    if hit and time.time() - hit[0] < 1500:
        return hit[1]
    url = BASE + "/song/" + quote(slug, safe="-._~")
    try:
        status, _h, body = await asyncio.to_thread(http_get, url, _headers(), 12, 2 * 1024 * 1024)
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        page = body.decode("utf-8", "replace")
        links = []
        for m in _DL.finditer(page):
            link = html.unescape(m.group(1))
            host = (urlparse(link).hostname or "").lower()
            if host.endswith("pendujatt.com.se"):
                links.append((int(m.group(2)), link))
        if not links:
            m = _STREAM.search(page)
            if m:
                link = html.unescape(m.group(1))
                if (urlparse(link).hostname or "").lower().endswith("pendujatt.com.se"):
                    links.append((128, link))
        if not links:
            raise RuntimeError("no audio link")
        link = max(links, key=lambda x: x[0])[1]
        _links[slug] = (time.time(), link)
        return link
    except Exception as e:  # noqa: BLE001
        log.warning("pandujaat audio failed for %s: %s", slug, e)
        raise RuntimeError("unavailable") from e


def _path(slug: str) -> Path | None:
    import hashlib
    h = hashlib.sha1(slug.encode()).hexdigest()[:20]
    for p in CACHE.glob(h + ".*"):
        if p.suffix != ".part" and p.stat().st_size > 20_000:
            return p
    return None


def _trim() -> None:
    files = sorted((p for p in CACHE.glob("*.*") if p.suffix != ".part"), key=lambda p: p.stat().st_mtime)
    while len(files) > MAX_FILES:
        files.pop(0).unlink(missing_ok=True)


async def audio_file(slug: str) -> Path:
    """Cached MP3 (downloaded from PenduJatt's 320/128 link). Serving it ourselves avoids the CDN's attachment header and hotlink checks."""
    slug = (slug or "").strip().strip("/")
    if not valid_slug(slug) or not enabled():
        raise RuntimeError("unavailable")
    CACHE.mkdir(parents=True, exist_ok=True)
    p = _path(slug)
    if p:
        p.touch()
        return p
    async with _locks.setdefault(slug, asyncio.Lock()):
        p = _path(slug)
        if p:
            return p
        try:
            link = await audio_link(slug)
            status, headers, body = await asyncio.to_thread(http_get, link, _headers(), 45, 20 * 1024 * 1024)
            if status != 200 or len(body) < 20_000:
                raise RuntimeError(f"HTTP {status} / {len(body)} bytes")
            if "audio" not in (headers.get("content-type") or "").lower():
                raise RuntimeError("not audio")
            import hashlib
            out = CACHE / (hashlib.sha1(slug.encode()).hexdigest()[:20] + ".mp3")
            tmp = out.with_suffix(".part")
            tmp.write_bytes(body)
            tmp.replace(out)
            _trim()
            return out
        except Exception as e:  # noqa: BLE001
            log.warning("pandujaat audio file failed for %s: %s", slug, e)
            raise RuntimeError("unavailable") from e
        finally:
            _locks.pop(slug, None)
