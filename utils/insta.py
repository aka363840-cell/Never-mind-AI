"""Pure helpers for /dl (/insta): find a public post/video link in free text and say which site it is from."""
from __future__ import annotations

import re

_SITES: list[tuple[str, re.Pattern]] = [
    ("instagram", re.compile(r"https?://(?:www\.)?(?:instagram\.com|instagr\.am)/(?:[A-Za-z0-9_.]+/)?(?:(?:reel|reels|p|tv)/|share/(?:(?:reel|p|r|v)/)?)[A-Za-z0-9_-]+[^\s]*", re.I)),
    ("youtube", re.compile(r"https?://(?:(?:www|m|music)\.)?(?:youtube\.com/(?:watch\?[^\s]*v=|shorts/|live/|embed/)|youtu\.be/)[A-Za-z0-9_-]+[^\s]*", re.I)),
    ("facebook", re.compile(r"https?://(?:(?:www|m|web|mbasic)\.)?(?:facebook\.com|fb\.com)/[^\s]+|https?://fb\.watch/[^\s]+", re.I)),
    ("pinterest", re.compile(r"https?://(?:[a-z]{2,3}\.|www\.)?pinterest\.[a-z.]{2,6}/pin/[^\s]+|https?://pin\.it/[A-Za-z0-9]+", re.I)),
    ("tiktok", re.compile(r"https?://(?:(?:www|vm|vt|m)\.)?tiktok\.com/[^\s]+", re.I)),
    ("twitter", re.compile(r"https?://(?:www\.|mobile\.)?(?:twitter|x)\.com/[A-Za-z0-9_]+/status/\d+[^\s]*", re.I)),
]


def find_link(text: str) -> tuple[str, str] | None:
    """-> (site, url) for the first supported link in the text, else None."""
    best: tuple[int, str, str] | None = None
    for site, rx in _SITES:
        m = rx.search(text or "")
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), site, m.group(0).rstrip(".,)>]\"'"))
    if best is None:
        return None
    _, site, url = best
    if site == "instagram":
        url = url.split("?")[0]                              # tracking junk only
    return site, url


def find_url(text: str) -> str | None:
    f = find_link(text)
    return f[1] if f else None


def instagram_code(url: str) -> str | None:
    m = re.search(r"instagram\.com/(?:[A-Za-z0-9_.]+/)?(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)", url or "", re.I)
    return m.group(1) if m else None
