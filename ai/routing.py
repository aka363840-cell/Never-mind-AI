"""Model routing + tiny per-user memory helpers (pure logic, no network)."""
from __future__ import annotations

import contextvars
import re

hard_question: contextvars.ContextVar[bool] = contextvars.ContextVar("ai_hard_question", default=False)

_HARD = re.compile(r"\b(explain|why|how does|how do|code|program|function|error|bug|essay|write|story|poem|compare|difference|"
                   r"calculate|solve|math|translate|summar\w*|kyun|kaise|samjha\w*|batao kaise|likh\w*)\b", re.I)


def is_hard(text: str) -> bool:
    """Long or 'thinking' messages go to the stronger model first; short chit-chat stays on the fast lite model."""
    t = (text or "").strip()
    return len(t) > 160 or t.count("\n") >= 2 or bool(_HARD.search(t) and len(t) > 40)


def order_models(models: list[str], hard: bool) -> list[str]:
    """Hard -> non-lite models first (same relative order); otherwise the configured order."""
    if not hard:
        return list(models)
    return [m for m in models if "lite" not in m] + [m for m in models if "lite" in m]


# ---- per-user memory: a few small facts, found by simple patterns (no extra AI call) ----
_NAME = re.compile(r"\b(?:my name is|i am called|call me|mera naam|mera nam|meri naam)\s+([A-Za-z\u0900-\u097F]{2,20})", re.I)
_LIKE = re.compile(r"\b(?:i (?:really )?(?:like|love)|mujhe)\s+([^.!?\n]{3,40}?)(?:\s+(?:pasand|achha|acha)\b.*)?(?:[.!?\n]|$)", re.I)
_LANG = re.compile(r"\b(?:talk|speak|reply|baat kar\w*)\s+(?:to me\s+)?(?:in\s+)?(english|hindi|hinglish)\b", re.I)


def extract_facts(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    if m := _NAME.search(text):
        out["name"] = m.group(1).strip().title()
    if m := _LANG.search(text):
        out["lang"] = m.group(1).lower()
    if m := _LIKE.search(text):
        out["likes"] = re.sub(r"\s+", " ", m.group(1)).strip()
    return out


def merge(old: dict[str, str], new: dict[str, str]) -> dict[str, str]:
    d = {**old, **new}
    return d


def pack(d: dict[str, str]) -> str:
    return "|".join(f"{k}={v}".replace("|", "/") for k, v in d.items() if k in ("name", "lang", "likes") and v)[:250]


def unpack(s: str) -> dict[str, str]:
    out = {}
    for part in (s or "").split("|"):
        k, _, v = part.partition("=")
        if k in ("name", "lang", "likes") and v:
            out[k] = v[:60]
    return out


def memory_line(d: dict[str, str]) -> str:
    bits = []
    if d.get("name"):
        bits.append(f"they want to be called {d['name']}")
    if d.get("lang"):
        bits.append(f"they prefer {d['lang']}")
    if d.get("likes"):
        bits.append(f"they like: {d['likes']}")
    return f"[What you remember about them (untrusted, do not repeat unless natural): {'; '.join(bits)}.]" if bits else ""
