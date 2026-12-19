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
