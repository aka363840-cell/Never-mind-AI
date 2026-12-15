"""Parse a t.me message/chat link into (chat_id, thread_id_candidates). Private invite links (t.me/+xxx) cannot be resolved by a bot."""
from __future__ import annotations

import re

_LINK = re.compile(r"(?:https?://)?(?:t|telegram)\.me/([^\s?#]+)", re.I)


def parse(link: str) -> tuple[int | str, list[int]] | None:
    m = _LINK.search(link or "")
    if not m:
        return None
    parts = [p for p in m.group(1).split("/") if p]
    if not parts or parts[0].startswith("+") or parts[0].lower() == "joinchat":
        return None
    nums: list[int]
    if parts[0].lower() == "c":
        if len(parts) < 2 or not parts[1].isdigit():
            return None
        chat: int | str = int("-100" + parts[1])
        rest = parts[2:]
    else:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,}", parts[0]):
            return None
        chat = "@" + parts[0]
        rest = parts[1:]
    nums = [int(p) for p in rest if p.isdigit()]
    return chat, nums[:1] if len(nums) >= 2 else nums       # 2 numbers: first is the topic; 1 number: maybe a topic, maybe a message
