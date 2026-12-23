"""Monochrome (monochrome.st) catalogue source for the Listen tab.

Its search/catalogue API is public: https://conductor.monochrome.st/catalog/search?q=...
The /v2/play API is not public: it answers 401 SESSION_REQUIRED until a signed-in
Monochrome session is supplied. Put that session in ELLA_MONOCHROME_TOKEN (Bearer)
or ELLA_MONOCHROME_COOKIE (raw Cookie header); without it the source is skipped.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import time
from urllib.parse import quote, urlencode

from .catalogue import http_get

log = logging.getLogger("ella.monochrome")

CATALOG = "https://conductor.monochrome.st/catalog"
PLAY = "https://conductor.monochrome.st/v2/play"
UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"
TOKEN = os.getenv("ELLA_MONOCHROME_TOKEN", "").strip()
COOKIE = os.getenv("ELLA_MONOCHROME_COOKIE", "").strip()
_cache: dict[str, tuple[float, list[dict]]] = {}
_links: dict[str, tuple[float, str]] = {}


def enabled() -> bool:
    return os.getenv("ELLA_MONOCHROME_ENABLED", "1").strip() != "0" and bool(TOKEN or COOKIE)


def configured() -> bool:
    return bool(TOKEN or COOKIE)


def _headers() -> dict:
    h = {"Accept": "application/json", "User-Agent": UA}
    if TOKEN:
        h["Authorization"] = f"Bearer {TOKEN}"
    elif COOKIE:
        h["Cookie"] = COOKIE
    return h


def _clean(v, n=120) -> str:
    return html.unescape(str(v or "")).strip()[:n]


def _artists(r: dict) -> str:
    names = r.get("artistNames")
    if isinstance(names, list):
        names = [str(x) for x in names if x]
    else:
        names = [x.get("displayName") or x.get("name") for x in (r.get("artists") or []) if isinstance(x, dict)]
    return _clean(", ".join(x for x in names if x)) or "Unknown"


def _seconds(v) -> int:
    try:
        n = float(v or 0)
    except (TypeError, ValueError):
        return 0
    return round(n / 1000) if n > 1000 else round(n)


def track(r: dict) -> dict | None:
    if not isinstance(r, dict) or r.get("playable") is False:
        return None
    mid = str(r.get("trackId") or r.get("id") or "").strip()
    title = _clean(r.get("title") or r.get("name"))
    if not mid or not title:
        return None
    return {"id": ("mc-" + mid)[:48], "title": title, "artist": _artists(r),
            "album": _clean(r.get("albumTitle") or (r.get("releaseTitle") if isinstance(r.get("releaseTitle"), str) else ""), 80),
            "duration": _seconds(r.get("duration")), "image": str(r.get("artwork") or ""),
            "url": "", "hq": "", "src": "monochrome", "via": "Apple Music", "m": mid}


async def search(query: str = "", limit: int = 20) -> list[dict]:
    """Monochrome's catalogue search. Empty unless a session is configured for playback."""
    if not enabled() or len((query or "").strip()) < 2:
        return []
    query = query.strip()
    key = "mc|" + query.lower()
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1][:limit]
    url = f"{CATALOG}/search?{urlencode({'q': query})}"
    try:
        status, _h, body = await asyncio.to_thread(http_get, url, _headers(), 12, 2 * 1024 * 1024)
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        data = json.loads(body.decode("utf-8", "replace"))
        rows = [x for x in (track(r) for r in (data.get("tracks") or [])) if x]
        rows = rows[:max(1, min(limit, 50))]
        _cache[key] = (time.time(), rows)
        if len(_cache) > 300:
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:100]:
                _cache.pop(k, None)
        return rows
    except Exception as e:  # noqa: BLE001
        log.warning("monochrome search failed: %s", e)
        return []


async def audio_link(mid: str) -> str:
    """Resolve a Monochrome track id to its direct HTTPS audio link (requires the configured session)."""
    mid = (mid or "").strip()
    if not mid or not enabled():
        raise RuntimeError("monochrome session not configured")
    hit = _links.get(mid)
    if hit and time.time() - hit[0] < 1500:
        return hit[1]
    for q in ("lossless", "high"):
        try:
            url = f"{PLAY}/{quote(mid, safe='')}?{urlencode({'q': q})}"
            status, _h, body = await asyncio.to_thread(http_get, url, _headers(), 20, 512 * 1024)
            if status != 200:
                continue
            data = json.loads(body.decode("utf-8", "replace"))
            link = str(data.get("url") or "")
            if link.startswith("https://"):
                _links[mid] = (time.time(), link)
                return link
        except Exception as e:  # noqa: BLE001
            log.warning("monochrome play %s failed: %s", q, e)
    raise RuntimeError("monochrome could not resolve audio")
