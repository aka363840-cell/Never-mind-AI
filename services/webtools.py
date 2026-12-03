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
