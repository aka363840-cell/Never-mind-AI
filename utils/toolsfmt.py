"""Pure helpers for the free web tools (no network, no Telegram): parsing, URLs and formatting."""
from __future__ import annotations

import html
import re
from datetime import datetime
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


def wiki_api_url(topic: str) -> str:
    return ("https://en.wikipedia.org/w/api.php?action=query&format=json&prop=extracts"
            "&explaintext=1&redirects=1&titles=" + quote((topic or "").strip(), safe=""))


def wiki_page_url(title: str) -> str:
    return "https://en.wikipedia.org/wiki/" + quote((title or "").strip().replace(" ", "_"), safe="/")


def onthisday_url(month: int, day: int, kind: str = "selected") -> str:
    return f"https://api.wikimedia.org/feed/v1/wikipedia/en/onthisday/{kind}/{month:02d}/{day:02d}"


def onthisday_text(day_label: str, events: list, limit: int = 6) -> str | None:
    if not events:
        return None
    lines = [f"📅 <b>On this day — {html.escape(day_label)}</b>\n"]
    for ev in events[:limit]:
        if not isinstance(ev, dict):
            continue
        text = re.sub(r"<[^>]+>", " ", str(ev.get("text") or ""))
        text = re.sub(r"\s+", " ", html.unescape(text)).strip()
        if not text:
            continue
        text = text[:420] + ("…" if len(text) > 420 else "")
        year = ev.get("year")
        line = f"• <b>{year}</b> — {html.escape(text)}" if year else f"• {html.escape(text)}"
        pages = ev.get("pages") or []
        if isinstance(pages, list) and pages and isinstance(pages[0], dict):
            cu = pages[0].get("content_urls") or {}
            page = ((cu.get("desktop") or {}).get("page") if isinstance(cu, dict) else None)
            if page:
                line += f' <a href="{html.escape(str(page), quote=True)}">read</a>'
        lines.append(line)
    return "\n".join(lines)[:4000] if len(lines) > 1 else None


def _drug_value(data: dict, key: str) -> str:
    v = data.get(key)
    if isinstance(v, list):
        v = " ".join(str(x) for x in v if x)
    if not v:
        return ""
    v = re.sub(r"<[^>]+>", " ", html.unescape(str(v)))
    return re.sub(r"\s+", " ", v).strip()


def _strip_label(v: str, pattern: str) -> str:
    return re.sub(pattern, "", v, count=1, flags=re.I).strip()


def drug_text(data: dict) -> str | None:
    if not isinstance(data, dict):
        return None
    fda = data.get("openfda") if isinstance(data.get("openfda"), dict) else {}
    brand = _drug_value(fda, "brand_name") or _drug_value(data, "brand_name")
    generic = _drug_value(fda, "generic_name") or _drug_value(data, "generic_name")
    active = _strip_label(_drug_value(data, "active_ingredient"),
                          r"^active ingredients?\s*(?:\([^)]*\))?\s*[:\-]?\s*")
    purpose = _strip_label(_drug_value(data, "purpose"), r"^purpose\s*[:\-]?\s*")
    boxed = _drug_value(data, "boxed_warning")
    warning = boxed or _strip_label(_drug_value(data, "warnings"), r"^warnings?\s*[:\-]?\s*")
    usage = _drug_value(data, "indications_and_usage")
    if not any((brand, generic, active, purpose, warning, usage)):
        return None
    lines = [f"💊 <b>{html.escape((brand or generic or 'Drug label')[:120])}</b>"]
    if generic and generic != brand:
        lines.append(f"Generic: {html.escape(generic[:180])}")
    if active:
        lines += ["", f"🧪 <b>Active ingredients:</b> {html.escape(active[:500])}"]
    if purpose:
        lines += ["", f"🎯 <b>Purpose:</b> {html.escape(purpose[:400])}"]
    if warning:
        lines += ["", f"⚠️ <b>FDA warning:</b>\n{html.escape(warning[:900])}"]
    if usage:
        lines += ["", f"📖 <b>Usage:</b>\n{html.escape(usage[:700])}"]
    lines += ["", "<i>Source: OpenFDA (US FDA label). Not medical advice.</i>"]
    return "\n".join(lines)[:4000]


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


def air_url(lat, lon) -> str:
    return (f"https://air-quality-api.open-meteo.com/v1/air-quality?latitude={lat}&longitude={lon}"
            "&current=pm10,pm2_5,carbon_monoxide,nitrogen_dioxide,sulphur_dioxide,ozone,us_aqi,european_aqi&timezone=auto")


def sun_url(lat, lon) -> str:
    return (f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
            "&daily=sunrise,sunset&timezone=auto&forecast_days=1")


def crypto_search_url(query: str) -> str:
    return "https://api.coingecko.com/api/v3/search?query=" + quote((query or "").strip(), safe="")


def crypto_price_url(coin_id: str) -> str:
    return ("https://api.coingecko.com/api/v3/simple/price?ids=" + quote((coin_id or "").strip(), safe="")
            + "&vs_currencies=usd&include_24hr_change=true&include_market_cap=true")


def country_list_url() -> str:
    return "https://api.worldbank.org/v2/country?format=json&per_page=400"


def country_indicator_url(iso3: str, indicator: str) -> str:
    return (f"https://api.worldbank.org/v2/country/{quote((iso3 or '').strip(), safe='')}"
            f"/indicator/{quote((indicator or '').strip(), safe='')}?format=json&per_page=1&mrnev=1")


def pokemon_url(name: str) -> str:
    return "https://pokeapi.co/api/v2/pokemon/" + quote((name or "").strip().lower().replace(" ", "-"), safe="")


ANILIST_URL = "https://graphql.anilist.co"


def book_url(query: str) -> str:
    return "https://openlibrary.org/search.json?q=" + quote((query or "").strip(), safe="") + "&limit=1"


def recipe_url(query: str) -> str:
    return "https://www.themealdb.com/api/json/v1/1/search.php?s=" + quote((query or "").strip(), safe="")


def earthquake_url() -> str:
    return "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson"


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


def _place(name, admin="", country="") -> str:
    parts = [str(name or "?")]
    for x in (admin, country):
        x = str(x or "")
        if x and x not in parts:
            parts.append(x)
    return ", ".join(parts)


def _num(v, digits: int = 1) -> str:
    return f"{v:,.{digits}f}" if isinstance(v, (int, float)) else "?"


def _aqi_label(v, eu: bool = False) -> str:
    if not isinstance(v, (int, float)):
        return ""
    if eu:
        for limit, label in ((20, "Good"), (40, "Fair"), (60, "Moderate"), (80, "Poor"), (100, "Very poor")):
            if v <= limit:
                return label
        return "Extremely poor"
    for limit, label in ((50, "Good"), (100, "Moderate"), (150, "Unhealthy for sensitive groups"),
                         (200, "Unhealthy"), (300, "Very unhealthy")):
        if v <= limit:
            return label
    return "Hazardous"


def air_text(d: dict) -> str | None:
    if not isinstance(d, dict):
        return None
    c, u = d.get("current") or {}, d.get("units") or {}
    out = [f"🌬 <b>Air quality — {html.escape(_place(d.get('name'), d.get('admin'), d.get('country')))}</b>"]
    if d.get("time"):
        out.append(f"<i>{html.escape(str(d['time']).replace('T', ' '))}</i>")
    us, eu = c.get("us_aqi"), c.get("european_aqi")
    if isinstance(us, (int, float)):
        out.append(f"US AQI: <b>{_num(us, 0)}</b> · {_aqi_label(us)}")
    if isinstance(eu, (int, float)):
        out.append(f"EU AQI: <b>{_num(eu, 0)}</b> · {_aqi_label(eu, eu=True)}")
    for key, label in (("pm2_5", "PM2.5"), ("pm10", "PM10"), ("ozone", "Ozone"),
                       ("nitrogen_dioxide", "NO₂"), ("sulphur_dioxide", "SO₂"), ("carbon_monoxide", "CO")):
        v = c.get(key)
        if isinstance(v, (int, float)):
            out.append(f"{label}: {_num(v)} {html.escape(str(u.get(key, 'μg/m³')))}")
    out.append("<i>Source: Open-Meteo</i>")
    return "\n".join(out)[:4000]


def _clock(s) -> str:
    try:
        return datetime.strptime(str(s), "%Y-%m-%dT%H:%M").strftime("%H:%M")
    except (TypeError, ValueError):
        return "—"


def _day_len(a, b) -> str:
    try:
        x, y = datetime.strptime(str(a), "%Y-%m-%dT%H:%M"), datetime.strptime(str(b), "%Y-%m-%dT%H:%M")
        mins = int((y - x).total_seconds() // 60)
        return f"{mins // 60}h {mins % 60:02d}m"
    except (TypeError, ValueError):
        return "—"


def sun_text(d: dict) -> str | None:
    if not isinstance(d, dict):
        return None
    date = str(d.get("date") or "")
    try:
        date = datetime.strptime(date, "%Y-%m-%d").strftime("%d %b %Y")
    except ValueError:
        pass
    rise, sett = d.get("sunrise"), d.get("sunset")
    out = [f"🌅 <b>Sun — {html.escape(_place(d.get('name'), d.get('admin'), d.get('country')))}</b>",
           f"📅 {html.escape(date)}",
           f"Sunrise: <b>{_clock(rise)}</b>",
           f"Sunset: <b>{_clock(sett)}</b>",
           f"Day length: <b>{_day_len(rise, sett)}</b>",
           "<i>Source: Open-Meteo</i>"]
    return "\n".join(out)


def clock_text(d: dict) -> str | None:
    if not isinstance(d, dict):
        return None
    out = [f"🕒 <b>{html.escape(_place(d.get('name'), d.get('admin'), d.get('country')))}</b>",
           f"Local time: <b>{html.escape(str(d.get('local') or '—'))}</b>",
           f"Date: {html.escape(str(d.get('date') or '—'))}",
           f"UTC: {html.escape(str(d.get('utc') or '—'))}",
           f"Zone: <code>{html.escape(str(d.get('timezone') or '—'))}</code>"]
    if d.get("offset"):
        out.append(f"Offset: {html.escape(str(d['offset']))}")
    out.append("<i>Source: Open-Meteo geocoding + IANA timezone</i>")
    return "\n".join(out)


def _money(v) -> str:
    if not isinstance(v, (int, float)):
        return "?"
    if v >= 1:
        return f"${v:,.2f}"
    return f"${v:,.8f}".rstrip("0").rstrip(".")


def _big(v) -> str:
    if not isinstance(v, (int, float)):
        return "?"
    for size, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if abs(v) >= size:
            return f"${v / size:,.2f}{suffix}"
    return f"${v:,.0f}"


def crypto_text(d: dict) -> str | None:
    if not isinstance(d, dict) or not d.get("id"):
        return None
    out = [f"🪙 <b>{html.escape(str(d.get('name') or '?'))} ({html.escape(str(d.get('symbol') or '?'))})</b>",
           f"Price: <b>{_money(d.get('price'))}</b>"]
    ch = d.get("change")
    if isinstance(ch, (int, float)):
        out.append(f"24h: {'📈' if ch >= 0 else '📉'} <b>{ch:+.2f}%</b>")
    if isinstance(d.get("market_cap"), (int, float)):
        out.append(f"Market cap: {_big(d['market_cap'])}")
    out.append(f"🔗 https://www.coingecko.com/en/coins/{quote(str(d['id']), safe='')}")
    out.append("<i>Source: CoinGecko</i>")
    return "\n".join(out)


def _flag(iso2) -> str:
    s = str(iso2 or "").upper()
    return "".join(chr(ord(ch) + 127397) for ch in s) if len(s) == 2 and s.isalpha() else "🌍"


def country_text(d: dict) -> str | None:
    if not isinstance(d, dict) or not d.get("name"):
        return None
    out = [f"{_flag(d.get('iso2'))} <b>{html.escape(str(d['name']))}</b>"]
    if d.get("capital"):
        out.append(f"🏛 Capital: <b>{html.escape(str(d['capital']))}</b>")
    if d.get("region"):
        out.append(f"🌍 Region: {html.escape(str(d['region']))}")
    if d.get("income"):
        out.append(f"💰 Income: {html.escape(str(d['income']))}")
    if isinstance(d.get("population"), (int, float)):
        year = f" ({d['pop_year']})" if d.get("pop_year") else ""
        out.append(f"👥 Population: <b>{_num(d['population'], 0)}</b>{year}")
    if isinstance(d.get("area"), (int, float)):
        year = f" ({d['area_year']})" if d.get("area_year") else ""
        out.append(f"📐 Area: <b>{_num(d['area'], 0)} km²</b>{year}")
    out.append("<i>Source: World Bank</i>")
    return "\n".join(out)


_STATS = {"hp": "HP", "attack": "Atk", "defense": "Def", "special-attack": "SpA", "special-defense": "SpD", "speed": "Spe"}


def pokemon_text(d: dict) -> str | None:
    if not isinstance(d, dict) or not d.get("name"):
        return None
    name = str(d["name"]).replace("-", " ").title()
    out = [f"⚡ <b>{html.escape(name)}</b>  <code>#{int(d.get('id') or 0):03d}</code>"]
    types = [str(t).title() for t in (d.get("types") or [])]
    if types:
        out.append("Type: " + html.escape(" / ".join(types)))
    if d.get("height_m") is not None and d.get("weight_kg") is not None:
        out.append(f"Height: <b>{d['height_m']:.1f} m</b> · Weight: <b>{d['weight_kg']:.1f} kg</b>")
    ab = []
    for a in (d.get("abilities") or []):
        if isinstance(a, (tuple, list)):
            nm, hidden = a[0], (a[1] if len(a) > 1 else False)
        else:
            nm, hidden = a.get("name"), a.get("hidden")
        if nm:
            ab.append(html.escape(str(nm).replace("-", " ").title()) + (" (hidden)" if hidden else ""))
    if ab:
        out.append("Abilities: " + ", ".join(ab))
    stats = d.get("stats") or {}
    bits = [f"{_STATS.get(k, k)} {int(v)}" for k, v in stats.items() if isinstance(v, (int, float))]
    if bits:
        out.append("Base stats: " + " · ".join(bits) + (f" · Total {int(d['total'])}" if isinstance(d.get("total"), (int, float)) else ""))
    out.append("<i>Source: PokéAPI</i>")
    return "\n".join(out)[:4000]


def _clean_html(s) -> str:
    s = re.sub(r"(?i)<br\s*/?>", "\n", str(s or ""))
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


_ANIME_STATUS = {"FINISHED": "Finished", "RELEASING": "Airing", "NOT_YET_RELEASED": "Upcoming",
                 "CANCELLED": "Cancelled", "HIATUS": "Hiatus"}


def anime_text(d: dict) -> str | None:
    if not isinstance(d, dict) or not d.get("title"):
        return None
    title = d["title"]
    year = f" ({d['year']})" if d.get("year") else ""
    out = [f"🎬 <b>{html.escape(str(title))}</b>{year}"]
    meta = []
    if isinstance(d.get("score"), (int, float)):
        meta.append(f"⭐ {int(d['score'])}/100")
    if d.get("episodes"):
        meta.append(f"📺 {int(d['episodes'])} episodes")
    if d.get("status"):
        meta.append("✅ " + _ANIME_STATUS.get(str(d["status"]), str(d["status"]).title()))
    if meta:
        out.append(" · ".join(meta))
    if d.get("genres"):
        out.append("Genres: " + html.escape(", ".join(str(g) for g in d["genres"])))
    desc = _clean_html(d.get("description"))
    if desc:
        out.append("\n" + html.escape(desc[:700] + ("…" if len(desc) > 700 else "")))
    if d.get("url"):
        out.append(f"\n🔗 {html.escape(str(d['url']))}")
    out.append("<i>Source: AniList</i>")
    return "\n".join(out)[:4000]


def book_text(d: dict) -> str | None:
    if not isinstance(d, dict) or not d.get("title"):
        return None
    out = [f"📚 <b>{html.escape(str(d['title']))}</b>"]
    if d.get("authors"):
        out.append("Author: " + html.escape(", ".join(str(a) for a in d["authors"][:3])))
    meta = []
    if d.get("year"):
        meta.append(f"First published: {d['year']}")
    if d.get("pages"):
        meta.append(f"{d['pages']} pages")
    if meta:
        out.append(" · ".join(meta))
    if d.get("url"):
        out.append(f"🔗 {html.escape(str(d['url']))}")
    out.append("<i>Source: Open Library</i>")
    return "\n".join(out)


def recipe_text(d: dict) -> str | None:
    if not isinstance(d, dict) or not d.get("name"):
        return None
    out = [f"🍽 <b>{html.escape(str(d['name']))}</b>"]
    meta = [x for x in (d.get("category"), d.get("area")) if x]
    if meta:
        out.append(" · ".join(html.escape(str(x)) for x in meta))
    ings = d.get("ingredients") or []
    if ings:
        out.append("\n<b>Ingredients</b>")
        out.extend("• " + html.escape(str(x)) for x in ings[:15])
        if len(ings) > 15:
            out.append("• …")
    steps = re.sub(r"\s*\r?\n\s*", "\n", str(d.get("instructions") or "")).strip()
    if steps:
        out.append("\n<b>Steps</b>\n" + html.escape(steps[:700] + ("…" if len(steps) > 700 else "")))
    if d.get("url"):
        out.append(f"\n🔗 {html.escape(str(d['url']))}")
    out.append("<i>Source: TheMealDB</i>")
    return "\n".join(out)[:4000]


def _mag_emoji(m) -> str:
    if not isinstance(m, (int, float)):
        return "⚪"
    if m >= 7:
        return "🔴"
    if m >= 5:
        return "🟠"
    if m >= 3:
        return "🟡"
    return "🟢"


def earthquake_text(d: dict) -> str | None:
    if not isinstance(d, dict):
        return None
    quakes = d.get("quakes") or []
    out = ["🌍 <b>Latest earthquakes (past 24h)</b>", f"Total: <b>{d.get('count', len(quakes))}</b>"]
    if not quakes:
        out.append("\nNo earthquakes recorded in the past 24 hours.")
        return "\n".join(out)
    for i, q in enumerate(quakes[:5], 1):
        mag = q.get("mag")
        mag_s = f"{mag:.1f}" if isinstance(mag, (int, float)) else "?"
        out.append(f"\n{i}. {_mag_emoji(mag)} <b>M {mag_s}</b> — {html.escape(str(q.get('place') or 'Unknown'))}")
        if q.get("time"):
            out.append(f"   {html.escape(str(q['time']))}")
    out.append("\n🔗 https://earthquake.usgs.gov/earthquakes/map/")
    out.append("<i>Source: USGS</i>")
    return "\n".join(out)[:4000]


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


def wiki_full_chunks(data: dict, limit: int = 3800, max_chars: int = 100000) -> list[str] | None:
    if not isinstance(data, dict):
        return None
    raw = str(data.get("extract") or "").strip()
    if not raw:
        return None
    title = str(data.get("title") or "Wikipedia")
    clipped = raw[:max_chars] + ("…" if len(raw) > max_chars else "")
    parts = chunks(html.escape(clipped, quote=False), limit)
    out = []
    for i, part in enumerate(parts):
        head = f"📚 <b>{html.escape(title)}</b>"
        if len(parts) > 1:
            head += f" <i>({i + 1}/{len(parts)})</i>"
        out.append(head + "\n\n" + part)
    if len(raw) > max_chars:
        out[-1] += "\n\n<i>…article continues on Wikipedia.</i>"
    if data.get("url"):
        out[-1] += f"\n\n<a href=\"{html.escape(str(data['url']), quote=True)}\">Read on Wikipedia</a>"
    return out
