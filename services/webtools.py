"""Tiny web lookups for /meaning (dictionaryapi.dev) and /convert (open.er-api.com). Both free, no key.
Also /weather /wiki /read /qr — public HTTP, no API keys, no AI.
"""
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
    if errors >= 4:
        raise RuntimeError("no dictionary reachable")
    return None


async def rate(a: str, b: str) -> float | None:
    hit = _rates.get(a)
    if not hit or time.time() - hit[0] > 3600:
        d = await _get_json(f"https://open.er-api.com/v6/latest/{quote(a)}")
        if not d or d.get("result") != "success":
            return None
        hit = _rates[a] = (time.time(), d.get("rates", {}))
    r = hit[1].get(b)
    return float(r) if r is not None else None


async def translate(text: str, target: str):
    """LibreTranslate public instances (no key). Returns (translated, detected_lang) or None."""
    payload = {"q": text[:4500], "source": "auto", "target": target, "format": "text"}
    for base in (
        "https://libretranslate.com",
        "https://translate.argosopentech.com",
        "https://libretranslate.de",
    ):
        try:
            async with aiohttp.ClientSession(timeout=_TIMEOUT, headers=_HEADERS) as s:
                async with s.post(base + "/translate", json=payload) as r:
                    if r.status != 200:
                        continue
                    d = await r.json(content_type=None)
                    if d and d.get("translatedText"):
                        return d["translatedText"], d.get("detectedLanguage", {}).get("language") or "auto"
        except Exception as e:
            log.info("translate %s failed: %s", base, e)
    return None


# ------------------------------------------------------------------ free utilities (no API key, no AI)
_READ_TIMEOUT = aiohttp.ClientTimeout(total=25)
_UA = {"User-Agent": "EllaBot/1.0 (Telegram bot; public lookups)"}


async def weather(city: str) -> dict | None:
    """Open-Meteo geocode + current weather. Returns {name, country, temp, wind, unit, wind_unit, code} or None."""
    q = (city or "").strip()
    if not q or len(q) > 80:
        return None
    geo = await _get_json(
        "https://geocoding-api.open-meteo.com/v1/search?name="
        + quote(q)
        + "&count=1&language=en&format=json"
    )
    if not geo or not geo.get("results"):
        return None
    place = geo["results"][0]
    lat, lon = place["latitude"], place["longitude"]
    wx = await _get_json(
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current_weather=true"
    )
    if not wx or "current_weather" not in wx:
        return None
    cur = wx["current_weather"]
    units = wx.get("current_weather_units") or {}
    return {
        "name": place.get("name") or q,
        "country": place.get("country") or "",
        "temp": cur.get("temperature"),
        "wind": cur.get("windspeed"),
        "unit": units.get("temperature") or "°C",
        "wind_unit": units.get("windspeed") or "km/h",
        "code": cur.get("weathercode"),
    }


async def wiki_summary(topic: str) -> dict | None:
    """Wikipedia REST summary. Returns {title, extract, url} or None."""
    t = (topic or "").strip()
    if not t or len(t) > 120:
        return None
    path = quote(t.replace(" ", "_"), safe="")
    data = await _get_json(f"https://en.wikipedia.org/api/rest_v1/page/summary/{path}")
    if not data or not data.get("extract"):
        return None
    return {
        "title": data.get("title") or t,
        "extract": data.get("extract") or "",
        "url": (data.get("content_urls") or {}).get("desktop", {}).get("page")
        or f"https://en.wikipedia.org/wiki/{path}",
    }


async def read_url(url: str) -> str | None:
    """Clean article text via r.jina.ai. Returns text or None."""
    u = (url or "").strip()
    if not u or len(u) > 2000:
        return None
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    target = "https://r.jina.ai/" + u
    try:
        async with aiohttp.ClientSession(timeout=_READ_TIMEOUT, headers={**_UA, "Accept": "text/plain"}) as s:
            async with s.get(target) as r:
                if r.status != 200:
                    log.info("jina read %s -> HTTP %s", u[:80], r.status)
                    return None
                text = await r.text()
    except Exception as e:
        log.info("jina read failed: %s", e)
        return None
    text = (text or "").strip()
    return text or None


async def qr_png(data: str) -> bytes | None:
    """QR image bytes from api.qrserver.com."""
    payload = (data or "").strip()
    if not payload or len(payload) > 800:
        return None
    url = "https://api.qrserver.com/v1/create-qr-code/?size=300x300&data=" + quote(payload, safe="")
    try:
        async with aiohttp.ClientSession(timeout=_TIMEOUT, headers=_UA) as s:
            async with s.get(url) as r:
                if r.status != 200:
                    return None
                return await r.read()
    except Exception as e:
        log.info("qr fetch failed: %s", e)
        return None
