"""Pure helpers for the keyword reply filters (/filter <keyword> <reply>): argument parsing and matching. No Telegram, no DB."""
from __future__ import annotations

import html
import random
import re

MAX_KEYWORDS = 100
MAX_REPLIES = 20
SEP = "%%%"


def parse_args(raw: str) -> tuple[str, list[str]]:
    """Text after the command -> (keyword, replies).
    '"hey there" Hello' / 'hello Hi %%% Hey' / '\n"name"\nReply 1\n%%%\nReply 2'. Replies may be empty (then the replied-to message is used)."""
    t = (raw or "").strip()
    if not t:
        return "", []
    if t[0] in "\"“":
        end = max(t.find('"', 1), t.find("”", 1))
        if end == -1:
            return "", []
        kw, rest = t[1:end], t[end + 1:]
    else:
        parts = t.split(None, 1)
        kw, rest = parts[0], parts[1] if len(parts) > 1 else ""
    kw = " ".join(html.unescape(kw).lower().split())
    replies = [x.strip() for x in rest.split(SEP) if x.strip()][:MAX_REPLIES]
    return kw[:60], replies


def matches(text: str, keywords) -> list[str]:
    """Keywords that appear in `text` as whole words / phrases (case-insensitive)."""
    low = " ".join((text or "").lower().split())
    if not low:
        return []
    return [k for k in keywords if k and re.search(r"(?<!\w)" + re.escape(k) + r"(?!\w)", low)]


def choose(replies: list):
    return random.choice(replies) if replies else None
