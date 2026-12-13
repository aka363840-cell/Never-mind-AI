"""Tiny web lookups for /meaning (dictionaryapi.dev) and /convert (open.er-api.com). Both free, no key."""
from __future__ import annotations

import logging
import time
from urllib.parse import quote

import aiohttp

log = logging.getLogger(__name__)
_TIMEOUT = aiohttp.ClientTimeout(total=10)
_rates: dict[str, tuple[float, dict]] = {}          # base -> (fetched at, rates)


_HEADERS = {"User-Agent": "EllaBot/1.0 (Telegram bot; dictionary lookups)", "Accept": "application/json"}


async def _get_json(url: str):
    async with aiohttp.ClientSession(timeout=_TIMEOUT, headers=_HEADERS) as s:
        async with s.get(url) as r:
            if r.status != 200:
                log.info("GET %s -> HTTP %s", url.split("?")[0], r.status)
                return None
            return await r.json(content_type=None)


def _wiktionary_to_entries(word: str, data) -> list | None:
    """Wiktionary's /page/definition answer -> the same shape dictionaryapi.dev gives, so one formatter serves both."""
    import html as _h
    import re
    if not isinstance(data, dict):
        return None
    meanings = []
    for lang_entries in ([data["en"]] if data.get("en") else []):
        for e in lang_entries:
            defs = []
            for d in e.get("definitions", [])[:3]:
                text = _h.unescape(re.sub(r"<[^>]+>", "", d.get("definition", ""))).strip()
                if not text:
                    continue
                ex = next((_h.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in d.get("examples", []) if x), None)
                defs.append({"definition": text, **({"example": ex} if ex else {})})
            if defs:
                meanings.append({"partOfSpeech": e.get("partOfSpeech", "").lower(), "definitions": defs})
    return [{"word": word, "meanings": meanings}] if meanings else None


async def define(word: str):
    """dictionaryapi.dev first, then Wiktionary (also knows many expressions). None = not found; raises only when BOTH are unreachable."""
    w = word.strip()
    errors = 0
    try:
        d = await _get_json("https://api.dictionaryapi.dev/api/v2/entries/en/" + quote(w.lower(), safe=""))
        if isinstance(d, list) and d:
            return d
    except Exception as e:
        errors += 1
        log.info("dictionaryapi.dev failed: %s", e)
    for variant in dict.fromkeys([w, w.lower(), w.capitalize()]):
        try:
            d = await _get_json("https://en.wiktionary.org/api/rest_v1/page/definition/" + quote(variant.replace(" ", "_"), safe=""))
        except Exception as e:
            errors += 1
            log.info("wiktionary failed: %s", e)
            continue
        entries = _wiktionary_to_entries(w, d)
        if entries:
            return entries
    if errors >= 4:                                   # dictionaryapi.dev + all three Wiktionary spellings failed to connect
        raise RuntimeError("no dictionary reachable")
    return None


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
    d = None
    for host in ("translate.googleapis.com", "translate.google.com"):         # same free endpoint on two hosts: one of them is often blocked / rate limited from a server IP
        try:
            d = await _get_json(f"https://{host}/translate_a/single?client=gtx&sl=auto&dt=t&tl=" + quote(to) + "&q=" + quote(text[:3000], safe=""))
        except Exception as e:
            log.info("translate via %s failed: %s", host, e)
            d = None
        if isinstance(d, list) and d and d[0]:
            break
    if not isinstance(d, list) or not d or not d[0]:
        return None
    out = "".join(seg[0] for seg in d[0] if seg and seg[0])
    return (out, str(d[2]) if len(d) > 2 and d[2] else "auto") if out else None
