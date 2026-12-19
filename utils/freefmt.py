"""Formatters for the free keyless lookup commands (handlers/freeapis.py). Pure functions: JSON in, HTML text out (or None when unusable)."""
from __future__ import annotations

import html
import re
from datetime import date, datetime

_e = html.escape


def _s(v, n: int = 120) -> str:
    return _e(" ".join(str(v or "").split())[:n])


def ip_text(d: dict | None) -> str | None:                         # ipwho.is
    if not isinstance(d, dict) or not d.get("success"):
        return None
    conn, tz, flag = d.get("connection") or {}, d.get("timezone") or {}, d.get("flag") or {}
    rows = [f"🌐 <b>{_s(d.get('ip'))}</b> ({_s(d.get('type'))})",
            f"{_s(flag.get('emoji'))} {_s(d.get('city'))}, {_s(d.get('region'))}, {_s(d.get('country'))}",
            f"📡 {_s(conn.get('isp') or conn.get('org'))}" + (f" · AS{_s(conn.get('asn'))}" if conn.get("asn") else ""),
            f"🕒 {_s(tz.get('id'))} (UTC{_s(tz.get('utc'))})" if tz.get("id") else "",
            f"📍 <a href=\"https://maps.google.com/?q={d.get('latitude')},{d.get('longitude')}\">{d.get('latitude')}, {d.get('longitude')}</a> (approximate, usually the city centre)"
            if d.get("latitude") is not None else ""]
    return "\n".join(r for r in rows if r)


def domain_text(d: dict | None) -> str | None:                     # RDAP
    if not isinstance(d, dict) or not d.get("ldhName"):
        return None
    ev = {x.get("eventAction"): str(x.get("eventDate", ""))[:10] for x in d.get("events") or [] if isinstance(x, dict)}
    ns = ", ".join(_s(n.get("ldhName"), 40).lower() for n in (d.get("nameservers") or [])[:4] if isinstance(n, dict))
    rows = [f"🌍 <b>{_s(d['ldhName']).lower()}</b>",
            f"📅 Registered: {_s(ev.get('registration'))}" if ev.get("registration") else "",
            f"⏳ Expires: {_s(ev.get('expiration'))}" if ev.get("expiration") else "",
            f"🔄 Updated: {_s(ev.get('last changed'))}" if ev.get("last changed") else "",
            f"🏷 Status: {_s(', '.join((d.get('status') or [])[:4]))}" if d.get("status") else "",
            f"🖧 Name servers: {ns}" if ns else ""]
    return "\n".join(r for r in rows if r)


def pincode_text(d) -> str | None:                                  # api.postalpincode.in
    if not (isinstance(d, list) and d and isinstance(d[0], dict)) or d[0].get("Status") != "Success":
        return None
    offices = d[0].get("PostOffice") or []
    if not offices:
        return None
    o = offices[0]
    rows = [f"📮 <b>{_s(o.get('Pincode') or '')}</b> · {_s(o.get('District'))}, {_s(o.get('State'))}",
            f"Circle: {_s(o.get('Circle'))} · Region: {_s(o.get('Region'))} · Division: {_s(o.get('Division'))}", "", "<b>Post offices:</b>"]
    for x in offices[:10]:
        rows.append(f"• {_s(x.get('Name'), 40)} ({_s(x.get('BranchType'), 20)}, {_s(x.get('DeliveryStatus'), 20)})")
    if len(offices) > 10:
        rows.append(f"… and {len(offices) - 10} more")
    return "\n".join(rows)


def ifsc_text(d: dict | None) -> str | None:                        # ifsc.razorpay.com
    if not isinstance(d, dict) or not d.get("IFSC"):
        return None
    rows = [f"🏦 <b>{_s(d.get('BANK'))}</b>", f"Branch: {_s(d.get('BRANCH'))}", f"IFSC: <code>{_s(d['IFSC'])}</code>" + (f" · MICR: <code>{_s(d.get('MICR'))}</code>" if d.get("MICR") else ""),
            f"📍 {_s(d.get('ADDRESS'), 200)}", f"{_s(d.get('CITY'))}, {_s(d.get('DISTRICT'))}, {_s(d.get('STATE'))}",
            f"📞 {_s(d.get('CONTACT'))}" if d.get("CONTACT") else "",
            "Supports: " + ", ".join(k for k in ("UPI", "NEFT", "RTGS", "IMPS") if d.get(k))]
    return "\n".join(r for r in rows if r)


def holidays_text(rows, cc: str, today: date, limit: int = 8) -> str | None:   # date.nager.at
    if not isinstance(rows, list):
        return None
    up = []
    for r in rows:
        try:
            dt = date.fromisoformat(str(r.get("date")))
        except (ValueError, AttributeError):
            continue
        if dt >= today:
            up.append((dt, r))
    if not up:
        return None
    out = [f"🎉 <b>Next holidays · {_e(cc.upper())}</b>"]
    for dt, r in sorted(up, key=lambda x: x[0])[:limit]:
        name = _s(r.get("name"), 60)
        local = _s(r.get("localName"), 60)
        out.append(f"{dt:%d %b %Y} ({dt:%a}) — {name}" + (f" / {local}" if local and local != name else ""))
    return "\n".join(out)


def color_text(hexv: str, d: dict | None) -> str:
    r, g, b = (int(hexv[i:i + 2], 16) for i in (0, 2, 4))
    name = _s(((d or {}).get("name") or {}).get("value")) if isinstance(d, dict) else ""
    hsl = _s(((d or {}).get("hsl") or {}).get("value")) if isinstance(d, dict) else ""
    return "\n".join(x for x in (f"🎨 <b>#{hexv.upper()}</b>" + (f" · {name}" if name else ""), f"RGB: {r}, {g}, {b}", f"HSL: {hsl}" if hsl else "") if x)


def parse_hex(arg: str) -> str | None:
    a = (arg or "").strip().lstrip("#").lower()
    if re.fullmatch(r"[0-9a-f]{3}", a):
        a = "".join(c * 2 for c in a)
    return a if re.fullmatch(r"[0-9a-f]{6}", a) else None


def tv_text(d: dict | None) -> str | None:                          # TVMaze
    if not isinstance(d, dict) or not d.get("name"):
        return None
    summary = re.sub(r"<[^>]+>", "", str(d.get("summary") or "")).strip()
    net = (d.get("network") or d.get("webChannel") or {}).get("name") if isinstance(d.get("network") or d.get("webChannel"), dict) else ""
    rating = (d.get("rating") or {}).get("average")
    rows = [f"📺 <b>{_s(d['name'])}</b>" + (f" ({_s(str(d.get('premiered'))[:4])})" if d.get("premiered") else ""),
            f"⭐ {rating}/10" if rating else "", f"🎭 {_s(', '.join(d.get('genres') or []))}" if d.get("genres") else "",
            f"📡 {_s(net)} · {_s(d.get('status'))}" if net or d.get("status") else "", f"🗣 {_s(d.get('language'))}" if d.get("language") else "",
            "", _s(summary, 600)]
    return "\n".join(rows).strip()


def cocktail_text(d: dict | None) -> str | None:                    # thecocktaildb
    drinks = (d or {}).get("drinks") if isinstance(d, dict) else None
    if not drinks:
        return None
    x = drinks[0]
    ing = []
    for i in range(1, 16):
        name = (x.get(f"strIngredient{i}") or "").strip()
        if name:
            ing.append(f"• {_s((x.get(f'strMeasure{i}') or '').strip() + ' ' + name, 60)}")
    return "\n".join(r for r in (f"🍹 <b>{_s(x.get('strDrink'))}</b>", f"{_s(x.get('strCategory'))} · {_s(x.get('strAlcoholic'))} · {_s(x.get('strGlass'))}",
                                 "", "<b>Ingredients</b>", *ing, "", _s(x.get("strInstructions"), 700)) if r is not None)


def iss_text(d: dict | None) -> str | None:                          # wheretheiss.at
    if not isinstance(d, dict) or "latitude" not in d:
        return None
    lat, lon = float(d["latitude"]), float(d["longitude"])
    return (f"🛰 <b>International Space Station</b>\n📍 <a href=\"https://maps.google.com/?q={lat:.3f},{lon:.3f}\">{lat:.2f}°, {lon:.2f}°</a>\n"
            f"⬆️ {float(d.get('altitude', 0)):.0f} km high · 🚀 {float(d.get('velocity', 0)):,.0f} km/h\n"
            f"☀️ {_s(d.get('visibility'))}")


def synonym_text(word: str, syn, ant) -> str | None:                 # datamuse
    s = [x["word"] for x in syn or [] if isinstance(x, dict) and x.get("word")][:12]
    a = [x["word"] for x in ant or [] if isinstance(x, dict) and x.get("word")][:8]
    if not s and not a:
        return None
    return "\n".join(r for r in (f"📚 <b>{_s(word, 40)}</b>", f"✅ Similar: {_s(', '.join(s), 300)}" if s else "", f"↔️ Opposite: {_s(', '.join(a), 200)}" if a else "") if r)


def ics_holidays(ics: str | None) -> list[dict]:
    """Google Calendar public holiday .ics -> [{date, name}] (all-day events only)."""
    out, cur = [], {}
    for line in (ics or "").replace("\r", "").split("\n"):
        if line.startswith("BEGIN:VEVENT"):
            cur = {}
        elif line.startswith("DTSTART") and ":" in line:
            v = line.split(":", 1)[1].strip()
            if re.fullmatch(r"\d{8}", v):
                cur["date"] = f"{v[:4]}-{v[4:6]}-{v[6:]}"
        elif line.startswith("SUMMARY:"):
            cur["name"] = line[8:].replace("\\,", ",").strip()
        elif line.startswith("END:VEVENT") and cur.get("date") and cur.get("name"):
            out.append({"date": cur["date"], "name": cur["name"], "localName": ""})
    return out


def urban_text(d: dict | None, term: str) -> str | None:           # urbandictionary
    rows = (d or {}).get("list") if isinstance(d, dict) else None
    if not rows:
        return None
    x = max(rows[:5], key=lambda r: int(r.get("thumbs_up") or 0))
    clean = lambda t, n: _s(re.sub(r"[\[\]]", "", str(t or "")), n)            # noqa: E731  ([word] marks links on the site)
    out = [f"📖 <b>{clean(x.get('word') or term, 60)}</b>", clean(x.get("definition"), 700)]
    if x.get("example"):
        out.append(f"<i>{clean(x['example'], 300)}</i>")
    out.append(f"👍 {x.get('thumbs_up', 0)}  👎 {x.get('thumbs_down', 0)}")
    return "\n\n".join(out)


def song_text(d: dict | None) -> tuple[str, str | None] | None:     # iTunes search -> (caption, preview url)
    rows = (d or {}).get("results") if isinstance(d, dict) else None
    if not rows:
        return None
    x = rows[0]
    secs = int(x.get("trackTimeMillis") or 0) // 1000
    cap = "\n".join(r for r in (f"🎵 <b>{_s(x.get('trackName'))}</b>", f"🎤 {_s(x.get('artistName'))}", f"💿 {_s(x.get('collectionName'))}" if x.get("collectionName") else "",
                                f"🎼 {_s(x.get('primaryGenreName'))} · {_s(str(x.get('releaseDate'))[:4])}" + (f" · {secs // 60}:{secs % 60:02d}" if secs else ""),
                                f"<a href=\"{_e(str(x.get('trackViewUrl')), quote=True)}\">Open in Apple Music</a>" if str(x.get("trackViewUrl", "")).startswith("http") else "") if r)
    return cap, (x.get("previewUrl") or None)


def github_text(d: dict | None, repo: bool) -> str | None:
    if not isinstance(d, dict) or (not d.get("full_name") and not d.get("login")):
        return None
    if repo:
        lic = (d.get("license") or {}).get("spdx_id") if isinstance(d.get("license"), dict) else ""
        rows = [f"📦 <a href=\"{_e(str(d.get('html_url')), quote=True)}\"><b>{_s(d['full_name'])}</b></a>", _s(d.get("description"), 300),
                f"⭐ {d.get('stargazers_count', 0):,}  🍴 {d.get('forks_count', 0):,}  🐞 {d.get('open_issues_count', 0):,}",
                f"💻 {_s(d.get('language'))}" + (f" · 📄 {_s(lic)}" if lic and lic != "NOASSERTION" else ""), f"🕒 Last push: {_s(str(d.get('pushed_at'))[:10])}"]
    else:
        rows = [f"👤 <a href=\"{_e(str(d.get('html_url')), quote=True)}\"><b>{_s(d.get('name') or d['login'])}</b></a> (@{_s(d['login'])})", _s(d.get("bio"), 300),
                f"📦 {d.get('public_repos', 0)} repos · 👥 {d.get('followers', 0):,} followers · following {d.get('following', 0):,}",
                f"📍 {_s(d.get('location'))}" if d.get("location") else "", f"🏢 {_s(d.get('company'))}" if d.get("company") else "", f"📅 Joined {_s(str(d.get('created_at'))[:10])}"]
    return "\n".join(r for r in rows if r)


def name_text(name: str, age, gender, nation) -> str | None:        # agify / genderize / nationalize (guesses from statistics, for fun)
    a = age.get("age") if isinstance(age, dict) else None
    g = gender.get("gender") if isinstance(gender, dict) else None
    gp = gender.get("probability") if isinstance(gender, dict) else None
    c = [f"{_s(x.get('country_id'))} {round(float(x.get('probability', 0)) * 100)}%" for x in ((nation or {}).get("country") or [])[:3]] if isinstance(nation, dict) else []
    if not (a or g or c):
        return None
    return "\n".join(r for r in (f"🔮 <b>{_s(name.title(), 40)}</b> (a guess from statistics, just for fun)", f"🎂 Age: ~{a}" if a else "",
                                 f"🚻 {_s(g)} ({round(float(gp) * 100)}%)" if g and gp else "", f"🌍 From: {', '.join(c)}" if c else "") if r)


def yt_id(url: str) -> str | None:
    m = re.search(r"(?:youtu\.be/|youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|embed/|live/|v/))([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else None
