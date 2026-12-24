"""Listen tab catalog: JioSaavn (unofficial public API) plus Songspk's direct MP3 list for the Mini App. The browser never
talks to either provider itself: the server fetches, normalises and caches, so no provider page or ad script reaches Telegram.
Songs play straight from the CDN (CSP media-src), nothing is stored here."""
from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import time
from urllib.parse import quote, urlencode

from .catalogue import http_get

log = logging.getLogger("ella.music")

_DEFAULT_APIS = "https://jiosaavn-api.aka363840.workers.dev/api,https://jiosaavn-api-privatecvc2.vercel.app"
APIS = [a.strip().rstrip("/") for a in (os.getenv("ELLA_SAAVN_APIS") or os.getenv("ELLA_SAAVN_API") or _DEFAULT_APIS).split(",") if a.strip()]
SONGSPK = os.getenv("ELLA_SONGSPK_URL", "https://s-songspk.mp3.pm/").strip().rstrip("/") + "/"
_bad: dict[str, float] = {}               # api -> skip it until (a dead / over-quota host, e.g. HTTP 402, is retried every 5 min)
TTL = 1800
_cache: dict[str, tuple[float, object]] = {}
_art: dict[str, tuple[float, str]] = {}

# id -> (title, emoji, search query). The Listen tab shows them as chips and as rails on the home page.
CATEGORIES = [
    ("trending", "Trending", "🔥", "new hindi songs"),
    ("bollywood", "Bollywood", "🎬", "latest bollywood songs"),
    ("romantic", "Romantic", "💞", "romantic hindi songs"),
    ("punjabi", "Punjabi", "🕺", "punjabi hits"),
    ("lofi", "Lo-fi", "🌙", "lofi hindi"),
    ("party", "Party", "🎉", "party songs hindi"),
    ("sad", "Sad", "💔", "sad hindi songs"),
    ("workout", "Workout", "💪", "workout songs"),
    ("devotional", "Devotional", "🪔", "bhajan"),
    ("retro", "Retro", "📻", "old hindi songs evergreen"),
    ("english", "English", "🎧", "english pop hits"),
    ("tamil", "Tamil", "🎶", "tamil hits"),
    ("telugu", "Telugu", "🎵", "telugu hits"),
]
CAT = {c[0]: c for c in CATEGORIES}
HOME_RAILS = tuple(c[0] for c in CATEGORIES)


def _clean(v, n=120) -> str:
    return html.unescape(str(v or "")).strip()[:n]


def _img(v) -> str:
    """Largest image of the answer (old shape: [{quality, link}], new shape: [{quality, url}] or a plain string)."""
    if isinstance(v, str):
        return v if v.startswith("https://") else ""
    best, best_q = "", -1
    if isinstance(v, list):
        for d in v:
            u = (d.get("link") or d.get("url")) if isinstance(d, dict) else d
            if not isinstance(u, str) or not u.startswith("http"):
                continue
            q = 0
            if isinstance(d, dict):
                try:
                    q = int(re.sub(r"\D", "", str(d.get("quality") or "")) or 0)
                except ValueError:
                    q = 0
            if q >= best_q:
                best, best_q = u, q
    return _big(best.replace("http://", "https://", 1))


_SIZE = re.compile(r"-(\d+)x(\d+)(\.(?:jpg|jpeg|png|webp))$", re.I)


def _big(u: str) -> str:
    """JioSaavn art URLs end in -150x150.jpg: the same file exists at 500x500 (the real, sharp cover instead of a blurry thumbnail)."""
    m = _SIZE.search(u or "")
    if m and "saavncdn" in u and int(m.group(1)) < 500:
        return u[:m.start()] + f"-500x500{m.group(3)}"
    return u


def _artists(r: dict) -> str:
    a = r.get("primaryArtists")
    if isinstance(a, str) and a:
        return _clean(a)
    prim = ((r.get("artists") or {}).get("primary")) if isinstance(r.get("artists"), dict) else None
    if isinstance(prim, list):
        return _clean(", ".join(str(x.get("name")) for x in prim if isinstance(x, dict) and x.get("name")))
    return _clean(r.get("subtitle") or r.get("music") or "")


def songspk_enabled() -> bool:
    return os.getenv("ELLA_SONGSPK_ENABLED", "1").strip() != "0"


def _sp_title(value: str) -> str:
    value = re.sub(r"[\[(][^\])]*songs?pk[^\])]*[\])]", "", value, flags=re.I)
    value = re.sub(r"\s*[-–|]\s*(?:songs?pk\.[a-z.]+|mp3\.pm).*$", "", value, flags=re.I)
    value = re.sub(r"\s*(?:[-–|]\s*)?\(?(?:128|320)\s*(?:kbps)?\)?\s*$", "", value, flags=re.I)
    return re.sub(r"\s+", " ", value).strip(" -–|")


def parse_songspk(page: str, query: str = "") -> list[dict]:
    out = []
    for block in re.findall(r'<li class="cplayer-sound-item"(.*?)</li>', page, re.S):
        sid = re.search(r'data-sound-id="([^"]+)"', block)
        stream = re.search(r'data-sound-url="([^"]+)"', block)
        title = re.search(r'class="cplayer-data-sound-title">(.*?)</b>', block, re.S)
        if not sid or not stream or not title:
            continue
        title = _sp_title(html.unescape(re.sub(r"<[^>]+>", " ", title.group(1))))
        if not title:
            continue
        artist = re.search(r'class="cplayer-data-sound-author">(.*?)</i>', block, re.S)
        artist = _sp_title(html.unescape(re.sub(r"<[^>]+>", " ", artist.group(1)))) if artist else ""
        dur = re.search(r'class="cplayer-data-sound-time">(.*?)</em>', block, re.S)
        try:
            seconds = sum(int(x) * 60 ** i for i, x in enumerate(reversed((dur.group(1) if dur else "0").strip().split(":"))))
        except ValueError:
            seconds = 0
        url = html.unescape(stream.group(1)).strip()
        if not url.startswith("https://"):
            continue
        out.append({"id": "sp-" + sid.group(1), "title": title[:100], "artist": artist[:100] or "Unknown", "album": "",
                    "duration": seconds, "image": "", "url": url, "hq": url, "src": "songspk", "via": "YT"})
    if query:
        words = [w for w in re.split(r"\W+", query.lower()) if w]
        out = [x for x in out if all(w in (x["title"] + " " + x["artist"]).lower() for w in words)]
    return out


async def _itunes_art(title: str, artist: str) -> str:
    """Album art for a title/artist from the free iTunes search (no key). Empty when there is no close match."""
    key = f"{title}|{artist}".lower()[:180]
    hit = _art.get(key)
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    url = "https://itunes.apple.com/search?" + urlencode({"term": f"{title} {artist}".strip(), "entity": "song", "limit": 1, "country": "IN"})
    art = ""
    try:
        status, _h, body = await asyncio.to_thread(http_get, url, {"Accept": "application/json", "User-Agent": "EllaGaming/1.0"}, 5, 512 * 1024)
        if status == 200:
            rows = (json.loads(body.decode("utf-8", "replace")).get("results") or [])
            if rows and isinstance(rows[0], dict):
                hit = rows[0]
                def norm(x):
                    return re.sub(r"[^a-z0-9]+", " ", str(x or "").lower()).strip()
                want_t, got_t = norm(title), norm(hit.get("trackName"))
                want_a, got_a = norm(artist).split(" ")[0] if norm(artist) else "", norm(hit.get("artistName"))
                if got_t and (want_t in got_t or got_t in want_t) and (not want_a or want_a in got_a):
                    art = str(hit.get("artworkUrl100") or "").replace("100x100bb", "600x600bb")
                if not art.startswith("https://"):
                    art = ""
    except Exception:  # noqa: BLE001
        art = ""
    if len(_art) > 500:
        _art.clear()
    _art[key] = (time.time(), art)
    return art


async def songspk_for(query: str = "", limit: int = 50) -> list[dict]:
    """Songspk's search results (or its newest list when no query). Direct MP3 CDN links only; the page itself never reaches the browser."""
    if not songspk_enabled():
        return []
    query = (query or "").strip()
    key = "sp|" + query.lower()
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 300:
        return hit[1][:limit]
    out: list[dict] = []

    async def add(url: str, local_filter: str = "") -> None:
        try:
            status, _h, body = await asyncio.to_thread(http_get, url, {"Referer": SONGSPK, "Accept": "text/html"}, 12, 2 * 1024 * 1024)
            if status == 200:
                out.extend(parse_songspk(body.decode("utf-8", "replace"), local_filter))
        except Exception as e:  # noqa: BLE001
            log.warning("songspk %s failed: %s", url, e)

    if query:
        await add(SONGSPK + "search?" + urlencode({"q": query}))
        if not out:                                              # the search page is occasionally empty; fall back to the newest pages
            for n in range(1, 4):
                await add(SONGSPK if n == 1 else SONGSPK + f"page/{n}/", query)
                if len(out) >= limit:
                    break
    else:
        await add(SONGSPK)
        await add(SONGSPK + "page/2/")
    seen, clean = set(), []
    for x in out:
        if x["id"] not in seen:
            seen.add(x["id"])
            clean.append(x)
    clean = clean[:limit]

    async def cover(x):
        if not x["image"]:
            x["image"] = await _itunes_art(x["title"], x["artist"])
    await asyncio.gather(*(cover(x) for x in clean[:16]))   # keep the public artwork API under its rate limit; the rest gets a generated cover
    _cache[key] = (time.time(), clean)
    return clean


def _plays(r: dict) -> int:
    try:
        return int(float(r.get("playCount") or r.get("play_count") or 0))
    except (TypeError, ValueError):
        return 0


# remixes, covers, slowed/lofi edits and fan uploads: kept out of the home page and the category pages (a search still finds them)
NON_OFFICIAL = re.compile(r"\b(remix|re-?mix|cover|lo-?fi|slowed|reverb|mashup|medley|instrumental|karaoke|8d|bass ?boosted|trap|dj|nightcore|sped ?up|jhankar|mix)\b", re.I)


def curate(rows: list[dict], query: str = "", limit: int = 14, allow_edits: bool = False) -> list[dict]:
    """The good ones first: official tracks only, a real cover, no repeats, most played on top (JioSaavn gives the play count)."""
    q = (query or "").lower()
    out, seen = [], set()
    for s in rows:
        t = s.get("title", "")
        if not s.get("image"):
            continue
        if not allow_edits and NON_OFFICIAL.search(t) and not any(w in q for w in ("remix", "lofi", "lo-fi", "slowed", "cover", "mix")):
            continue
        k = re.sub(r"[^a-z0-9]+", "", re.sub(r"[\(\[].*?[\)\]]", "", t.lower())) + "|" + re.sub(r"[^a-z0-9]+", "", (s.get("artist") or "").lower().split(",")[0])
        if k in seen:
            continue
        seen.add(k)
        out.append(s)
    out.sort(key=lambda s: -(s.get("pc") or 0))          # sort is stable: songs without a count keep their order after the counted ones
    return out[:limit]


def _norm(x: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"[\(\[].*?[\)\]]", " ", str(x or "").lower())).strip()


def relevance(s: dict, query: str, trust: int | None = None) -> int:
    """How well a result answers the search: title words first, then artist, official over edits, popular over unknown, trusted source over the rest."""
    import math
    q = _norm(query)
    words = [w for w in q.split() if w]
    if not words:
        return 0
    t, a = _norm(s.get("title")), _norm(s.get("artist"))
    tw = re.sub(r"[^a-z0-9]+", " ", str(s.get("title") or "").lower()).strip()      # the title with its brackets: "(Remix)" counts as a word
    full = f"{tw} {a}"
    hit_t = sum(1 for w in words if w in tw.split() or (len(w) > 3 and w in tw))
    hit_all = sum(1 for w in words if w in full)
    score = 0
    score += 50 if hit_t == len(words) else int(30 * hit_all / len(words))
    if t == q:
        score += 30
    elif t.startswith(q):
        score += 15
    if any(w in a for w in words):
        score += 10
    low = str(query or "").lower()
    if NON_OFFICIAL.search(str(s.get("title") or "")) and not any(w in low for w in ("remix", "lofi", "lo-fi", "slowed", "cover", "mix", "dj", "mashup")):
        score -= 40
    score += min(15, int(math.log10((s.get("pc") or 0) + 1) * 3))
    if trust is None:
        url = str(s.get("url") or "")
        jio = str(s.get("src") or "").lower() == "jiosaavn" or "saavncdn" in url or "jiosaavn" in url
        trust = 5 if jio else 3 if s.get("u") else 2 if s.get("p") else 0
    score += trust
    return score


def song(r) -> dict | None:
    if not isinstance(r, dict):
        return None
    urls = []
    for d in r.get("downloadUrl") or []:
        u = (d.get("link") or d.get("url")) if isinstance(d, dict) else d
        if isinstance(u, str) and u.startswith("http"):
            urls.append(u.replace("http://", "https://", 1))
    if not urls or not r.get("id"):
        return None
    try:
        dur = int(float(r.get("duration") or 0))
    except (TypeError, ValueError):
        dur = 0
    alb = r.get("album")
    return {"id": str(r["id"])[:40], "title": _clean(r.get("name") or r.get("title") or "Unknown", 100), "artist": _artists(r) or "Unknown",
            "album": _clean(alb.get("name") if isinstance(alb, dict) else alb, 80), "duration": dur, "image": _img(r.get("image")),
            "url": urls[-1], "hq": urls[-1], "pc": _plays(r)}      # the highest quality the API lists (320 kbps) both to stream and as "hq"


def collection(r) -> dict | None:
    """A playlist or an album card."""
    if not isinstance(r, dict) or not r.get("id"):
        return None
    kind = "album" if str(r.get("type") or "").lower() == "album" else "playlist"
    return {"id": str(r["id"])[:40], "kind": kind, "title": _clean(r.get("name") or r.get("title") or "Untitled", 90),
            "subtitle": _clean(r.get("subtitle") or r.get("description") or r.get("language") or "", 90), "image": _img(r.get("image"))}


def results(data) -> list:
    d = (data or {}).get("data") if isinstance(data, dict) else None
    if isinstance(d, dict):
        r = d.get("results")
        if isinstance(r, list):
            return r
        s = d.get("songs")
        if isinstance(s, list):
            return s
    return d if isinstance(d, list) else []


async def fetch(path: str, **params) -> dict:
    key = path + "?" + urlencode(sorted(params.items()))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    now = time.time()
    order = [a for a in APIS if _bad.get(a, 0) <= now] or list(APIS)        # healthy hosts first, in the configured order
    err = "no music source configured"
    data = None
    for api in order:
        url = f"{api}{path}?{urlencode(params)}" if params else f"{api}{path}"
        try:
            status, _h, body = await asyncio.to_thread(http_get, url, {"Accept": "application/json", "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"}, 12, 4 * 1024 * 1024)
            if status != 200:
                raise RuntimeError(f"HTTP {status}")
            data = json.loads(body.decode("utf-8", "replace"))
            if not isinstance(data, dict):
                raise RuntimeError("bad answer")
            _bad.pop(api, None)
            break
        except Exception as e:  # noqa: BLE001
            err = f"{api.split('//')[-1].split('/')[0]}: {str(e)[:60]}"
            _bad[api] = time.time() + 300
            log.warning("music source %s failed: %s", api, e)
    if data is None:
        if hit:
            return hit[1]                                        # stale is better than nothing
        raise RuntimeError(f"music source unavailable: {err}")
    if len(_cache) > 400:
        for k in sorted(_cache, key=lambda k: _cache[k][0])[:100]:
            _cache.pop(k, None)
    _cache[key] = (time.time(), data)
    return data


async def songs_for(query: str, limit: int = 20, page: int = 1) -> list[dict]:
    data = await fetch("/search/songs", query=query, limit=limit, page=page)
    out, seen = [], set()
    for r in results(data):
        s = song(r)
        if s and (s["title"].lower(), s["artist"].lower(), s["duration"]) not in seen:
            seen.add((s["title"].lower(), s["artist"].lower(), s["duration"]))
            out.append(s)
    return out


def _matches(title: str, query: str) -> bool:
    words = [w for w in re.split(r"\W+", (query or "").lower()) if w]
    text = (title or "").lower()
    return bool(words) and all(w in text for w in words)


async def deep_songs(query: str, limit: int = 20, page: int = 1) -> list[dict]:
    """Search songs first; if the song only lives inside a JioSaavn album/playlist, scan matching collections for it."""
    rows = await songs_for(query, limit, page)
    if page != 1 or any(_matches(x.get("title", ""), query) for x in rows):
        return rows
    cols = []
    for kind in ("playlist", "album"):
        try:
            cols.extend(await collections_for(query, kind, 3))
        except Exception:  # noqa: BLE001
            pass
    if not cols:
        return rows
    found: list[dict] = []
    seen = {x.get("id") for x in rows}
    async def pull(c: dict) -> None:
        try:
            d = await collection_songs(c.get("kind", "playlist"), c["id"])
        except Exception:  # noqa: BLE001
            return
        for song in d.get("songs") or []:
            if song.get("id") in seen or not _matches(song.get("title", ""), query):
                continue
            seen.add(song.get("id"))
            song["album"] = d.get("title") or song.get("album") or ""
            found.append(song)
    await asyncio.gather(*(pull(c) for c in cols), return_exceptions=True)
    return rows + found


async def collections_for(query: str, kind: str, limit: int = 12) -> list[dict]:
    data = await fetch("/search/albums" if kind == "album" else "/search/playlists", query=query, limit=limit)
    out = []
    for r in results(data):
        c = collection(r)
        if c:
            c["kind"] = kind
            out.append(c)
    return out


async def collection_songs(kind: str, cid: str) -> dict:
    data = await fetch("/albums" if kind == "album" else "/playlists", id=cid)
    d = data.get("data") if isinstance(data, dict) else None
    if not isinstance(d, dict):
        return {"title": "", "image": "", "songs": []}
    songs = [s for s in (song(x) for x in (d.get("songs") or [])) if s]
    return {"title": _clean(d.get("name") or d.get("title") or ""), "subtitle": _clean(d.get("subtitle") or d.get("description") or ""),
            "image": _img(d.get("image")), "songs": songs}


MIXED_RAILS = {"trending", "bollywood", "punjabi"}


async def mixed_for(query: str, limit: int = 14) -> list[dict]:
    """JioSaavn plus Pandujaat and Songspk for a home rail, so the home page is not JioSaavn-only."""
    from . import pandujaat
    tasks = [songs_for(query, limit), songspk_for(query, max(6, limit // 2))]
    if pandujaat.enabled():
        tasks.append(pandujaat.search(query, max(4, limit // 2)))
    rows: list[dict] = []
    for part in await asyncio.gather(*tasks, return_exceptions=True):
        if isinstance(part, list):
            rows.extend(part)
    return rows


async def _home_mixed(q: str) -> list[dict]:
    """A small home mix: Saavn + iTunes + PagalWorld only (no MP3/Apple Music/other sources)."""
    from . import unified
    saavn_task = asyncio.ensure_future(songs_for(q, 30))
    uni_task = asyncio.ensure_future(unified.search_wait(q)) if unified.enabled() else None
    try:
        saavn = curate(await saavn_task, q, 4)
    except Exception:  # noqa: BLE001
        saavn = []
    uni = []
    if uni_task:
        try:
            uni = await uni_task
        except Exception:  # noqa: BLE001
            uni = []
    itunes = curate([x for x in uni if str(x.get("via") or "") == "iTunes"], q, 3)
    pagal = curate([x for x in uni if str(x.get("via") or "") == "PagalWorld"], q, 3)
    out, seen = [], set()
    for i in range(4):
        for part in (saavn, itunes, pagal):
            if i >= len(part):
                continue
            row = part[i]
            key = re.sub(r"[^a-z0-9]+", "", (row.get("title") or "").lower().split("(")[0]) + "|" + re.sub(r"[^a-z0-9]+", "", (row.get("artist") or "").lower().split(",")[0])
            if key in seen:
                continue
            seen.add(key)
            out.append(row)
    return out[:10]


async def home() -> dict:
    from . import ytmusic
    yt_task = asyncio.ensure_future(ytmusic.search("new hindi songs", 20)) if ytmusic.enabled() else None
    mixed = await _home_mixed("new hindi songs")
    yt = []
    if yt_task:
        try:
            yt = curate(await yt_task, "new hindi songs", 10)
        except Exception:  # noqa: BLE001
            yt = []
    rails = []
    if yt:
        rails.append({"id": "ytmusic", "title": "YT Music", "emoji": "▶️", "songs": yt, "seeAll": True, "query": "new hindi songs", "source": "yt"})
    if mixed:
        rails.append({"id": "mixed", "title": "Saavn · iTunes · PagalWorld", "emoji": "✨", "songs": mixed, "seeAll": True, "query": "new hindi songs", "source": "various"})
    if not rails:
        raise RuntimeError("music source returned no songs")
    return {"categories": [], "rails": rails, "playlists": [], "albums": []}

async def _safe(coro):
    try:
        return await coro
    except Exception:  # noqa: BLE001
        return []


# ------------------------------------------------------------------ lyrics (LRCLIB: free, no key; synced lines when it has them)

_LRC = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")
_lyr: dict[str, tuple[float, dict]] = {}


def _parse_lrc(text: str) -> list[dict]:
    out = []
    for ln in (text or "").splitlines():
        stamps = _LRC.findall(ln)
        body = _LRC.sub("", ln).strip()
        for m, sec in stamps:
            out.append({"t": round(int(m) * 60 + float(sec), 2), "x": body[:200]})
    out.sort(key=lambda r: r["t"])
    return out


async def lyrics_for(title: str, artist: str, duration: int = 0) -> dict:
    """{'synced': bool, 'lines': [{'t': seconds, 'x': text}]}; plain lyrics come with t = -1. Never raises: empty lines = none found."""
    title = re.sub(r"\s*[\(\[].*?[\)\]]", "", title or "").strip()[:100]
    artist = (artist or "").split(",")[0].strip()[:80]
    key = f"{title}|{artist}|{duration}".lower()
    hit = _lyr.get(key)
    if hit and time.time() - hit[0] < 86400:
        return hit[1]
    res = {"synced": False, "lines": []}
    hdr = {"Accept": "application/json", "User-Agent": "EllaGaming/1.0 (Telegram Mini App)"}
    cands: list = []
    try:
        for url in (f"https://lrclib.net/api/get?{urlencode({'track_name': title, 'artist_name': artist, **({'duration': duration} if duration else {})})}",
                    f"https://lrclib.net/api/search?{urlencode({'track_name': title, 'artist_name': artist})}",
                    f"https://lrclib.net/api/search?{urlencode({'q': (title + ' ' + artist).strip()})}"):
            status, _h, body = await asyncio.to_thread(http_get, url, hdr, 10, 1024 * 1024)
            if status != 200:
                continue
            d = json.loads(body.decode("utf-8", "replace"))
            cands = [d] if isinstance(d, dict) else [x for x in d if isinstance(x, dict)]
            if any(c.get("syncedLyrics") or c.get("plainLyrics") for c in cands):
                break
    except Exception as e:  # noqa: BLE001
        log.warning("lyrics lookup failed: %s", e)
    cands.sort(key=lambda c: (not c.get("syncedLyrics"), abs((c.get("duration") or 0) - duration) if duration else 0))
    for c in cands:
        if c.get("syncedLyrics"):
            lines = _parse_lrc(c["syncedLyrics"])
            if lines:
                res = {"synced": True, "lines": lines}
                break
        if c.get("plainLyrics"):
            res = {"synced": False, "lines": [{"t": -1, "x": x.strip()[:200]} for x in c["plainLyrics"].splitlines()][:300]}
            break
    if not res["lines"]:
        try:
            url = f"https://api.lyrics.ovh/v1/{quote(artist, safe='')}/{quote(title, safe='')}"
            status, _h, body = await asyncio.to_thread(http_get, url, hdr, 10, 1024 * 1024)
            if status == 200:
                text = str(json.loads(body.decode("utf-8", "replace")).get("lyrics") or "")
                lines = [{"t": -1, "x": x.strip()[:200]} for x in text.splitlines() if x.strip()][:300]
                if lines:
                    res = {"synced": False, "lines": lines}
        except Exception as e:  # noqa: BLE001
            log.warning("lyrics fallback failed: %s", e)
    if res["lines"] or True:
        if len(_lyr) > 300:
            _lyr.clear()
        _lyr[key] = (time.time() if res["lines"] else time.time() - 82800, res)   # misses are retried after an hour
    return res
