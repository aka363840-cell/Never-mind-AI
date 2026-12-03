"""Pure helper for /insta: pick a public Instagram post/reel/IGTV URL out of free text."""
from __future__ import annotations

import re

_URL = re.compile(r"https?://(?:www\.)?instagram\.com/(?:reel|reels|p|tv)/[A-Za-z0-9_-]+[^\s]*", re.I)


def find_url(text: str) -> str | None:
    m = _URL.search(text or "")
    return m.group(0).split("?")[0] if m else None
