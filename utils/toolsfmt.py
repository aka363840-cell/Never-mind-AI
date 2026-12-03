"""Pure helpers for /meaning and /convert (no network, no Telegram): parsing and formatting only."""
from __future__ import annotations

import html
import re

_CUR = re.compile(r"^[A-Za-z]{3}$")


def parse_convert(args: str) -> tuple[float, str, str] | None:
    """'1 usd inr' / '1 USD to INR' / '1.5usd inr' -> (1.0, 'USD', 'INR'); None when it can't be read."""
    t = re.sub(r"(?i)\b(to|in|into)\b", " ", (args or "").replace(",", "")).strip()
    t = re.sub(r"^([\d.]+)\s*([A-Za-z]{3})\b", r"\1 \2", t)
    p = t.split()
    if len(p) != 3 or not _CUR.match(p[1]) or not _CUR.match(p[2]):
        return None
    try:
        amount = float(p[0])
    except ValueError:
        return None
    if not (0 < amount < 1e15):
        return None
    return amount, p[1].upper(), p[2].upper()


def fmt_num(x: float) -> str:
    s = f"{x:.4f}".rstrip("0").rstrip(".") if abs(x) < 1000 else f"{x:,.2f}"
    return s if "." in s or "," in s else s + ".0"


def convert_text(amount: float, a: str, b: str, rate: float) -> str:
    return f"💱 <b>{fmt_num(amount)} {a} = {fmt_num(amount * rate)} {b}</b>\n<i>1 {a} = {fmt_num(rate)} {b}</i>"


def meaning_text(word: str, data: list) -> str | None:
    """dictionaryapi.dev entry list -> a short message (max 3 meanings per part of speech block)."""
    if not data or not isinstance(data, list):
        return None
    e = data[0]
    out = [f"📖 <b>{html.escape(str(e.get('word', word)))}</b>"]
    ph = next((p.get("text") for p in e.get("phonetics", []) if p.get("text")), e.get("phonetic"))
    if ph:
        out[0] += f"  <i>{html.escape(ph)}</i>"
    for m in (e.get("meanings") or [])[:4]:
        out.append(f"\n<b>{html.escape(str(m.get('partOfSpeech', '')))}</b>")
        for i, d in enumerate((m.get("definitions") or [])[:2], 1):
            out.append(f"{i}. {html.escape(str(d.get('definition', '')))}")
            if d.get("example"):
                out.append(f"   <i>“{html.escape(str(d['example']))}”</i>")
        syn = (m.get("synonyms") or [])[:5]
        if syn:
            out.append("≈ " + html.escape(", ".join(syn)))
    return "\n".join(out)[:3800]
