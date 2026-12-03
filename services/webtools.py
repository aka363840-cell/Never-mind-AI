"""Tiny web lookups for /meaning (dictionaryapi.dev) and /convert (open.er-api.com). Both free, no key."""
from __future__ import annotations

import time
from urllib.parse import quote

import aiohttp

_TIMEOUT = aiohttp.ClientTimeout(total=10)
_rates: dict[str, tuple[float, dict]] = {}          # base -> (fetched at, rates)


async def _get_json(url: str):
    async with aiohttp.ClientSession(timeout=_TIMEOUT) as s:
        async with s.get(url) as r:
            if r.status != 200:
                return None
            return await r.json(content_type=None)


async def define(word: str):
    return await _get_json("https://api.dictionaryapi.dev/api/v2/entries/en/" + quote(word.strip().lower(), safe=""))


async def rate(a: str, b: str) -> float | None:
    hit = _rates.get(a)
    if not hit or time.time() - hit[0] > 3600:
        d = await _get_json(f"https://open.er-api.com/v6/latest/{quote(a)}")
        if not d or d.get("result") != "success":
            return None
        hit = _rates[a] = (time.time(), d.get("rates", {}))
    return hit[1].get(b)


async def translate(text: str, to: str) -> tuple[str, str] | None:
    """-> (translated text, detected source language code) via Google's free web endpoint; None when it fails."""
    d = await _get_json("https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&dt=t&tl=" + quote(to) + "&q=" + quote(text[:3000], safe=""))
    if not d or not d[0]:
        return None
    out = "".join(seg[0] for seg in d[0] if seg and seg[0])
    return (out, str(d[2]) if len(d) > 2 and d[2] else "auto") if out else None
