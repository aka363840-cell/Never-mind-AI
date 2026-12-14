"""Does a chat message ask a maths question (beyond plain arithmetic)? Used when somebody tags / replies to the bot with maths."""
from __future__ import annotations

import re

_WORDS = re.compile(
    r"\b(integrate|integral|integration|derivative|differentiate|differentiation|d/dx|dy/dx|solve|simplify|factori[sz]e|factor|expand|"
    r"limit|lim|prove|equation|quadratic|polynomial|matrix|determinant|eigen\w*|logarithm|trigonometr\w*|sin|cos|tan|sec|cosec|cot|"
    r"sqrt|root|find x|find the value|maximi[sz]e|minimi[sz]e|series|sum of|permutation|combination|modulus|inequality|theorem)\b", re.I)
_SYMS = re.compile(r"[∫∑√π^=²³]|\bx\b|\by\b|\d")


def strip_tag(text: str) -> str:
    return re.sub(r"@\w+", " ", text or "").strip()


def is_math_question(text: str) -> bool:
    t = strip_tag(text)
    if not t or len(t) > 1200:
        return False
    if _WORDS.search(t) and _SYMS.search(t):
        return True
    return bool(re.search(r"\d\s*[a-z]\s*[+\-*/^=]|[a-z]\s*\^\s*\d|\d+\s*[a-z]\s*=\s*\d+|[a-z]\s*=\s*\d+\s*[+\-]", t, re.I)) and len(t.split()) <= 25
