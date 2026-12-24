"""Tiny free web lookups (no API key): /meaning, /convert, /weather, /wiki, /read, /qr, /short, /tts, /air, /sun, /time, /crypto, /country, /pokemon, /anime, /book, /recipe, /earthquake, /onthisday and /drug."""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import random
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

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


async def _post_json(url: str, payload: dict):
    async with aiohttp.ClientSession(timeout=_TIMEOUT, headers=_HEADERS) as s:
        async with s.post(url, json=payload) as r:
            if r.status != 200:
                log.info("POST %s -> HTTP %s", url, r.status)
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


# ------------------------------------------------------------------ zero-key utilities
_READ_HEADERS = {"User-Agent": "EllaBot/1.0 (Telegram bot; article reader)", "Accept": "text/plain"}
_IMAGE_HEADERS = {"User-Agent": "EllaBot/1.0 (Telegram bot; QR generator)"}
_SHORT_HEADERS = {"User-Agent": "EllaBot/1.0 (Telegram bot; URL shortener)", "Accept": "text/plain"}
_TTS_HEADERS = {"User-Agent": "Mozilla/5.0 (Telegram bot; text to speech)", "Accept": "audio/mpeg,*/*"}


async def _geocode(city: str):
    g = await _get_json_checked(T.weather_geocode_url(city))
    results = g.get("results") if isinstance(g, dict) else None
    return results[0] if results else None


async def weather(city: str):
    """Open-Meteo geocoding + current weather. None = city not found / no current weather; network errors raise."""
    r = await _geocode(city)
    if not r:
        return None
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


async def wiki_full(topic: str):
    """Full plain-text Wikipedia article via the Action API. None = not found; network errors raise."""
    q = (topic or "").strip()
    if not q:
        return None
    d = await _get_json_checked(T.wiki_api_url(q))
    pages = ((d or {}).get("query") or {}).get("pages") if isinstance(d, dict) else None
    if not isinstance(pages, dict) or not pages:
        return None
    page = next(iter(pages.values()))
    if not isinstance(page, dict) or page.get("missing") is not None:
        return None
    extract = str(page.get("extract") or "").strip()
    if not extract:
        return None
    title = str(page.get("title") or q)
    return {"title": title, "extract": extract, "url": T.wiki_page_url(title)}


async def onthisday(day=None):
    """Wikimedia 'On this day' selected events for today (IST); falls back to the full events feed."""
    from services.arcade import today_ist
    d = day or today_ist()
    for kind in ("selected", "events"):
        data = await _get_json_checked(T.onthisday_url(d.month, d.day, kind))
        events = data.get(kind) if isinstance(data, dict) else None
        if isinstance(events, list) and events:
            return events
    return None


async def drug(name: str):
    """OpenFDA drug label by brand, generic or substance name. None = no label found; network errors raise."""
    q = (name or "").strip()[:80]
    if not q:
        return None
    term = quote(q, safe="")
    for field in ("openfda.brand_name", "openfda.generic_name", "openfda.substance_name"):
        data = await _get_json_checked(
            f"https://api.fda.gov/drug/label.json?search={field}:%22{term}%22&limit=1")
        results = data.get("results") if isinstance(data, dict) else None
        if isinstance(results, list) and results and isinstance(results[0], dict):
            return results[0]
    return None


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


# ------------------------------------------------------------------ free info tools
async def air_quality(city: str):
    """Open-Meteo air quality. None = city not found / no data; network errors raise."""
    r = await _geocode(city)
    if not r:
        return None
    try:
        a = await _get_json_checked(T.air_url(r.get("latitude"), r.get("longitude")))
    except Exception:
        a = await _get_json_checked(T.air_url(r.get("latitude"), r.get("longitude")))
    cur = a.get("current") if isinstance(a, dict) else None
    if not isinstance(cur, dict):
        return None
    return {
        "name": r.get("name") or (city or "").strip(),
        "admin": r.get("admin1") or "",
        "country": r.get("country") or "",
        "current": cur,
        "units": a.get("current_units") or {},
        "time": cur.get("time"),
    }


async def sun_times(city: str):
    """Open-Meteo daily sunrise/sunset. None = city not found / no data; network errors raise."""
    r = await _geocode(city)
    if not r:
        return None
    u = await _get_json_checked(T.sun_url(r.get("latitude"), r.get("longitude")))
    daily = u.get("daily") if isinstance(u, dict) else None
    if not isinstance(daily, dict) or not daily.get("sunrise"):
        return None
    return {
        "name": r.get("name") or (city or "").strip(),
        "admin": r.get("admin1") or "",
        "country": r.get("country") or "",
        "date": (daily.get("time") or [""])[0],
        "sunrise": (daily.get("sunrise") or [None])[0],
        "sunset": (daily.get("sunset") or [None])[0],
    }


def _offset_text(delta) -> str:
    if delta is None:
        return ""
    secs = int(delta.total_seconds())
    sign = "+" if secs >= 0 else "-"
    secs = abs(secs)
    return f"UTC{sign}{secs // 3600:02d}:{secs % 3600 // 60:02d}"


async def world_clock(city: str):
    """Geocode a city, then use its IANA timezone locally. No extra time API."""
    r = await _geocode(city)
    if not r:
        return None
    tz_name = r.get("timezone") or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz, tz_name = timezone.utc, "UTC"
    now = datetime.now(tz)
    return {
        "name": r.get("name") or (city or "").strip(),
        "admin": r.get("admin1") or "",
        "country": r.get("country") or "",
        "timezone": tz_name,
        "local": now.strftime("%H:%M"),
        "date": now.strftime("%a, %d %b %Y"),
        "utc": datetime.now(timezone.utc).strftime("%H:%M"),
        "offset": _offset_text(now.utcoffset()),
    }


async def crypto(coin: str):
    """CoinGecko search + simple USD price. None = coin not found; network/HTTP errors raise."""
    q = (coin or "").strip()
    if not q:
        return None
    search = await _get_json_checked(T.crypto_search_url(q))
    coins = search.get("coins") if isinstance(search, dict) else None
    if not isinstance(coins, list) or not coins:
        return None
    low = q.lower()

    def rank(c: dict):
        symbol = str(c.get("symbol") or "").lower()
        name = str(c.get("name") or "").lower()
        return (symbol != low, name != low, c.get("market_cap_rank") is None,
                c.get("market_cap_rank") or 10**9)

    pick = sorted((c for c in coins if c.get("id")), key=rank)[0]
    cid = pick["id"]
    price = await _get_json_checked(T.crypto_price_url(cid))
    row = price.get(cid) if isinstance(price, dict) else None
    if not isinstance(row, dict) or not isinstance(row.get("usd"), (int, float)):
        return None
    return {
        "id": cid,
        "name": pick.get("name") or cid,
        "symbol": pick.get("symbol") or "",
        "price": row.get("usd"),
        "change": row.get("usd_24h_change"),
        "market_cap": row.get("usd_market_cap"),
    }


COUNTRY_ALIASES = {
    "uk": "GBR", "united kingdom": "GBR", "britain": "GBR", "great britain": "GBR", "england": "GBR",
    "usa": "USA", "us": "USA", "united states": "USA", "united states of america": "USA", "america": "USA",
    "uae": "ARE", "united arab emirates": "ARE",
    "south korea": "KOR", "korea": "KOR", "north korea": "PRK",
    "russia": "RUS", "iran": "IRN", "syria": "SYR", "vietnam": "VNM", "venezuela": "VEN",
    "bolivia": "BOL", "tanzania": "TZA", "moldova": "MDA", "laos": "LAO", "brunei": "BRN",
    "czech republic": "CZE", "czechia": "CZE", "ivory coast": "CIV", "cote d'ivoire": "CIV",
}
_wb_countries: tuple[float, list] | None = None
COUNTRY_DISPLAY = {
    "KOR": "South Korea", "PRK": "North Korea", "RUS": "Russia", "IRN": "Iran", "SYR": "Syria",
    "VNM": "Vietnam", "VEN": "Venezuela", "BOL": "Bolivia", "TZA": "Tanzania", "MDA": "Moldova",
    "LAO": "Laos", "BRN": "Brunei", "CZE": "Czechia", "CIV": "Côte d'Ivoire", "GBR": "United Kingdom",
    "USA": "United States", "ARE": "United Arab Emirates", "EGY": "Egypt", "TUR": "Türkiye",
}


async def _world_bank_countries() -> list:
    global _wb_countries
    if _wb_countries and time.time() - _wb_countries[0] < 86400:
        return _wb_countries[1]
    data = await _get_json_checked(T.country_list_url())
    rows = data[1] if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list) else []
    _wb_countries = (time.time(), rows)
    return rows


def _wb_pick(rows: list, name: str):
    q = (name or "").strip().lower().replace("-", " ")
    if not q:
        return None
    alias = COUNTRY_ALIASES.get(q)
    if alias:
        for r in rows:
            if str(r.get("id") or "").upper() == alias:
                return r
    valid = [r for r in rows if r.get("capitalCity") and str((r.get("region") or {}).get("value") or "").strip() != "Aggregates"]
    for r in valid:
        keys = {str(r.get("name") or "").lower(), str(r.get("iso2Code") or "").lower(), str(r.get("id") or "").lower()}
        if q in keys:
            return r
    for r in valid:
        if q in str(r.get("name") or "").lower():
            return r
    return None


def _wb_indicator(data):
    if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list) and data[1]:
        row = data[1][0]
        return row.get("value"), row.get("date")
    return None, None


async def country_info(name: str):
    """World Bank country metadata + latest population/area. None = country not found."""
    rows = await _world_bank_countries()
    r = _wb_pick(rows, name)
    if not r:
        return None
    iso3 = str(r.get("id") or "")
    pop, area = await asyncio.gather(
        _get_json_checked(T.country_indicator_url(iso3, "SP.POP.TOTL")),
        _get_json_checked(T.country_indicator_url(iso3, "AG.SRF.TOTL.K2")),
        return_exceptions=True,
    )
    population, pop_year = _wb_indicator(None if isinstance(pop, Exception) else pop)
    area_km2, area_year = _wb_indicator(None if isinstance(area, Exception) else area)
    return {
        "name": COUNTRY_DISPLAY.get(iso3) or r.get("name") or name,
        "iso2": r.get("iso2Code") or "",
        "iso3": iso3,
        "capital": r.get("capitalCity") or "",
        "region": str((r.get("region") or {}).get("value") or "").strip(),
        "income": str((r.get("incomeLevel") or {}).get("value") or "").strip(),
        "population": population,
        "pop_year": pop_year,
        "area": area_km2,
        "area_year": area_year,
    }


async def pokemon(name: str):
    """PokéAPI. None = Pokémon not found; network/HTTP errors raise."""
    n = (name or "").strip().lower().replace(" ", "-")
    if not n:
        return None
    d = await _get_json_checked(T.pokemon_url(n))
    if not isinstance(d, dict):
        return None
    types = [str(t.get("type", {}).get("name") or "") for t in (d.get("types") or []) if isinstance(t, dict)]
    abilities = [(str(a.get("ability", {}).get("name") or ""), bool(a.get("is_hidden")))
                 for a in (d.get("abilities") or []) if isinstance(a, dict)]
    stats = {str(s.get("stat", {}).get("name") or ""): s.get("base_stat")
             for s in (d.get("stats") or []) if isinstance(s, dict)}
    stats = {k: v for k, v in stats.items() if k and isinstance(v, (int, float))}
    return {
        "id": d.get("id"),
        "name": d.get("name") or n,
        "types": [t for t in types if t],
        "height_m": (d.get("height") or 0) / 10,
        "weight_kg": (d.get("weight") or 0) / 10,
        "abilities": [(a, h) for a, h in abilities if a],
        "stats": stats,
        "total": sum(stats.values()),
    }


_ANILIST_QUERY = """
query ($search: String) {
  Media(search: $search, type: ANIME) {
    title { romaji english }
    description(asHtml: false)
    episodes
    status
    averageScore
    genres
    siteUrl
    coverImage { large }
    startDate { year }
  }
}
"""


async def anime(query: str):
    """AniList GraphQL (free, no key). None = anime not found / service refused."""
    q = (query or "").strip()
    if not q:
        return None
    d = await _post_json(T.ANILIST_URL, {"query": _ANILIST_QUERY, "variables": {"search": q}})
    media = ((d or {}).get("data") or {}).get("Media") if isinstance(d, dict) else None
    if not isinstance(media, dict):
        return None
    titles = media.get("title") or {}
    return {
        "title": titles.get("english") or titles.get("romaji") or q,
        "year": (media.get("startDate") or {}).get("year"),
        "score": media.get("averageScore"),
        "episodes": media.get("episodes"),
        "status": media.get("status"),
        "genres": media.get("genres") or [],
        "description": media.get("description"),
        "url": media.get("siteUrl"),
    }


async def book(query: str):
    """Open Library search. None = no result; network/HTTP errors raise."""
    q = (query or "").strip()
    if not q:
        return None
    d = await _get_json_checked(T.book_url(q))
    docs = d.get("docs") if isinstance(d, dict) else None
    if not isinstance(docs, list) or not docs:
        return None
    x = docs[0]
    key = str(x.get("key") or "")
    return {
        "title": x.get("title") or q,
        "authors": x.get("author_name") or [],
        "year": x.get("first_publish_year"),
        "pages": x.get("number_of_pages_median"),
        "url": "https://openlibrary.org" + key if key.startswith("/") else (key or ""),
    }


async def recipe(query: str):
    """TheMealDB free test key (1). None = no result; network/HTTP errors raise."""
    q = (query or "").strip()
    if not q:
        return None
    d = await _get_json_checked(T.recipe_url(q))
    meals = d.get("meals") if isinstance(d, dict) else None
    if not isinstance(meals, list) or not meals:
        return None
    m = meals[0]
    ingredients = []
    for i in range(1, 21):
        ing = str(m.get(f"strIngredient{i}") or "").strip()
        measure = str(m.get(f"strMeasure{i}") or "").strip()
        if ing:
            ingredients.append(" ".join((measure + " " + ing).split()))
    meal_id = str(m.get("idMeal") or "")
    return {
        "name": m.get("strMeal") or q,
        "category": m.get("strCategory") or "",
        "area": m.get("strArea") or "",
        "ingredients": ingredients,
        "instructions": m.get("strInstructions") or "",
        "url": f"https://www.themealdb.com/meal/{meal_id}" if meal_id else "",
        "youtube": m.get("strYoutube") or "",
    }


async def earthquakes():
    """USGS past-day feed, latest 5 by time. None = feed unavailable; network/HTTP errors raise."""
    d = await _get_json_checked(T.earthquake_url())
    features = d.get("features") if isinstance(d, dict) else None
    if not isinstance(features, list):
        return None
    items = []
    for f in features:
        p = f.get("properties") or {}
        ms = p.get("time") or 0
        try:
            stamp = datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%d %b %Y %H:%M UTC")
        except (TypeError, ValueError, OSError):
            stamp = ""
        items.append({"mag": p.get("mag"), "place": p.get("place"), "time": stamp, "url": p.get("url"), "_ms": ms})
    items.sort(key=lambda x: x.get("_ms") or 0, reverse=True)
    return {"count": len(features), "quakes": items[:5]}


# ---------------------------------------------------------------- /uv /news (Open-Meteo + Google News RSS: free, no key)
async def geocode(city: str) -> dict | None:
    d = await _get_json("https://geocoding-api.open-meteo.com/v1/search?count=1&language=en&name=" + quote(city.strip()[:60]))
    res = (d or {}).get("results") or []
    return res[0] if res else None


async def weather_daily(lat: float, lon: float, fields: str, days: int) -> dict | None:
    return await _get_json(f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&daily={fields}&timezone=auto&forecast_days={days}")


_NEWS_TIMEOUT = aiohttp.ClientTimeout(total=6)


async def _fetch_rss(url: str) -> bytes | None:
    async with aiohttp.ClientSession(timeout=_NEWS_TIMEOUT, headers={"User-Agent": "Mozilla/5.0 (EllaBot)"}) as s:
        async with s.get(url) as r:
            if r.status != 200:
                return None
            data = await r.read()
    return data if data and b"<item" in data and len(data) <= 2_000_000 else None


async def news_sources(topic: str) -> list[bytes]:
    q = topic.strip()[:80]
    if not q:
        return []
    urls = (
        "https://www.bing.com/news/search?q=" + quote(q, safe="") + "&format=RSS",
        "https://www.bing.com/news/search?q=" + quote(q, safe="") + "&format=RSS&setmkt=en-IN&setlang=en",
        "https://news.google.com/rss/search?hl=en-IN&gl=IN&ceid=IN:en&q=" + quote(q, safe=""),
    )
    results = await asyncio.gather(*(_fetch_rss(url) for url in urls), return_exceptions=True)
    out = []
    for r in results:
        if isinstance(r, bytes) and r:
            out.append(r)
        elif isinstance(r, Exception):
            log.info("news source failed: %s", r)
    return out


async def news_rss(topic: str) -> bytes | None:
    raws = await news_sources(topic)
    return raws[0] if raws else None


# ---------------------------------------------------------------- live fun content: fast (3 s), returns None on ANY problem so the caller uses its built-in lines
_FUN_TIMEOUT = aiohttp.ClientTimeout(total=3)
_horo_cache: dict[tuple[str, str], str] = {}


async def _fun_json(url: str):
    try:
        async with aiohttp.ClientSession(timeout=_FUN_TIMEOUT, headers=_HEADERS) as s:
            async with s.get(url) as r:
                return await r.json(content_type=None) if r.status == 200 else None
    except Exception as e:  # noqa: BLE001
        log.info("live content %s failed: %s", url.split("/")[2], e)
        return None


async def _fun_text(url: str) -> str | None:
    try:
        async with aiohttp.ClientSession(timeout=_FUN_TIMEOUT, headers=_HEADERS) as s:
            async with s.get(url) as r:
                return await r.text() if r.status == 200 else None
    except Exception as e:  # noqa: BLE001
        log.info("live content %s failed: %s", url.split("/")[2], e)
        return None


_HORO_NUM = {"aries": 1, "taurus": 2, "gemini": 3, "cancer": 4, "leo": 5, "virgo": 6,
             "libra": 7, "scorpio": 8, "sagittarius": 9, "capricorn": 10, "aquarius": 11, "pisces": 12}


def _shuffled(urls) -> list:
    """The sources in a random order, so one API does not provide every line (the others still back it up)."""
    urls = list(urls)
    random.shuffle(urls)
    return urls


async def live_fact() -> str | None:
    from utils import utilfmt as U
    for url in _shuffled(("https://uselessfacts.jsph.pl/api/v2/facts/random?language=en",
                "https://catfact.ninja/fact",
                "https://dog-api.kinduff.com/api/facts",
                "https://en.wikipedia.org/api/rest_v1/page/random/summary")):
        t = U.parse_fact(await _fun_json(url))
        if t:
            return t
    return None


async def live_riddle() -> tuple[str, str] | None:
    from utils import utilfmt as U
    for url in _shuffled(("https://riddles-api.vercel.app/random",
                "https://riddles-api-eight.vercel.app/logic",
                "https://riddles-api-eight.vercel.app/funny",
                "https://riddles-api-eight.vercel.app/mystery")):
        for _ in range(2):
            r = U.parse_riddle(await _fun_json(url))
            if r:
                return r
    return None


async def live_horoscope(sign: str) -> str | None:
    """Today's text for one sign, cached for the day (so at most 12 requests a day)."""
    from services.arcade import today_ist
    from utils import utilfmt as U
    key = (sign.lower(), today_ist().isoformat())
    if key in _horo_cache:
        return _horo_cache[key]
    t = U.parse_horoscope(await _fun_json(f"https://horoscope-app-api.vercel.app/api/v1/get-horoscope/daily?day=TODAY&sign={quote(sign.capitalize())}"))
    if not t:                                          # second source (same idea, different host)
        t = U.parse_horoscope_alt(await _fun_json(f"https://ohmanda.com/api/horoscope/{quote(sign.lower())}/"))
    if not t:                                          # third source: HTML page, no key
        num = _HORO_NUM.get(sign.lower())
        if num:
            t = U.parse_horoscope_html(await _fun_text(
                f"https://www.horoscope.com/us/horoscopes/general/horoscope-general-daily-today.aspx?sign={num}"))
    if not t:                                          # fourth source: another HTML page, no key
        t = U.parse_horoscope_ganesha(await _fun_text(
            f"https://www.ganeshaspeaks.com/horoscopes/daily-horoscope/{quote(sign.lower())}/"))
    if t:
        if len(_horo_cache) > 60:
            _horo_cache.clear()
        _horo_cache[key] = t
    return t


async def _truth_dare(kind: str) -> str | None:
    from utils import utilfmt as U
    for url in (f"https://api.truthordarebot.xyz/v1/{kind}",
                f"https://api.truthordarebot.xyz/api/{kind}"):
        for _ in range(2):                                # ask again if a shape is rejected
            t = U.parse_truth_dare(await _fun_json(url))
            if t:
                return t
    return None


async def live_truth() -> str | None:
    return await _truth_dare("truth")


async def live_dare() -> str | None:
    return await _truth_dare("dare")


async def live_joke() -> str | None:
    from utils import utilfmt as U
    for url in _shuffled(("https://v2.jokeapi.dev/joke/Any",
                "https://icanhazdadjoke.com/",
                "https://api.chucknorris.io/jokes/random",
                "https://geek-jokes.sameerkumar.website/api?format=json")):
        j = U.parse_joke(await _fun_json(url))
        if j:
            return j
    return None


async def live_compliment() -> str | None:
    from utils import utilfmt as U
    for url in _shuffled(("https://compliments-api.vercel.app/random",
                "https://compliments-api.vercel.app/")):
        t = U.parse_compliment(await _fun_json(url))
        if t:
            return t
    return None


async def live_roast() -> str | None:
    from utils import utilfmt as U
    t = U.parse_roast(await _fun_json(
        f"https://evilinsult.com/generate_insult.php?lang=en&type=json&t={time.time_ns()}"))
    if not t:
        t = U.parse_roast_text(await _fun_text("https://insult.mattbas.org/api/insult"))
    return t


async def live_trivia() -> tuple[str, list[str], int] | None:
    from utils import utilfmt as U
    for url, parse in (("https://opentdb.com/api.php?amount=1&type=multiple", U.parse_trivia_opentdb),
                       ("https://the-trivia-api.com/v2/questions?limit=1&types=text_choice", U.parse_trivia_alt)):
        t = parse(await _fun_json(url))
        if t:
            return t
    return None


async def live_wyr() -> tuple[str, str] | None:
    from utils import utilfmt as U
    for url in _shuffled(("https://api.truthordarebot.xyz/v1/wyr",
                "https://api.truthordarebot.xyz/api/wyr")):
        w = U.parse_wyr(await _fun_json(url))
        if w:
            return w
    return None


_fortune_cache: dict[tuple[int, str], str] = {}


async def live_fortune(uid: int, day: str) -> str | None:
    """One piece of advice per person per day (same all day, like the built-in cookie)."""
    from utils import utilfmt as U
    key = (uid, day)
    if key in _fortune_cache:
        return _fortune_cache[key]
    t = U.parse_advice(await _fun_json(f"https://api.adviceslip.com/advice?t={uid}"))
    if not t:
        t = U.parse_quote(await _fun_json("https://api.quotable.kurokeita.dev/api/quotes/random"))
    if not t:
        t = U.parse_quote(await _fun_json("https://api.kanye.rest"))
    if t:
        if len(_fortune_cache) > 2000:
            _fortune_cache.clear()
        _fortune_cache[key] = t
    return t


async def probe_live() -> list[tuple[str, str]]:
    """Owner test: every live source -> (name, '✅ sample' or '❌ why'). Used by /livetest."""
    from utils import utilfmt as U
    srcs = [
        ("fact 1", "json", "https://uselessfacts.jsph.pl/api/v2/facts/random?language=en", U.parse_fact),
        ("fact 2", "json", "https://catfact.ninja/fact", U.parse_fact),
        ("fact 3", "json", "https://dog-api.kinduff.com/api/facts", U.parse_fact),
        ("fact 4", "json", "https://en.wikipedia.org/api/rest_v1/page/random/summary", U.parse_fact),
        ("riddle 1", "json", "https://riddles-api.vercel.app/random", U.parse_riddle),
        ("riddle 2", "json", "https://riddles-api-eight.vercel.app/logic", U.parse_riddle),
        ("riddle 3", "json", "https://riddles-api-eight.vercel.app/mystery", U.parse_riddle),
        ("truth 1", "json", "https://api.truthordarebot.xyz/v1/truth", U.parse_truth_dare),
        ("truth 2", "json", "https://api.truthordarebot.xyz/api/truth", U.parse_truth_dare),
        ("dare 1", "json", "https://api.truthordarebot.xyz/v1/dare", U.parse_truth_dare),
        ("dare 2", "json", "https://api.truthordarebot.xyz/api/dare", U.parse_truth_dare),
        ("joke 1", "json", "https://v2.jokeapi.dev/joke/Any", U.parse_joke),
        ("joke 2", "json", "https://icanhazdadjoke.com/", U.parse_joke),
        ("joke 3", "json", "https://api.chucknorris.io/jokes/random", U.parse_joke),
        ("joke 4", "json", "https://geek-jokes.sameerkumar.website/api?format=json", U.parse_joke),
        ("fortune 1", "json", "https://api.adviceslip.com/advice", U.parse_advice),
        ("fortune 2", "json", "https://api.quotable.kurokeita.dev/api/quotes/random", U.parse_quote),
        ("fortune 3", "json", "https://api.kanye.rest", U.parse_quote),
        ("trivia 1", "json", "https://opentdb.com/api.php?amount=1&type=multiple", U.parse_trivia_opentdb),
        ("trivia 2", "json", "https://the-trivia-api.com/v2/questions?limit=1&types=text_choice", U.parse_trivia_alt),
        ("wyr 1", "json", "https://api.truthordarebot.xyz/v1/wyr", U.parse_wyr),
        ("wyr 2", "json", "https://api.truthordarebot.xyz/api/wyr", U.parse_wyr),
        ("horoscope 1", "json", "https://horoscope-app-api.vercel.app/api/v1/get-horoscope/daily?day=TODAY&sign=Leo", U.parse_horoscope),
        ("horoscope 2", "html", "https://www.horoscope.com/us/horoscopes/general/horoscope-general-daily-today.aspx?sign=5", U.parse_horoscope_html),
        ("horoscope 3", "html", "https://www.ganeshaspeaks.com/horoscopes/daily-horoscope/leo/", U.parse_horoscope_ganesha),
        ("compliment 1", "json", "https://compliments-api.vercel.app/random", U.parse_compliment),
        ("compliment 2", "json", "https://compliments-api.vercel.app/", U.parse_compliment),
        ("words 1 (dictionary)", "json", "https://api.dictionaryapi.dev/api/v2/entries/en/hello", lambda d: "hello" if isinstance(d, list) and d else None),
        ("words 2 (datamuse)", "json", "https://api.datamuse.com/words?sp=?????&md=f&max=1000", lambda d: f"{len(d)} words" if isinstance(d, list) and len(d) > 100 else None),
        ("roast 1", "json", f"https://evilinsult.com/generate_insult.php?lang=en&type=json&t={time.time_ns()}", U.parse_roast),
        ("roast 2", "text", "https://insult.mattbas.org/api/insult", U.parse_roast_text),
        ("ip lookup", "json", "https://ipwho.is/8.8.8.8", lambda d: d.get("country") if isinstance(d, dict) and d.get("success") else None),
        ("domain (rdap)", "json", "https://rdap.org/domain/example.com", lambda d: d.get("ldhName") if isinstance(d, dict) else None),
        ("pincode", "json", "https://api.postalpincode.in/pincode/110001", lambda d: "ok" if isinstance(d, list) and d and d[0].get("Status") == "Success" else None),
        ("ifsc", "json", "https://ifsc.razorpay.com/SBIN0000691", lambda d: d.get("BANK") if isinstance(d, dict) else None),
        ("holidays", "json", "https://date.nager.at/api/v3/PublicHolidays/2026/IN", lambda d: f"{len(d)} days" if isinstance(d, list) and d else None),
        ("color name", "json", "https://www.thecolorapi.com/id?hex=ff5733", lambda d: ((d or {}).get("name") or {}).get("value") if isinstance(d, dict) else None),
        ("tv show", "json", "https://api.tvmaze.com/singlesearch/shows?q=lost", lambda d: d.get("name") if isinstance(d, dict) else None),
        ("cocktail", "json", "https://www.thecocktaildb.com/api/json/v1/1/search.php?s=margarita", lambda d: "ok" if isinstance(d, dict) and d.get("drinks") else None),
        ("iss", "json", "https://api.wheretheiss.at/v1/satellites/25544", lambda d: "ok" if isinstance(d, dict) and "latitude" in d else None),
        ("synonym", "json", "https://api.datamuse.com/words?rel_syn=happy&max=3", lambda d: f"{len(d)} words" if isinstance(d, list) and d else None),
        ("holidays india (calendar)", "text", "https://calendar.google.com/calendar/ical/en.indian%23holiday%40group.v.calendar.google.com/public/basic.ics", lambda d: "ok" if "BEGIN:VEVENT" in d else None),
        ("urban dictionary", "json", "https://api.urbandictionary.com/v0/define?term=lol", lambda d: "ok" if isinstance(d, dict) and d.get("list") else None),
        ("meme", "json", "https://meme-api.com/gimme", lambda d: d.get("subreddit") if isinstance(d, dict) and d.get("url") else None),
        ("github", "json", "https://api.github.com/users/torvalds", lambda d: d.get("login") if isinstance(d, dict) else None),
        ("name (agify)", "json", "https://api.agify.io?name=rahul", lambda d: d.get("age") if isinstance(d, dict) and d.get("age") else None),
        ("wandbox (/runcode)", "json", "https://wandbox.org/api/list.json", lambda d: f"{len(d)} compilers" if isinstance(d, list) and d else None),
    ]
    out = []
    for name, kind, url, parse in srcs:
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6), headers=_HEADERS) as s:
                async with s.get(url) as r:
                    if r.status != 200:
                        out.append((name, f"❌ HTTP {r.status}"))
                        continue
                    raw = await r.text()
            if kind == "json":
                try:
                    import json as _j
                    data = _j.loads(raw)
                except ValueError:
                    out.append((name, f"❌ not JSON: {raw[:60]!r}"))
                    continue
            else:
                data = raw
            got = parse(data)
            out.append((name, f"✅ {str(got)[:50]!r}" if got else f"❌ answer unusable (filtered or other shape): {raw[:90]!r}"))
        except Exception as e:  # noqa: BLE001
            out.append((name, f"❌ {type(e).__name__}: {str(e)[:60]}"))
    return out


async def free_json(url: str):
    """GET a keyless JSON API: parsed JSON; None when nothing was found (404 / 204 no content); raises on a real service problem."""
    async with aiohttp.ClientSession(timeout=_TIMEOUT, headers=_HEADERS) as s:
        async with s.get(url) as r:
            if r.status in (204, 404):
                return None
            if r.status != 200:
                log.info("GET %s -> HTTP %s", url.split("?")[0], r.status)
                raise RuntimeError(f"HTTP {r.status}")
            return await r.json(content_type=None)


async def free_text(url: str) -> str | None:
    async with aiohttp.ClientSession(timeout=_TIMEOUT, headers=_HEADERS) as s:
        async with s.get(url) as r:
            if r.status in (204, 404):
                return None
            if r.status != 200:
                raise RuntimeError(f"HTTP {r.status}")
            return await r.text()


async def fetch_bytes(url: str, limit: int = 8_000_000, total: float = 25) -> bytes | None:
    """Download a small file (cover, audio preview ...); None when missing or bigger than `limit`."""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=total), headers=_HEADERS) as s:
        async with s.get(url) as r:
            if r.status != 200 or int(r.headers.get("Content-Length") or 0) > limit:
                return None
            data = await r.read()
    return data if len(data) <= limit else None


# ---------------------------------------------------------------- free pictures (no key)
_IMG_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"RIFF", b"GIF8")
_IMG_TIMEOUT = aiohttp.ClientTimeout(total=75)
_PIC_TIMEOUT_SHORT = aiohttp.ClientTimeout(total=15)


def is_image(data: bytes | None) -> bool:
    return bool(data) and len(data) <= 12_000_000 and any(data.startswith(m) for m in _IMG_MAGIC)


async def _image_bytes(url: str, timeout: aiohttp.ClientTimeout) -> bytes | None:
    async with aiohttp.ClientSession(timeout=timeout, headers=_IMAGE_HEADERS) as s:
        async with s.get(url) as r:
            if r.status != 200:
                log.info("IMG %s -> HTTP %s", url.split("?")[0], r.status)
                return None
            data = await r.read()
    return data if is_image(data) else None


def imagine_urls(prompt: str, seed: int) -> list[str]:
    q = quote(prompt[:400], safe="")
    base = f"https://image.pollinations.ai/prompt/{q}?width=1024&height=1024&nologo=true&seed={seed}"
    return [base, base + "&model=turbo"]


async def _cloudflare_image(prompt: str) -> bytes | None:
    """Optional last backup: Cloudflare Workers AI (FLUX schnell) with the keys already used for chat. Free daily allowance."""
    acct = (os.getenv("CLOUDFLARE_ACCOUNT_ID", "") or "").strip()
    raw = ",".join(os.getenv(n, "") for n in ("CLOUDFLARE_API_KEYS", "CLOUDFLARE_API_KEY", "CLOUDFLARE_API_TOKEN"))
    keys = [k for k in raw.replace("\n", ",").replace(" ", ",").split(",") if k.strip()]
    if not acct or not keys:
        return None
    url = f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    random.shuffle(keys)
    for key in keys[:2]:
        try:
            async with aiohttp.ClientSession(timeout=_IMG_TIMEOUT) as s:
                async with s.post(url, json={"prompt": prompt[:2000], "steps": 6}, headers={"Authorization": f"Bearer {key}"}) as r:
                    if r.status != 200:
                        log.info("cloudflare image -> HTTP %s", r.status)
                        continue
                    data = await r.json(content_type=None)
            img = base64.b64decode(((data or {}).get("result") or {}).get("image") or "")
            if is_image(img):
                return img
        except Exception:
            log.info("cloudflare image failed", exc_info=True)
    return None


async def imagine(prompt: str) -> tuple[bytes, str] | None:
    """Free text-to-picture: Pollinations (no key) first, then Cloudflare FLUX if its keys are set. -> (image bytes, source) or None."""
    seed = random.randint(1, 10_000_000)
    for url in imagine_urls(prompt, seed):
        try:
            img = await _image_bytes(url, _IMG_TIMEOUT)
            if img:
                return img, "Pollinations"
        except Exception:
            log.info("pollinations failed", exc_info=True)
    img = await _cloudflare_image(prompt)
    return (img, "Cloudflare FLUX") if img else None


# ---------------------------------------------------------------- /runcode (Wandbox, free and keyless; Piston if PISTON_URL is set)
PISTON_URL = os.getenv("PISTON_URL", "")                 # your own Piston server (the public one is whitelist-only since 2026-02-15)
WANDBOX = "https://wandbox.org/api"
last_run_error = ""
_wb_list: tuple[float, list] = (0.0, [])


async def _wandbox_compilers() -> list:
    global _wb_list
    if _wb_list[1] and time.time() - _wb_list[0] < 6 * 3600:
        return _wb_list[1]
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15), headers=_HEADERS) as s:
        async with s.get(f"{WANDBOX}/list.json") as r:
            data = await r.json(content_type=None) if r.status == 200 else None
    if isinstance(data, list) and data:
        _wb_list = (time.time(), data)
    return _wb_list[1]


async def run_code(lang: str, code: str) -> dict | None:
    """Runs code on a free online runner and returns {compile, run} (see utilfmt.run_text). None = service problem (see last_run_error)."""
    global last_run_error
    from utils import utilfmt as U
    hdr = {"User-Agent": "EllaBot/1.0 (Telegram bot; code runner)"}
    try:
        if PISTON_URL:
            payload = {"language": lang, "version": "*", "files": [{"content": code}], "stdin": "", "run_timeout": 5000, "compile_timeout": 10000}
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25), headers=hdr) as s:
                async with s.post(PISTON_URL, json=payload) as r:
                    data = await r.json(content_type=None)
                    if r.status != 200:
                        last_run_error = f"Piston HTTP {r.status}: {str((data or {}).get('message', ''))[:150]}"
                        return {"_error": (data or {}).get("message", "")} if r.status == 400 else None
            last_run_error = ""
            return data if isinstance(data, dict) and "run" in data else None
        names = U.wandbox_candidates(await _wandbox_compilers(), lang)
        if not names:
            last_run_error = f"no Wandbox compiler for {lang}"
            return {"_error": f"I can't run {lang} here."}
        last = None
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30), headers=hdr) as s:
            for name in names[:3]:                          # a broken build on their side ("failed to exec") -> next one
                async with s.post(f"{WANDBOX}/compile.json", json={"compiler": name, "code": code}) as r:
                    data = await r.json(content_type=None) if r.status == 200 else None
                    if data is None:
                        last_run_error = f"Wandbox HTTP {r.status} ({name})"
                        log.warning("wandbox -> %s", last_run_error)
                        continue
                text = ((data.get("program_error") or "") + (data.get("compiler_error") or "")).lower() if isinstance(data, dict) else ""
                last = data
                if "failed to exec" in text or "catatonit" in text:
                    last_run_error = f"broken Wandbox build {name}"
                    continue
                last_run_error = ""
                return U.wandbox_to_piston(data)
        return U.wandbox_to_piston(last) if isinstance(last, dict) else None
    except Exception as e:
        last_run_error = f"{type(e).__name__}: {str(e)[:150]}"
        log.warning("code runner failed: %s", last_run_error)
        return None


async def probe_extra() -> list[tuple[str, str]]:
    """Owner test, part 2: the keyed / account based services (/dl engines, /getsong accounts). Never prints a token or session."""
    import os
    out: list[tuple[str, str]] = []
    # ---- Apify tokens
    from services import insta as I
    toks = I._apify_tokens()
    if not toks:
        out.append(("apify (/dl)", "➖ no APIFY_TOKEN / APIFY_TOKENS set"))
    for n, t in enumerate(toks, 1):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
                async with s.get("https://api.apify.com/v2/users/me/limits", headers={"Authorization": f"Bearer {t}"}) as r:
                    if r.status != 200:
                        out.append((f"apify token {n}", f"❌ HTTP {r.status}"))
                        continue
                    d = (await r.json(content_type=None)).get("data") or {}
            used = (d.get("current") or {}).get("monthlyUsageUsd")
            cap = (d.get("limits") or {}).get("maxMonthlyUsageUsd")
            out.append((f"apify token {n}", f"✅ ${used:.2f} of ${cap:.2f} used this month" if isinstance(used, (int, float)) and isinstance(cap, (int, float)) else "✅ token works"))
        except Exception as e:  # noqa: BLE001
            out.append((f"apify token {n}", f"❌ {type(e).__name__}: {str(e)[:60]}"))
    # ---- /dl free fast APIs (no key/session); every other site uses yt-dlp
    out.append(("dl free apis", "✅ TikTok (TikWM) + X (FxTwitter), yt-dlp fallback"))
    # ---- unified music API (mini app "More songs"): runs inside the mini-app container, so ask the mini app; UNIFIED_API (own service) is used when set
    ub = [x.strip().rstrip("/") for x in re.split(r"[,\s]+", os.environ.get("UNIFIED_API", "").strip().strip("\"'").lstrip("=")) if x.strip().startswith("http")]
    mini = os.environ.get("ELLA_GAMING_URL", "").strip().rstrip("/")
    try:
        d = None
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
            if ub:
                async with s.get(ub[0] + "/search", params={"q": "kesariya", "source": "all", "limit": "5"}) as r:
                    d = {"enabled": True, "sources": (await r.json(content_type=None)).get("sources") or []}
            elif mini.startswith("http"):
                async with s.get(mini + "/api/unified/health") as r:
                    d = await r.json(content_type=None)
        if d is None:
            out.append(("unified music API", "➖ ELLA_GAMING_URL not set on the bot, cannot ask the mini app"))
        elif not d.get("enabled"):
            out.append(("unified music API", "❌ switched off in the mini app (node missing or UNIFIED_SIDECAR=0)"))
        elif d.get("error"):
            out.append(("unified music API", f"❌ {d['error']}"))
        else:
            srcs = d.get("sources") or []
            good = [f"{x['source']} {x.get('count', 0)}" for x in srcs if x.get("ok") and x.get("count")]
            bad = [str(x["source"]) for x in srcs if not x.get("ok") or not x.get("count")]
            out.append(("unified music API", ("✅ " if good else "❌ ") + (", ".join(good) or "no source returned songs") + (f" · down/empty: {', '.join(bad)}" if bad else "")))
    except Exception as e:  # noqa: BLE001
        out.append(("unified music API", f"❌ {type(e).__name__}: {str(e)[:60]}"))
    # ---- YT Music source of the mini app (cookies in the mini app's YT_COOKIES variable)
    try:
        if mini.startswith("http"):
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=45)) as s2:
                async with s2.get(mini + "/api/ytmusic/health") as r:
                    yd = await r.json(content_type=None)
            if not yd.get("enabled"):
                out.append(("YT Music (mini app)", "➖ off: set YT_COOKIES on the mini-app service"))
            elif yd.get("ok"):
                out.append(("YT Music (mini app)", f"✅ cookies work ({yd.get('count', 0)} songs)"))
            elif yd.get("expired"):
                out.append(("YT Music (mini app)", "❌ cookies expired: paste fresh cookies into YT_COOKIES and redeploy the mini app"))
            else:
                out.append(("YT Music (mini app)", f"❌ {str(yd.get('error') or 'no songs')[:80]}"))
    except Exception as e:  # noqa: BLE001
        out.append(("YT Music (mini app)", f"❌ {type(e).__name__}: {str(e)[:60]}"))
    # ---- /getsong (JioSaavn)
    try:
        from services import getsong as G
        songs = await G.search("kesariya")
        out.append(("getsong (JioSaavn)", f"✅ {songs[0]['title'][:40]!r}" if songs else "❌ no result (the API is down or its answer changed)"))
    except Exception as e:  # noqa: BLE001
        out.append(("getsong (JioSaavn)", f"❌ {type(e).__name__}: {str(e)[:60]}"))
    return out
