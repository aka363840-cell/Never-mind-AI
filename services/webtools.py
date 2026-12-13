"""Tiny free web lookups (no API key): /meaning, /convert, /weather, /wiki, /read, /qr, /short and /tts."""
from __future__ import annotations

import asyncio
import logging
import time
from urllib.parse import quote

import aiohttp

from utils import toolsfmt as T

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


async def _get_json_checked(url: str):
    """Like _get_json, but 404 -> None (not found) and any other HTTP error raises (service problem)."""
    async with aiohttp.ClientSession(timeout=_TIMEOUT, headers=_HEADERS) as s:
        async with s.get(url) as r:
            if r.status == 404:
                return None
            if r.status != 200:
                log.info("GET %s -> HTTP %s", url.split("?")[0], r.status)
                raise RuntimeError(f"HTTP {r.status}")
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


# ------------------------------------------------------------------ zero-key utilities
_READ_HEADERS = {"User-Agent": "EllaBot/1.0 (Telegram bot; article reader)", "Accept": "text/plain"}
_IMAGE_HEADERS = {"User-Agent": "EllaBot/1.0 (Telegram bot; QR generator)"}
_SHORT_HEADERS = {"User-Agent": "EllaBot/1.0 (Telegram bot; URL shortener)", "Accept": "text/plain"}
_TTS_HEADERS = {"User-Agent": "Mozilla/5.0 (Telegram bot; text to speech)", "Accept": "audio/mpeg,*/*"}


async def weather(city: str):
    """Open-Meteo geocoding + current weather. None = city not found / no current weather; network errors raise."""
    g = await _get_json_checked(T.weather_geocode_url(city))
    results = g.get("results") if isinstance(g, dict) else None
    if not results:
        return None
    r = results[0]
    lat, lon = r.get("latitude"), r.get("longitude")
    if lat is None or lon is None:
        return None
    w = await _get_json_checked(T.weather_url(lat, lon))
    cw = w.get("current_weather") if isinstance(w, dict) else None
    if not isinstance(cw, dict):
        return None
    return {
        "name": r.get("name") or (city or "").strip(),
        "admin": r.get("admin1") or "",
        "country": r.get("country") or "",
        "temperature": cw.get("temperature"),
        "windspeed": cw.get("windspeed"),
        "weathercode": cw.get("weathercode"),
        "time": cw.get("time"),
    }


async def wiki(topic: str):
    """Wikipedia REST summary JSON. None = not found / unreachable response; network errors raise."""
    return await _get_json_checked(T.wiki_url(topic))


async def read(url: str) -> str | None:
    """Clean article text through r.jina.ai. None = reader refused / returned nothing."""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30), headers=_READ_HEADERS) as s:
        async with s.get(T.jina_url(url)) as r:
            if r.status != 200:
                log.info("reader -> HTTP %s", r.status)
                return None
            text = await r.text()
    return T.clean_reader_text(text) or None


async def qr_png(text: str) -> bytes | None:
    """300x300 QR PNG from api.qrserver.com. None = service error / invalid image."""
    async with aiohttp.ClientSession(timeout=_TIMEOUT, headers=_IMAGE_HEADERS) as s:
        async with s.get(T.qr_url(text)) as r:
            if r.status != 200:
                log.info("QR -> HTTP %s", r.status)
                return None
            ctype = (r.headers.get("Content-Type") or "").lower()
            data = await r.read()
    if not data or len(data) > 5_000_000 or (ctype and not ctype.startswith("image/")):
        return None
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    return data


async def shorten(url: str) -> str | None:
    """is.gd simple response -> short URL, or None when the service refuses/returns an error page."""
    async with aiohttp.ClientSession(timeout=_TIMEOUT, headers=_SHORT_HEADERS) as s:
        async with s.get(T.shorten_url(url)) as r:
            if r.status != 200:
                log.info("is.gd -> HTTP %s", r.status)
                return None
            text = (await r.text()).strip()
    return text if T.is_short_link(text) else None


async def google_tts(text: str) -> bytes | None:
    """Google Translate TTS (MP3). It accepts at most ~200 chars per request, so longer text is split and joined."""
    text = (text or "").strip()
    if not text or len(text) > 1000:
        return None
    parts = T.chunks(text, 200)
    if not parts:
        return None
    out = bytearray()
    async with aiohttp.ClientSession(timeout=_TIMEOUT, headers=_TTS_HEADERS) as s:
        for part in parts:
            async with s.get(T.tts_url(part)) as r:
                if r.status != 200:
                    log.info("google tts -> HTTP %s", r.status)
                    return None
                data = await r.read()
            if not data or len(data) > 2_000_000 or not T.is_mp3(data):
                return None
            out += data
            await asyncio.sleep(0.15)
    return bytes(out) if 0 < len(out) <= 10_000_000 else None
