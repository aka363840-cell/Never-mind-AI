"""Pure helpers for the free web tools (no network, no Telegram): parsing, URLs and formatting."""
from __future__ import annotations

import html
import re
from urllib.parse import quote, urlparse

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


# ------------------------------------------------------------------ free web tools (no API key)
def valid_http_url(url: str) -> bool:
    """A real http(s) link with a host, short enough for /read."""
    u = (url or "").strip()
    if not u or len(u) > 2000 or any(ch.isspace() for ch in u):
        return False
    try:
        p = urlparse(u)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and bool(p.netloc)


def weather_geocode_url(city: str) -> str:
    return "https://geocoding-api.open-meteo.com/v1/search?name=" + quote((city or "").strip(), safe="") + "&count=1"


def weather_url(lat, lon) -> str:
    return f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current_weather=true"


def wiki_url(topic: str) -> str:
    return "https://en.wikipedia.org/api/rest_v1/page/summary/" + quote((topic or "").strip().replace(" ", "_"), safe="")


def qr_url(text: str) -> str:
    return "https://api.qrserver.com/v1/create-qr-code/?size=300x300&data=" + quote(text or "", safe="")


def shorten_url(url: str) -> str:
    return "https://is.gd/create.php?format=simple&url=" + quote((url or "").strip(), safe="")


def is_short_link(text: str) -> bool:
    return (text or "").strip().startswith(("https://is.gd/", "http://is.gd/"))


def tts_url(text: str, lang: str = "en") -> str:
    return ("https://translate.google.com/translate_tts?ie=UTF-8&client=tw-ob&tl="
            + quote((lang or "en").strip(), safe="") + "&q=" + quote(text or "", safe=""))


def is_mp3(data: bytes) -> bool:
    return bool(data) and (data.startswith(b"ID3") or (len(data) > 1 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0))


def jina_url(url: str) -> str:
    # Keep URL syntax intact for Jina, but encode spaces / non-ASCII / unsafe characters.
    return "https://r.jina.ai/" + quote((url or "").strip(), safe=":/?#[]@!$&'()*+,;=%")


_WMO = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Dense drizzle",
    56: "Freezing drizzle", 57: "Dense freezing drizzle",
    61: "Slight rain", 63: "Rain", 65: "Heavy rain",
    66: "Freezing rain", 67: "Heavy freezing rain",
    71: "Slight snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Slight rain showers", 81: "Rain showers", 82: "Violent rain showers",
    85: "Slight snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Thunderstorm with heavy hail",
}


def weather_text(d: dict) -> str:
    name = str(d.get("name") or "?")
    admin = str(d.get("admin") or "")
    country = str(d.get("country") or "")
    place = ", ".join(x for x in (name, admin if admin and admin != name else "", country) if x)
    temp, wind, code = d.get("temperature"), d.get("windspeed"), d.get("weathercode")
    t = f"{temp:g}°C" if isinstance(temp, (int, float)) else "?"
    w = f"{wind:g} km/h" if isinstance(wind, (int, float)) else "?"
    label = _WMO.get(code, "Current weather")
    return f"🌦 <b>{html.escape(place)}</b>\n<b>{t}</b> · {html.escape(label)}\n💨 Wind: <b>{w}</b>"


def wiki_text(data: dict) -> str | None:
    if not isinstance(data, dict):
        return None
    raw = str(data.get("extract") or "").strip()
    if not raw:
        return None
    extract = raw[:3500] + ("…" if len(raw) > 3500 else "")
    title = str(data.get("title") or "Wikipedia")
    out = f"📚 <b>{html.escape(title)}</b>\n\n{html.escape(extract)}"
    cu = data.get("content_urls")
    page = ((cu or {}).get("desktop") or {}).get("page") if isinstance(cu, dict) else None
    if page:
        out += f"\n\n<a href=\"{html.escape(str(page), quote=True)}\">Read on Wikipedia</a>"
    return out[:4000]


def clean_reader_text(text: str) -> str:
    """Drop Jina's small metadata preamble when it is present."""
    t = (text or "").strip()
    if not t:
        return ""
    lines = t.splitlines()
    for i, line in enumerate(lines[:40]):
        if line.strip().lower() in ("markdown content:", "markdown content"):
            t = "\n".join(lines[i + 1:]).strip()
            break
    return t


def chunks(text: str, limit: int = 4000) -> list[str]:
    """Split long text into Telegram-sized pieces, preferring line breaks then spaces."""
    t = (text or "").strip()
    limit = max(1, int(limit))
    out: list[str] = []
    while len(t) > limit:
        cut = t.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = t.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        out.append(t[:cut].rstrip())
        t = t[cut:].lstrip("\n")
    if t:
        out.append(t)
    return out
