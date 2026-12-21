"""YouTube songs for the Listen tab / Bedroom: SEARCH only (ytmusicapi = YouTube Music's own search, no key, no login).
Playing happens in each phone with YouTube's embedded player (web/js/engine.js), from the phone's own IP - so the server never downloads
anything and YouTube's "confirm you're not a bot" check never applies. A YouTube song has url "yt:<videoId>"."""
from __future__ import annotations

import asyncio
import logging
import os
import re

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
