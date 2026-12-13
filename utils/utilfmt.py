"""Pure formatting for /uv /forecast /news (no network, no Telegram)."""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from urllib.parse import urlparse

_WMO = {0: "☀️ Clear", 1: "🌤 Mostly clear", 2: "⛅ Partly cloudy", 3: "☁️ Overcast", 45: "🌫 Fog", 48: "🌫 Fog", 51: "🌦 Light drizzle", 53: "🌦 Drizzle", 55: "🌧 Heavy drizzle",
        56: "🌧 Freezing drizzle", 57: "🌧 Freezing drizzle", 61: "🌦 Light rain", 63: "🌧 Rain", 65: "🌧 Heavy rain", 66: "🌧 Freezing rain", 67: "🌧 Freezing rain",
        71: "🌨 Light snow", 73: "🌨 Snow", 75: "❄️ Heavy snow", 77: "❄️ Snow grains", 80: "🌦 Showers", 81: "🌧 Showers", 82: "⛈ Violent showers",
        85: "🌨 Snow showers", 86: "❄️ Snow showers", 95: "⛈ Thunderstorm", 96: "⛈ Thunderstorm + hail", 99: "⛈ Thunderstorm + hail"}


def place_name(g: dict) -> str:
    return ", ".join(x for x in dict.fromkeys(str(g.get(k)) for k in ("name", "admin1", "country") if g.get(k)))


def uv_level(v: float) -> tuple[str, str]:
    if v < 3:
        return "🟢 Low", "No protection needed."
    if v < 6:
        return "🟡 Moderate", "Sunscreen and a cap if you stay out long."
    if v < 8:
        return "🟠 High", "Sunscreen SPF 30+, sunglasses, shade at noon."
    if v < 11:
        return "🔴 Very high", "Avoid the sun 11am-3pm, SPF 50+, cover up."
    return "🟣 Extreme", "Stay indoors at midday. Unprotected skin burns in minutes."


def uv_text(place: str, data: dict) -> str | None:
    d = (data or {}).get("daily") or {}
    vals = d.get("uv_index_max") or []
    if not vals or vals[0] is None:
        return None
    v = float(vals[0])
    lvl, tip = uv_level(v)
    return f"🕶 <b>UV index - {html.escape(place)}</b>\nToday's peak: <b>{v:.1f}</b> {lvl}\n{tip}"


def _day(s: str) -> str:
    try:
        return datetime.strptime(s, "%Y-%m-%d").strftime("%a %d %b")
    except ValueError:
        return s


def _n(x, nd=0, unit=""):
    return "-" if x is None else f"{x:.{nd}f}{unit}"


def forecast_text(place: str, data: dict) -> str | None:
    d = (data or {}).get("daily") or {}
    days = d.get("time") or []
    if not days:
        return None
    g = lambda k, i: (d.get(k) or [None] * len(days))[i]          # noqa: E731
    out = [f"🌦 <b>7-day forecast - {html.escape(place)}</b>"]
    for i, day in enumerate(days[:7]):
        wc = g("weather_code", i)
        out.append(f"\n<b>{_day(day)}</b> {_WMO.get(int(wc), '🌡') if wc is not None else ''}\n"
                   f"🌡 {_n(g('temperature_2m_min', i))}° - {_n(g('temperature_2m_max', i))}°C · "
                   f"🌧 {_n(g('precipitation_probability_max', i), 0, '%')} ({_n(g('precipitation_sum', i), 1, ' mm')}) · "
                   f"💨 {_n(g('wind_speed_10m_max', i), 0, ' km/h')}")
    return "\n".join(out)


def parse_rss(xml_bytes: bytes, limit: int = 8) -> list[tuple[str, str]]:
    """RSS 2.0 -> [(title, link)] (http/https links only)."""
    if len(xml_bytes) > 2_000_000:
        return []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return []
    out = []
    for it in root.iter("item"):
        t = re.sub(r"\s+", " ", (it.findtext("title") or "")).strip()
        l = (it.findtext("link") or "").strip()
        if t and urlparse(l).scheme in ("http", "https"):
            out.append((t, l))
        if len(out) >= limit:
            break
    return out


def news_text(topic: str, items: list[tuple[str, str]]) -> str | None:
    if not items:
        return None
    lines = [f"📰 <b>News - {html.escape(topic[:40])}</b>\n"]
    for t, l in items:
        lines.append(f"• <a href=\"{html.escape(l, quote=True)}\">{html.escape(t[:160])}</a>")
    return "\n".join(lines)


# ---------------------------------------------------------------- live fun content (fact / riddle / horoscope)
def _clean(s, limit: int) -> str:
    return re.sub(r"\s+", " ", html.unescape(str(s or ""))).strip()[:limit]


_BAD = re.compile(r"\b(fuck\w*|shit\w*|bastard\w*|bitch\w*|asshole\w*|dick\w*|cock\w*|pussy|slut\w*|whore\w*|cunt\w*|nude|naked|sex\w*|porn\w*|rape\w*|nigg\w*|fag\w*|damn\w*|crap|piss\w*|drunk|kill yourself)\b", re.I)


def _ok(t: str) -> str | None:
    """Live text from the web goes into group chats: drop anything rude or adult (the bot then uses its own lines)."""
    return None if not t or _BAD.search(t) else t


def parse_fact(d) -> str | None:
    t = _clean(d.get("text") if isinstance(d, dict) else "", 400)
    return _ok(t) if len(t) >= 15 else None


def parse_riddle(d) -> tuple[str, str] | None:
    """(question, answer); only short answers, so a typed answer can match."""
    if not isinstance(d, dict):
        return None
    q, a = _clean(d.get("riddle"), 400), _clean(d.get("answer"), 80)
    return (q, a) if len(q) >= 15 and 0 < len(a) <= 40 and _ok(q) and _ok(a) else None


def parse_horoscope(d) -> str | None:
    dd = d.get("data") if isinstance(d, dict) and isinstance(d.get("data"), dict) else {}
    t = _clean(dd.get("horoscope_data") or dd.get("horoscope"), 700)
    return _ok(t) if len(t) >= 30 else None


_RISKY = re.compile(r"\b(gender|boy|girl|boyfriend|girlfriend|opposite sex|clothes|clothing|underwear|bra|panties|shirt off|strip\w*|undress\w*|kiss\w*|lick\w*|make ?out|twerk\w*|lap|body|bodies|breast\w*|butt|booty|hot|sexy|alcohol|beer|vodka|wine|shots?|smok\w*|cigarette\w*|vape\w*|weed|drug\w*|hook ?up|dating|date|ex|crush|virgin\w*|pregnan\w*|religion|politic\w*|suicid\w*|die|death)\b", re.I)


def parse_truth_dare(d) -> str | None:
    """Truth/dare for a group of all ages: the usual filter plus anything about gender, clothes, body, kissing, drinking, dating, religion..."""
    t = _clean(d.get("question") if isinstance(d, dict) else "", 300)
    return _ok(t) if len(t) >= 10 and not _RISKY.search(t) else None


def parse_joke(d) -> str | None:
    if not isinstance(d, dict):
        return None
    if d.get("error") or d.get("type") == "single":
        t = _clean(d.get("joke"), 500)
        return _ok(t) if len(t) >= 10 and not d.get("error") else None
    s, p = _clean(d.get("setup") or d.get("setup"), 300), _clean(d.get("punchline") or d.get("delivery"), 300)
    return _ok(f"{s}\n\n{p}") if len(s) >= 8 and len(p) >= 2 else None


def parse_advice(d) -> str | None:
    t = _clean(((d or {}).get("slip") or {}).get("advice") if isinstance(d, dict) and isinstance(d.get("slip"), dict) else "", 300)
    return _ok(t) if len(t) >= 10 else None


def parse_horoscope_alt(d) -> str | None:
    t = _clean(d.get("horoscope") if isinstance(d, dict) else "", 700)
    return _ok(t) if len(t) >= 30 else None
