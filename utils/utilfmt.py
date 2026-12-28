"""Pure formatting for /uv /news (no network, no Telegram)."""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, urlparse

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


def _plain(s, limit: int) -> str:
    t = re.sub(r"<[^>]+>", " ", html.unescape(str(s or "")))
    t = re.sub(r"\s+", " ", t).strip()
    return t[:limit] + ("…" if len(t) > limit else "")


def _rss_time(raw) -> str:
    try:
        return parsedate_to_datetime(str(raw)).strftime("%d %b %H:%M")
    except (TypeError, ValueError, OverflowError):
        return ""


def parse_news(xml_bytes: bytes, limit: int = 8) -> list[dict]:
    """RSS 2.0 (Bing News or Google News) -> title, direct link, summary, source, time."""
    if len(xml_bytes) > 2_000_000:
        return []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return []
    out = []
    for it in root.iter("item"):
        title = _plain(it.findtext("title"), 180)
        link = (it.findtext("link") or "").strip()
        if not title or urlparse(link).scheme not in ("http", "https"):
            continue
        target = link
        if "bing.com/news/apiclick" in link:
            vals = parse_qs(urlparse(link).query).get("url") or []
            if vals and urlparse(vals[0]).scheme in ("http", "https"):
                target = vals[0]
        source = (it.findtext("source") or "").strip()
        if source and title.endswith(" - " + source):
            title = title[: -(len(source) + 3)].strip()
        summary = _plain(it.findtext("description"), 240)
        if summary.startswith(title):
            summary = summary[len(title):].strip(" -–—|")
        if not source:
            source = urlparse(target).netloc.lower().removeprefix("www.") or "News"
        if summary.lower() == source.lower():
            summary = ""
        out.append({"title": title, "link": target, "summary": summary,
                    "source": source, "time": _rss_time(it.findtext("pubDate"))})
        if len(out) >= limit:
            break
    return out


def news_text(topic: str, items: list, page: int = 0, pages: int = 1) -> str | None:
    if not items:
        return None
    head = f"📰 <b>News - {html.escape(topic[:40])}</b>"
    if pages > 1:
        head += f" <i>({page + 1}/{pages})</i>"
    lines = [head + "\n"]
    for i, item in enumerate(items[:5], 1):
        if isinstance(item, dict):
            title = str(item.get("title") or "")
            link = str(item.get("link") or "")
            summary = str(item.get("summary") or "")
            source = str(item.get("source") or "")
            stamp = str(item.get("time") or "")
        else:
            title, link = item
            summary = source = stamp = ""
        if not title or not link:
            continue
        lines.append(f"{i}. <b>{html.escape(title)}</b>")
        if summary:
            lines.append(f"   {html.escape(summary)}")
        meta = " · ".join(x for x in (source, stamp) if x)
        if meta:
            lines.append(f"   <i>{html.escape(meta)}</i>")
        lines.append(f'   <a href="{html.escape(link, quote=True)}">Read full story</a>')
    return "\n".join(lines)[:4000]


# ---------------------------------------------------------------- live fun content (fact / riddle / horoscope)
def _clean(s, limit: int) -> str:
    return re.sub(r"\s+", " ", html.unescape(str(s or ""))).strip()[:limit]


def _ok(t: str) -> str | None:
    """Live text from the web goes into group chats: drop anything rude or adult (the bot then uses its own lines)."""
    return t or None                                      # (no word filter any more: owner's choice)


def parse_fact(d) -> str | None:
    if not isinstance(d, dict):
        return None
    raw = d.get("text") or d.get("fact") or d.get("extract")
    if not raw and isinstance(d.get("facts"), list) and d["facts"]:
        raw = d["facts"][0]
    t = _clean(raw, 400)
    return _ok(t) if len(t) >= 15 else None


def parse_riddle(d) -> tuple[str, str] | None:
    """(question, answer); long answers are fine because the timer reveals them."""
    if not isinstance(d, dict):
        return None
    q, a = _clean(d.get("riddle"), 400), _clean(d.get("answer"), 600)
    return (q, a) if len(q) >= 15 and 0 < len(a) <= 500 and _ok(q) and _ok(a) else None


def parse_horoscope(d) -> str | None:
    dd = d.get("data") if isinstance(d, dict) and isinstance(d.get("data"), dict) else {}
    t = _clean(dd.get("horoscope_data") or dd.get("horoscope"), 700)
    return _ok(t) if len(t) >= 30 else None


def parse_truth_dare(d) -> str | None:
    """Truth or dare text from the web, as it comes (no rating limit, no word filter)."""
    t = _clean(d.get("question") if isinstance(d, dict) else "", 300)
    return _ok(t) if len(t) >= 10 else None


def parse_joke(d) -> str | None:
    if not isinstance(d, dict):
        return None
    if d.get("error"):
        return None
    if d.get("type") == "single" or (d.get("joke") and not d.get("setup")) or d.get("value"):
        t = _clean(d.get("joke") or d.get("value"), 500)
        return _ok(t) if len(t) >= 10 else None
    s, p = _clean(d.get("setup"), 300), _clean(d.get("punchline") or d.get("delivery"), 300)
    return _ok(f"{s}\n\n{p}") if len(s) >= 8 and len(p) >= 2 else None


def parse_compliment(d) -> str | None:
    if isinstance(d, list):
        d = next((x for x in d if isinstance(x, dict)), {})
    t = _clean((d.get("compliment") or d.get("affirmation")) if isinstance(d, dict) else "", 300)
    return _ok(t) if len(t) >= 10 else None


def parse_roast(d) -> str | None:
    t = _clean(d.get("insult") if isinstance(d, dict) else "", 300)
    return _ok(t) if len(t) >= 10 else None


def parse_roast_text(raw) -> str | None:
    t = _clean(raw, 300)
    return _ok(t) if len(t) >= 10 else None


def parse_horoscope_html(raw) -> str | None:
    if not isinstance(raw, str):
        return None
    m = re.search(r'<div class="main-horoscope">.*?<p>(.*?)</p>', raw, re.S)
    if not m:
        return None
    t = _clean(re.sub(r"<[^>]+>", " ", m.group(1)), 700)
    return _ok(t) if len(t) >= 30 else None


def parse_quote(d) -> str | None:
    if not isinstance(d, dict):
        return None
    q = d.get("quote")
    if isinstance(q, dict):
        q = q.get("content") or q.get("text")
    t = _clean(q, 300)
    return _ok(t) if len(t) >= 10 else None


def parse_horoscope_ganesha(raw) -> str | None:
    if not isinstance(raw, str):
        return None
    m = re.search(r"<p><p>(.*?)</p></p>", raw, re.S)
    if not m:
        return None
    t = _clean(re.sub(r"<[^>]+>", " ", m.group(1)), 700)
    return _ok(t) if len(t) >= 30 else None


def parse_wyr(d) -> tuple[str, str] | None:
    if isinstance(d, list) and d:
        d = d[0]
    if not isinstance(d, dict):
        return None
    q = d.get("question") or d.get("text") or d.get("wyr") or d.get("prompt")      # the API also sends a "translations" block: ignored
    s = _clean(q, 400)
    s = re.sub(r"^(?:would you rather|what would you rather|do you rather)[,:]?\s+", "", s, flags=re.I).strip().rstrip(" ?.!")
    parts = re.split(r",?\s+or\s+", s, flags=re.I)
    if len(parts) < 2:
        return None
    for cut in range(1, len(parts)):                                               # split at the first " or " that leaves two usable halves
        a, b = (" or ".join(parts[:cut])).strip(" ,"), (" or ".join(parts[cut:])).strip(" ,")
        if 2 <= len(a) <= 180 and 2 <= len(b) <= 180:
            return a, b
    return None


def parse_trivia_opentdb(d) -> tuple[str, list[str], int] | None:
    if not isinstance(d, dict) or d.get("response_code") != 0:
        return None
    rows = d.get("results")
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        return None
    r = rows[0]
    q = _clean(r.get("question"), 300)
    right = _clean(r.get("correct_answer"), 120)
    wrong = [_clean(x, 120) for x in (r.get("incorrect_answers") or []) if _clean(x, 120)]
    opts = [right] + wrong[:3]
    return (q, opts, 0) if len(q) >= 10 and right and len(wrong) >= 3 and len(set(opts)) == 4 else None


def parse_trivia_alt(d) -> tuple[str, list[str], int] | None:
    if not isinstance(d, list) or not d or not isinstance(d[0], dict):
        return None
    r = d[0]
    qd = r.get("question") if isinstance(r.get("question"), dict) else {}
    q = _clean(qd.get("text"), 300)
    right = _clean(r.get("correctAnswer"), 120)
    wrong = [_clean(x, 120) for x in (r.get("incorrectAnswers") or []) if _clean(x, 120)]
    opts = [right] + wrong[:3]
    return (q, opts, 0) if len(q) >= 10 and right and len(wrong) >= 3 and len(set(opts)) == 4 else None


def parse_advice(d) -> str | None:
    t = _clean(((d or {}).get("slip") or {}).get("advice") if isinstance(d, dict) and isinstance(d.get("slip"), dict) else "", 300)
    return _ok(t) if len(t) >= 10 else None


def parse_horoscope_alt(d) -> str | None:
    t = _clean(d.get("horoscope") if isinstance(d, dict) else "", 700)
    if t.upper() in {"NEW", "N/A", "NONE", "..."}:
        return None
    return _ok(t) if len(t) >= 30 else None


def search_text(query: str, rows: list[dict], kind: str = "web") -> str:
    """Results from ddgs ({title, href|url, body, source?, date?}) -> one HTML message (links are tappable)."""
    import html as _h
    icon = "📰" if kind == "news" else "🔎"
    out = [f"{icon} <b>{_h.escape(query[:60])}</b>"]
    for r in rows[:6]:
        url = str(r.get("href") or r.get("url") or "")
        title = _h.escape(str(r.get("title") or url)[:120])
        if not url.startswith(("http://", "https://")):
            continue
        body = _h.escape(" ".join(str(r.get("body") or "").split())[:180])
        src = _h.escape(str(r.get("source") or ""))[:40]
        out.append(f"\n<a href=\"{_h.escape(url, quote=True)}\">{title}</a>" + (f"\n{body}" if body else "") + (f"\n<i>{src}</i>" if src else ""))
    return "\n".join(out) if len(out) > 1 else ""


# ---------------------------------------------------------------- /run (code runner)
RUN_ALIASES = {"py": "python", "python3": "python", "js": "javascript", "node": "javascript", "nodejs": "javascript", "ts": "typescript",
               "cpp": "c++", "cc": "c++", "c#": "csharp", "cs": "csharp", "sh": "bash", "shell": "bash", "rb": "ruby", "rs": "rust",
               "golang": "go", "kt": "kotlin", "pl": "perl"}
RUN_LANGS = ("python", "javascript", "typescript", "c", "c++", "java", "go", "rust", "ruby", "php", "bash", "csharp", "kotlin", "swift", "lua", "perl", "r")
RUN_MAX_CODE = 4000


def parse_run(args: str, reply_text: str = "") -> tuple[str, str] | None:
    """'/run python print(1)' | '/run py\\n<code>' | reply text + '/run py' -> (language, code) or None. ``` fences are removed."""
    import re
    args = (args or "").strip()
    if not args:
        return None
    first, _, rest = args.partition(" ")
    first, _, nl_rest = first.partition("\n")                 # '/run python\nprint(1)': the newline ends the language word
    lang = first.lower().strip("`")
    lang = RUN_ALIASES.get(lang, lang)
    code = ((nl_rest + (" " if nl_rest and rest else "") + rest) if nl_rest else rest).strip() or (reply_text or "").strip()
    code = re.sub(r"^```[A-Za-z0-9+#]*\n?", "", code).rstrip("`").rstrip()
    if not lang or not code or not re.fullmatch(r"[a-z+#]{1,12}", lang):
        return None
    return lang, code


def run_text(lang: str, res: dict) -> str:
    """Piston answer ({run:{stdout,stderr,code}, compile:{...}}) -> short HTML message."""
    import html as _h
    comp = res.get("compile") or {}
    run = res.get("run") or {}
    if comp.get("code") not in (None, 0):
        body, status = (comp.get("output") or comp.get("stderr") or "compile error"), "❌ compile error"
    else:
        body = run.get("output") or ((run.get("stdout") or "") + (run.get("stderr") or ""))
        status = "✅ done" if run.get("code") in (None, 0) else f"⚠️ exit code {run.get('code')}"
    body = body.strip("\n") or "(no output)"
    if len(body) > 1500:
        body = body[:1500] + "\n… (cut)"
    return f"▶️ <b>{_h.escape(lang)}</b> · {status}\n<pre>{_h.escape(body)}</pre>"


# Wandbox (free, no key) language names -> our /runcode languages, and the compilers we like best when there are several
_WB_LANG = {"python": ("python",), "javascript": ("javascript",), "typescript": ("typescript",), "c": ("c",), "c++": ("c++",), "java": ("java",),
            "go": ("go",), "rust": ("rust",), "ruby": ("ruby",), "php": ("php",), "bash": ("bash script", "bash"), "csharp": ("c#",),
            "kotlin": ("kotlin",), "swift": ("swift",), "lua": ("lua",), "perl": ("perl",), "r": ("r",)}
_WB_PREFER = {"c++": ("gcc-head",), "c": ("gcc-head-c",), "python": ("cpython-head",), "javascript": ("nodejs-head",), "java": ("openjdk-head",),
              "csharp": ("mono-head",), "ruby": ("ruby-head",), "go": ("go-head",), "rust": ("rust-head",), "php": ("php-head",), "perl": ("perl-head",)}


def wandbox_candidates(compilers: list[dict], lang: str) -> list[str]:
    """Wandbox list.json -> compiler names to try for `lang`, best first: newest released versions (the 'head' builds are often broken
    on their servers), then the preferred head build, then any other head."""
    import re
    want = _WB_LANG.get(lang)
    if not want:
        return []
    rows = [c for c in compilers if str(c.get("language", "")).lower() in want and c.get("name")]

    def ver(c) -> tuple:
        return tuple(int(x) for x in re.findall(r"\d+", str(c.get("version", ""))))

    def is_head(c) -> bool:
        return "head" in str(c.get("name", "")) or str(c.get("version", "")) == "head"
    prefer = _WB_PREFER.get(lang, ())
    stable = sorted((c for c in rows if not is_head(c) and ver(c)), key=ver, reverse=True)
    heads = sorted((c for c in rows if is_head(c)), key=lambda c: (c["name"] not in prefer, c["name"]))
    out: list[str] = []
    for c in stable + heads + rows:
        if c["name"] not in out:
            out.append(c["name"])
    return out


def wandbox_pick(compilers: list[dict], lang: str) -> str | None:
    c = wandbox_candidates(compilers, lang)
    return c[0] if c else None


def wandbox_to_piston(d: dict) -> dict:
    """Wandbox compile.json answer -> the {compile, run} shape run_text() understands."""
    status = str(d.get("status", "0") or "0")
    cerr = (d.get("compiler_error") or "").strip()
    out = (d.get("program_output") or "") + (d.get("program_error") or "")
    if cerr and status != "0" and not out.strip():
        return {"compile": {"code": 1, "output": d.get("compiler_message") or cerr}, "run": {}}
    try:
        code = int(status)
    except ValueError:
        code = 1
    return {"compile": {"code": 0}, "run": {"code": code, "output": out or (cerr if code else "")}}
