"""Reputation keywords: a reply that is ONLY one of these words gives +1 / -1 (pure helper, no Telegram)."""
from __future__ import annotations

import re

UP = {"+", "+1", "++", "👍", "thanks", "thank you", "thankyou", "thanku", "thx", "tysm", "ty", "tq", "shukriya", "dhanyavad", "thanks a lot", "nice", "good job", "well done", "legend", "respect", "gg"}
DOWN = {"-", "-1", "--", "👎", "noob", "nub", "bad", "trash", "cringe", "boo", "loser", "bekar"}


def vote(text: str) -> int:
    """+1, -1 or 0 for 'not a reputation keyword'. Case, spaces and trailing punctuation (! . ❤) are ignored."""
    t = re.sub(r"[\s!.,]+$", "", (text or "").strip().lower())
    t = re.sub(r"\s+", " ", t)
    if t in UP:
        return 1
    if t in DOWN:
        return -1
    return 0
