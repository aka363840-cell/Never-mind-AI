"""Ella Gaming HTTP API + static Mini App host (Starlette / ASGI)."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import sys
import os
import random
import time
from urllib.parse import urlparse
from pathlib import Path
from datetime import datetime

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import auth, bedroom, categories, library, music, premium, unified, ytmusic
from .catalogue import SLUG_RX, Catalogue
from .config import Settings, load
from .db import Database
from .ratelimit import RateLimiter
from .scanner import Scanner

log = logging.getLogger("ella.app")
NICK_RX = re.compile(r"^[\w .\-'’·!?+*~()\[\]]{1,24}$", re.UNICODE)
PLATFORM_RX = re.compile(r"^[a-z0-9_.-]{0,24}$")
class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str = "", headers: dict | None = None):
        self.status, self.code, self.message, self.headers = status, code, message or code, headers or {}


def jerr(e: ApiError) -> JSONResponse:
    return JSONResponse({"error": e.code, "message": e.message}, status_code=e.status, headers=e.headers)


# ----------------------------------------------------------------------------------------------- helpers
def client_ip(request: Request, st: Settings) -> str:
    if st.trust_proxy:
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            return xff.split(",")[-1].strip()[:64]          # last hop = the one our own proxy appended
    return request.client.host if request.client else "unknown"


def S(request: Request) -> Settings:
    return request.app.state.st


def limit_ip(request: Request, per_min: int | None = None, bucket: str = "ip") -> None:
    st = S(request)
    wait = request.app.state.rl.hit(f"{bucket}:{client_ip(request, st)}", per_min or st.rate_ip_per_min)
    if wait:
        raise ApiError(429, "rate_limited", "Too many requests - slow down a little.", {"Retry-After": str(int(wait) + 1)})


async def authed(request: Request, write: bool = False) -> int:
    h = request.headers.get("authorization", "")
    if not h.lower().startswith("bearer "):
        raise ApiError(401, "unauthorized", "Missing token")
    try:
        uid = auth.read_token(h[7:].strip(), S(request).session_secret)
    except auth.AuthError as e:
        raise ApiError(401, e.code, "Session expired" if e.code == "token_expired" else "Invalid token")
    if write:
        wait = request.app.state.rl.hit(f"user:{uid}", S(request).rate_write_per_min)
        if wait:
            raise ApiError(429, "rate_limited", "Too many requests - slow down a little.", {"Retry-After": str(int(wait) + 1)})
    return uid


async def body(request: Request) -> dict:
    if int(request.headers.get("content-length") or 0) > 16384:
        raise ApiError(413, "too_large")
    try:
        data = await request.json()
    except Exception:
        raise ApiError(400, "bad_json", "Body must be JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "bad_json", "Body must be a JSON object")
    return data


def int_param(request: Request, name: str, default: int, lo: int, hi: int) -> int:
    raw = request.query_params.get(name)
    if raw is None or raw == "":
        return default
    try:
        v = int(raw)
    except ValueError:
        raise ApiError(400, "bad_param", f"{name} must be an integer")
    return max(lo, min(hi, v))


def slug_param(slug: str) -> str:
    if not SLUG_RX.match(slug or ""):
        raise ApiError(400, "bad_slug")
    return slug


def public_player(p: dict) -> dict:
    return {"id": p["tg_id"], "first_name": p["first_name"], "last_name": p["last_name"], "username": p["username"],
            "photo_url": p["photo_url"], "nickname": p["nickname"], "display_name": p["nickname"] or p["first_name"] or p["username"] or "Player",
            "created_at": p["created_at"]}


def cards(cat: Catalogue, slugs: list[str]) -> list[dict]:
    return [cat.card(s) for s in slugs if cat.is_eligible(s)]


def history_rows(cat: Catalogue, rows: list[dict]) -> list[dict]:
    out = []
    for h in rows:
        available = cat.is_eligible(h["slug"])
        game = cat.card(h["slug"]) if available else {"slug": h["slug"], "name": h["slug"], "emoji": "", "categories": [], "thumbnail": ""}
        out.append({"game": game, "started_at": h["started_at"], "duration_s": h["duration_s"], "available": available})
    return out


def recent_cards(cat: Catalogue, rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        if cat.is_eligible(r["slug"]):
            card = cat.card(r["slug"])
            card["last_played_at"] = r["last_played_at"]
            card["play_count"] = r["play_count"]
            out.append(card)
    return out


# ----------------------------------------------------------------------------------------------- routes
async def ads_txt(request: Request):
    """/ads.txt for ad partners (GamePix verifies it). ELLA_ADS_TXT (if set) wins, else the bundled ella_server/ads.txt."""
    body = (os.getenv("ELLA_ADS_TXT", "") or "").replace("\\n", "\n").strip()
    if not body:
        try:
            body = (Path(__file__).with_name("ads.txt")).read_text("utf-8").strip()
        except OSError:
            body = ""
    if not body:
        return Response("# ads.txt not set\n", media_type="text/plain", status_code=404)
    return Response(body + "\n", media_type="text/plain", headers={"Cache-Control": "no-cache"})


async def healthz(request: Request):
    cat: Catalogue = request.app.state.cat
    sc = request.app.state.scanner
    rep = cat.report()
    return JSONResponse({"ok": True, "scan": sc.status(), "verdicts": rep["verdicts"], "exclusion_reasons": rep["exclusion_reasons"], "games_loaded": len(cat.games), "eligible": len(cat.eligible_slugs()),
                         "catalogue_error": cat.last_error, "feed_entries": cat.raw_count, "dropped": cat.invalid_count,
                         "dropped_examples": cat.invalid[:3], "fetched_at": int(cat.fetched_at)})


async def auth_telegram(request: Request):
    st = S(request)
    limit_ip(request, st.rate_auth_per_min, "auth")
    data = await body(request)
    try:
        info = auth.validate_init_data(data.get("initData", ""), st.bot_token, st.init_data_max_age)
    except auth.AuthError as e:
        status = 503 if e.code == "server_misconfigured" else 401
        raise ApiError(status, e.code, str(e))
    player = await request.app.state.db.upsert_player(info["user"])
    token = auth.make_token(player["tg_id"], st.session_secret, st.token_ttl)
    return JSONResponse({"token": token, "expires_in": st.token_ttl, "player": public_player(player)})


def _bot_profile_call(url: str, secret: str, uid: int) -> dict:
    import hashlib, hmac, json, urllib.request
    ts = int(time.time())
    sig = hmac.new(secret.encode(), f"{uid}.{ts}".encode(), hashlib.sha256).hexdigest()
    req = urllib.request.Request(url + "/link/profile", data=json.dumps({"uid": uid, "ts": ts}).encode(),
                                 headers={"Content-Type": "application/json", "X-Sig": sig}, method="POST")
    with urllib.request.urlopen(req, timeout=4) as r:
        return json.loads(r.read(20000))


async def bot_profile(request: Request):
    """The player's bot account (level, diamonds, streak) - read-only; {"enabled": false} when the link isn't configured."""
    limit_ip(request)
    uid = await authed(request)
    st = S(request)
    if not (st.bot_link_url and st.bot_link_secret):
        return JSONResponse({"enabled": False}, headers={"Cache-Control": "private, no-store"})
    try:
        d = await asyncio.to_thread(_bot_profile_call, st.bot_link_url, st.bot_link_secret, uid)
    except Exception:
        log.warning("bot link call failed", exc_info=True)
        return JSONResponse({"enabled": True, "linked": False, "error": True}, headers={"Cache-Control": "private, no-store"})
    return JSONResponse({"enabled": True, **{k: d.get(k) for k in ("linked", "name", "level", "xp", "xp_need", "diamonds", "bank", "kills", "wins", "streak", "title")}},
                        headers={"Cache-Control": "private, no-store"})


async def me(request: Request):
    limit_ip(request)
    uid = await authed(request)
    db, cat = request.app.state.db, request.app.state.cat
    p = await db.get_player(uid)
    if not p:
        raise ApiError(401, "unauthorized", "Unknown player")
    favs = await db.favorites(uid)
    hist = await db.history(uid, 30)
    recent = await db.recent(uid, 20)
    stats = await db.stats(uid)
    return JSONResponse({
        "player": public_player(p), "favorite_slugs": favs,
        "favorites": cards(cat, favs)[:120],
        "recent": recent_cards(cat, recent)[:20],
        "history": history_rows(cat, hist),
        "stats": {**stats, "favorites": len(favs)},
    })


async def patch_me(request: Request):
    limit_ip(request)
    uid = await authed(request, write=True)
    data = await body(request)
    nick = data.get("nickname")
    if not isinstance(nick, str):
        raise ApiError(400, "bad_param", "nickname must be a string")
    nick = nick.strip()
    if nick and not NICK_RX.match(nick):
        raise ApiError(400, "bad_nickname", "Nicknames can be 1-24 letters, numbers and simple punctuation")
    await request.app.state.db.set_nickname(uid, nick)
    return JSONResponse({"player": public_player(await request.app.state.db.get_player(uid))})


def _loaded(request: Request) -> Catalogue:
    cat: Catalogue = request.app.state.cat
    if not cat.games:
        raise ApiError(503, "catalogue_unavailable", "The game catalogue is loading or temporarily unavailable.", {"Retry-After": "5"})
    return cat


PREMIUM_OWN = 3                                          # our own tables: UNO, Ludo, Chess (counted in the totals)


# ----------------------------------------------------------------------------------------------- music (Listen tab)
async def music_home(request: Request):
    limit_ip(request)
    await authed(request)
    try:
        return JSONResponse(await music.home(), headers={"Cache-Control": "private, no-store"})
    except RuntimeError as e:
        raise ApiError(503, "music_unavailable", str(e))


async def unified_health(request: Request):
    limit_ip(request, 20, "uhealth")
    return JSONResponse(await unified.health(), headers={"Cache-Control": "no-store"})


async def unified_audio(request: Request):
    """A song of the unified API as a plain audio file (token as a query parameter, because <audio> cannot send headers)."""
    limit_ip(request, 240, "uaudio")
    try:
        auth.read_token(request.query_params.get("t", ""), S(request).session_secret)
    except auth.AuthError:
        raise ApiError(401, "unauthorized", "Invalid token")
    if os.getenv("UNIFIED_PROXY", "0") != "1":              # default: redirect to the site's CDN (no audio bytes through our server) when that site lets our player in
        try:
            link = await unified.audio_link(request.query_params.get("k", ""))
        except RuntimeError:
            raise ApiError(502, "unavailable", "This song is not available right now")
        origin = f"{request.url.scheme}://{request.headers.get('host', request.url.netloc)}"
        if await unified.direct_ok(link, origin):
            return RedirectResponse(link, status_code=302, headers={"Cache-Control": "private, max-age=600"})
    try:
        path = await unified.audio_file(request.query_params.get("k", ""))
    except RuntimeError:
        raise ApiError(502, "unavailable", "This song is not available right now")
    mt = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".mp4": "audio/mp4"}.get(path.suffix, "audio/mpeg")
    return FileResponse(path, media_type=mt, headers={"Cache-Control": "private, max-age=3600"})


async def ytmusic_audio(request: Request):
    """A YouTube Music song as a plain audio file (token as a query parameter, because <audio> cannot send headers)."""
    limit_ip(request, 240, "yaudio")
    try:
        auth.read_token(request.query_params.get("t", ""), S(request).session_secret)
    except auth.AuthError:
        raise ApiError(401, "unauthorized", "Invalid token")
    try:
        path = await ytmusic.audio_file(request.query_params.get("v", ""))
    except RuntimeError:
        raise ApiError(502, "unavailable", "This song is not available right now")
    mt = {".m4a": "audio/mp4", ".mp4": "audio/mp4", ".webm": "audio/webm", ".opus": "audio/ogg", ".mp3": "audio/mpeg"}.get(path.suffix, "audio/mp4")
    return FileResponse(path, media_type=mt, headers={"Cache-Control": "private, max-age=3600"})


async def ytmusic_health(request: Request):
    limit_ip(request, 20, "yhealth")
    return JSONResponse(await ytmusic.health(), headers={"Cache-Control": "no-store"})


_NON_OFFICIAL = re.compile(r"\b(remix|re-?mix|mix|cover|lo-?fi|slowed|reverb|mashup|medley|instrumental|karaoke|8d|bass ?boosted|trap|dj|edit|nightcore|sped ?up|jhankar)\b", re.I)


def _official_rank(row: dict) -> int:
    return 1 if _NON_OFFICIAL.search(str(row.get("title", ""))) else 0


def _quality_order(saavn: list[dict], uni: list[dict], q: str = "", yt: list[dict] | None = None) -> list[dict]:
    """Official songs from every source first (then remixes/covers/lo-fi); inside each group the best answer to the search comes first,
    ties keep the source order JioSaavn, unified, YT Music."""
    yt = yt or []
    rows = [row for row in saavn + uni + yt if row]
    if q:
        for part, trust in ((saavn, 5), (uni, 3), (yt, 1)):
            for row in part:
                if row:
                    row["rel"] = music.relevance(row, q, trust)
    return sorted(rows, key=lambda r: (_official_rank(r), -(r.get("rel") or 0)))


async def _mixed(q: str, page: int, limit: int = 50) -> list[dict]:
    """JioSaavn, the unified API and YT Music in one list (page 1 only), ordered by audio quality. Slow providers never hold the list up for long."""
    if page != 1:
        return await music.songs_for(q, limit, page)
    saavn_task = asyncio.ensure_future(music.deep_songs(q, limit, page))
    uni_task = asyncio.ensure_future(unified.search_wait(q)) if unified.enabled() else None   # starts now, overlaps the two catalogs
    yt_task = asyncio.ensure_future(ytmusic.search(q, 10)) if ytmusic.enabled() else None
    err = None
    try:
        saavn = await saavn_task
    except RuntimeError as e:
        saavn, err = [], e
    uni = await unified.mix(q, saavn, limit) if unified.enabled() else []
    if uni_task:
        uni_task.cancel()
    yt = []
    if yt_task:
        try:
            yt = await yt_task
        except Exception as e:  # noqa: BLE001
            log.warning("yt music search failed: %s", e)
    if err and not saavn and not uni and not yt:
        raise err
    return _quality_order(saavn, uni, q, yt)


SEARCH_PAGE = 5


def _row_key(row: dict) -> str:
    return unified.dkey(row.get("title", ""), row.get("artist", ""))


def _dedupe_rows(rows: list[dict]) -> list[dict]:
    out, seen = [], set()
    for row in rows:
        if not row:
            continue
        key = _row_key(row)
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        out.append(row)
    return out


async def _various_page(q: str, page: int, limit: int = SEARCH_PAGE) -> tuple[list[dict], bool]:
    """iTunes + PagalWorld first, then the remaining unified providers."""
    try:
        uni = await unified.search_wait(q) if unified.enabled() else []
    except Exception:  # noqa: BLE001
        uni = []
    itunes, pagal, other = [], [], []
    for row in uni:
        via = str(row.get("via") or "")
        if via == "JioSaavn":
            continue
        row["rel"] = music.relevance(row, q, 3)
        if via == "iTunes":
            itunes.append(row)
        elif via == "PagalWorld":
            pagal.append(row)
        else:
            other.append(row)
    for part in (itunes, pagal):
        part.sort(key=lambda r: (_official_rank(r), -(r.get("rel") or 0)))
    top = []
    for i in range(max(len(itunes), len(pagal))):
        if i < len(itunes):
            top.append(itunes[i])
        if i < len(pagal):
            top.append(pagal[i])
    rows = _dedupe_rows(top[:10] + other)
    start = (page - 1) * limit
    end = start + limit
    return rows[start:end], end < len(rows)


async def _source_page(q: str, src: str, page: int, limit: int = SEARCH_PAGE) -> tuple[list[dict], bool]:
    if src in ("jio", "saavn"):
        rows = await music.deep_songs(q, limit, page)
        return rows[:limit], len(rows) >= limit
    if src == "yt":
        rows = await ytmusic.search_page(q, page, limit)
        return rows, len(rows) >= limit
    if src in ("various", "uni"):
        return await _various_page(q, page, limit)
    rows = await _mixed(q, page, limit)
    return rows[:limit], len(rows) >= limit


BLEND = "SUYSUYSUYS"        # one batch = 10 songs: 4 JioSaavn : 3 unified API (incl. PagalWorld) : 3 YT Music


def _blend(pools: dict) -> list[list[dict]]:
    """Batches of 10 in the ratio 4:3:3. A source that runs dry hands its slots to the next (S -> U -> Y)."""
    ptr, batches = {k: 0 for k in pools}, []
    while any(ptr[k] < len(pools[k]) for k in pools):
        batch = []
        for k in BLEND:
            kk = next((x for x in (k, "S", "U", "Y") if ptr[x] < len(pools[x])), None)
            if kk is None:
                break
            batch.append(pools[kk][ptr[kk]])
            ptr[kk] += 1
        batches.append(batch)
    return batches


def _weave(rows: list[dict]) -> list[dict]:
    """Unified rows with PagalWorld woven in (2 others : 1 PagalWorld) so Pagal is part of the unified share."""
    pg = [x for x in rows if x.get("via") == "PagalWorld"]
    ot = [x for x in rows if x.get("via") != "PagalWorld"]
    out = []
    while ot or pg:
        out += ot[:2]
        ot = ot[2:]
        out += pg[:1]
        pg = pg[1:]
    return out


_blend_cache: dict = {}


async def _blended_search(q: str, page: int) -> tuple[list[dict], bool]:
    """Search as ONE list: 4 JioSaavn, 3 unified, 3 YT Music per page (kept 3 minutes so 'More songs' continues the same list)."""
    import time as _t
    hit = _blend_cache.get(q.lower())
    if hit and _t.time() - hit[0] < 180:
        batches = hit[1]
    else:
        async def safe(coro):
            try:
                return await coro
            except Exception as e:  # noqa: BLE001
                log.warning("search part failed: %s", str(e)[:100])
                return []
        saavn = await safe(music.deep_songs(q, 40, 1))
        uni, yt = await asyncio.gather(
            safe(unified.mix(q, saavn, 30)) if unified.enabled() else asyncio.sleep(0, []),
            safe(asyncio.wait_for(ytmusic.search(q, 20), 12)) if ytmusic.enabled() else asyncio.sleep(0, []))
        if not (saavn or uni or yt):
            raise RuntimeError("music source returned no songs")
        for part, trust in ((saavn, 5), (uni, 3), (yt, 1)):
            for row in part:
                row["rel"] = music.relevance(row, q, trust)
        seen = set()

        def pick(rows):                                              # duplicates across sources are fine (each keeps its own badge), only repeats inside one source go
            out, seen = [], set()
            for x in sorted((r for r in rows if r), key=lambda r: (_official_rank(r), -(r.get("rel") or 0))):
                k = _row_key(x)
                if k and k in seen:
                    continue
                seen.add(k)
                out.append(x)
            return out
        batches = _blend({"S": pick(saavn), "U": pick(_weave([x for x in uni if x.get("via") != "JioSaavn"])), "Y": pick(yt)})
        if len(_blend_cache) > 100:
            _blend_cache.clear()
        _blend_cache[q.lower()] = (_t.time(), batches)
    return (batches[page - 1] if page <= len(batches) else []), page < len(batches)


async def _yt_vibe(vid: str, q: str) -> list[dict]:
    """YT Music's radio of the playing song (same vibe, any artist); a plain search only when the radio is empty."""
    rows = await ytmusic.radio(vid, q, 20)
    return rows or await asyncio.wait_for(ytmusic.search(q, 10), 12)


async def music_related(request: Request):
    """Autoplay: songs with the same vibe as the playing one. JioSaavn's own suggestions first, then the same film/album and the same artist,
    plus the unified API; mostly JioSaavn + unified, PagalWorld only as a small share. Official tracks only (unless the playing song is an edit)."""
    limit_ip(request)
    await authed(request)
    qp = request.query_params
    title = qp.get("title", "").strip()[:100]
    artist = qp.get("artist", "").split(",")[0].strip()[:80]
    album = qp.get("album", "").strip()[:80]
    sid = qp.get("id", "").strip()[:24]
    if len(artist or title) < 2:
        return JSONResponse({"songs": []})
    edit_ok = bool(music.NON_OFFICIAL.search(title))

    async def safe(coro):
        try:
            return await coro
        except Exception as e:  # noqa: BLE001
            log.warning("related part failed: %s", str(e)[:100])
            return []

    sugg, by_album, by_artist = await asyncio.gather(
        safe(music.suggestions(sid, 20)),
        safe(music.songs_for(album, 20) if len(album) > 2 and album.lower() != title.lower() else asyncio.sleep(0, [])),
        safe(music.songs_for(artist or title, 30)))
    saavn = [x for part in (sugg, by_album, by_artist) for x in part]       # Saavn's own suggestions = same vibe come first
    uni, yt = await asyncio.gather(
        safe(unified.mix(album if len(album) > 2 else (title or artist), saavn, 20)) if unified.enabled() else asyncio.sleep(0, []),
        safe(_yt_vibe(qp.get("yt", "").strip()[:16], f"{artist} {title}".strip())) if ytmusic.enabled() else asyncio.sleep(0, []))
    same = re.sub(r"\W+", "", re.sub(r"\s*[\(\[].*?[\)\]]", "", title).lower())
    seen = {same}

    same_artist = {"n": 0}                                                  # autoplay = same VIBE: the playing artist may appear, but only a few times
    me = re.sub(r"\W+", "", artist.lower())

    def pick(rows):
        out = []
        for x in rows:
            if me and re.sub(r"\W+", "", str(x.get("artist", "").split(",")[0]).lower()) == me:
                if same_artist["n"] >= 4:
                    continue
                same_artist["n"] += 1
            k = re.sub(r"\W+", "", re.sub(r"\s*[\(\[].*?[\)\]]", "", x["title"]).lower())
            if k in seen:
                continue
            if not edit_ok and music.NON_OFFICIAL.search(x["title"]):
                continue
            seen.add(k)
            out.append(x)
        return out
    pools = {"S": pick(saavn), "U": pick(_weave([x for x in uni if x.get("via") != "JioSaavn"])), "Y": pick(yt)}
    batches = _blend(pools)
    page = int_param(request, "page", 1, 1, 20)
    return JSONResponse({"songs": batches[page - 1] if page <= len(batches) else [], "more": page < len(batches)},
                        headers={"Cache-Control": "private, max-age=600"})


async def music_search(request: Request):
    limit_ip(request)
    await authed(request)
    q = request.query_params.get("q", "").strip()[:80]
    if len(q) < 2:
        raise ApiError(400, "bad_param", "Type at least 2 letters")
    kind = request.query_params.get("type", "songs")
    page = int_param(request, "page", 1, 1, 40)
    src = request.query_params.get("src", "").strip().lower()
    try:
        if kind == "songs":
            if src in ("jio", "saavn", "yt", "various", "uni"):
                songs, more = await _source_page(q, src, page)
                return JSONResponse({"songs": songs, "more": more, "albums": []},
                                    headers={"Cache-Control": "private, no-store"})
            songs, more = await _blended_search(q, page)
            return JSONResponse({"songs": songs, "more": more, "albums": []},
                                headers={"Cache-Control": "private, no-store"})
        if kind in ("playlist", "album"):
            items = await music.collections_for(q, kind, 20)
            return JSONResponse({"items": items})
    except RuntimeError as e:
        raise ApiError(503, "music_unavailable", str(e))
    raise ApiError(400, "bad_param", "type")


async def music_lyrics(request: Request):
    limit_ip(request)
    await authed(request)
    qp = request.query_params
    try:
        dur = int(float(qp.get("d", "0") or 0))
    except ValueError:
        dur = 0
    return JSONResponse(await music.lyrics_for(qp.get("t", "")[:100], qp.get("a", "")[:100], dur), headers={"Cache-Control": "private, max-age=3600"})


async def music_category(request: Request):
    limit_ip(request)
    await authed(request)
    c = music.CAT.get(request.path_params["cid"])
    if not c:
        raise ApiError(404, "not_found")
    page = int_param(request, "page", 1, 1, 20)
    try:
        songs, more = await _blended_search(c[3], page)                  # same 4:3:3 blend as everywhere
        out = {"title": c[1], "emoji": c[2], "songs": songs, "more": more, "q": c[3]}
        if page == 1:                                   # playlists of this category (a failure here never breaks the songs)
            try:
                out["playlists"] = (await music.collections_for(c[3], "playlist", 10))[:10]
            except Exception:  # noqa: BLE001
                out["playlists"] = []
        return JSONResponse(out)
    except RuntimeError as e:
        raise ApiError(503, "music_unavailable", str(e))


async def music_collection(request: Request):
    limit_ip(request)
    await authed(request)
    kind, cid = request.path_params["kind"], request.path_params["cid"]
    if kind not in ("playlist", "album") or not cid.replace("_", "").replace("-", "").isalnum() or len(cid) > 40:
        raise ApiError(400, "bad_param")
    try:
        return JSONResponse(await music.collection_songs(kind, cid))
    except RuntimeError as e:
        raise ApiError(503, "music_unavailable", str(e))


async def home(request: Request):
    limit_ip(request)
    uid = await authed(request)
    cat, db = _loaded(request), request.app.state.db
    pop = await db.popularity()
    if sum(pop.values()) > 0:
        popular = cat.search(sort="popular", popularity=pop)[:20]
    else:
        popular = cat.featured(20, day=int(time.time() // 86400) + 1000)
    favs = await db.favorites(uid)
    recent = await db.recent(uid, 12)
    stats = await db.stats(uid)
    sc: Scanner = request.app.state.scanner
    counts = cat.counts()
    day_rng = random.Random(int(time.time() // 86400))                    # the same shuffle all day, a fresh one tomorrow
    rails = []
    for c in sorted(categories.CATEGORIES, key=lambda c: -counts[c["id"]]):
        slugs = cat.search(category=c["id"])
        if len(slugs) >= 6 and len(rails) < 8:
            rails.append({"id": c["id"], "name": c["name"], "count": counts[c["id"]], "items": [cat.card(x) for x in day_rng.sample(slugs, min(14, len(slugs)))]})
    return JSONResponse({
        "rails": rails,
        "featured": [cat.card(s) for s in cat.featured(12)],
        "popular": [cat.card(s) for s in popular],
        "recent": recent_cards(cat, recent)[:12],
        "stats": {**stats, "favorites": len(favs)},
        "favorites": cards(cat, favs)[:12], "favorite_slugs": favs,
        "categories": [{**c, "count": counts[c["id"]]} for c in categories.CATEGORIES],
        "total_games": len(cat.eligible_slugs()) + PREMIUM_OWN, "premium_total": len(cat.top_slugs()) + PREMIUM_OWN, "verifying": sc.status()["pending"] if sc.running else 0,
    }, headers={"Cache-Control": "private, no-store"})


async def leaderboard(request: Request):
    """Top players by points. ?period=week (last 7 days) or all. Also returns the caller's own row/rank."""
    uid = await authed(request)
    limit_ip(request)
    period = request.query_params.get("period", "week")
    if period not in ("week", "all"):
        raise ApiError(400, "bad_request", "period must be week or all")
    cat = _loaded(request)
    rows = await request.app.state.db.leaderboard(7 if period == "week" else None, 100)
    out, me = [], None
    for i, r in enumerate(rows, 1):
        top = [{"slug": g, "name": c["name"], "emoji": c.get("emoji", ""), "thumbnail": c.get("thumbnail", "")}
               for g in r["top"] if cat.is_eligible(g) for c in [cat.card(g)]]
        item = {"rank": i, "id": r["id"], "name": r["name"], "photo_url": r["photo_url"], "points": r["points"], "sessions": r["sessions"],
                "games_played": r["games_played"], "tables": r["tables"], "wins": r["wins"], "minutes": r["seconds"] // 60, "top_games": top, "me": r["id"] == uid}
        out.append(item)
        if item["me"]:
            me = item
    return JSONResponse({"period": period, "players": out[:50], "me": me,
                         "scoring": {"session": 10, "minute": 1, "minute_cap_per_session": 30, "new_game": 20, "table": 15, "win": 35}})


async def games(request: Request):
    limit_ip(request)
    await authed(request)
    cat = _loaded(request)
    q = request.query_params.get("q", "")[:60]
    category = request.query_params.get("category", "")
    sort = request.query_params.get("sort", "az")
    if category and category not in categories.IDS:
        raise ApiError(400, "bad_param", "unknown category")
    if sort not in ("az", "popular"):
        raise ApiError(400, "bad_param", "unknown sort")
    offset, limit = int_param(request, "offset", 0, 0, 100000), int_param(request, "limit", 24, 1, 48)
    pop = await request.app.state.db.popularity() if sort == "popular" else None
    found = cat.search(q, category, sort, pop)
    if request.query_params.get("top") == "1":           # Trending tab: only the best games, best first
        top = cat.top_slugs()
        rank = {s: i for i, s in enumerate(top)}
        found = sorted((s for s in found if s in rank), key=lambda s: rank[s]) if not q else [s for s in found if s in rank]
    sc: Scanner = request.app.state.scanner
    return JSONResponse({"items": [cat.card(s) for s in found[offset:offset + limit]], "total": len(found),
                         "next_offset": offset + limit if offset + limit < len(found) else None,
                         "verifying": sc.status()["pending"] if sc.running else 0},
                        headers={"Cache-Control": "private, max-age=30"})


async def game_detail(request: Request):
    limit_ip(request)
    uid = await authed(request)
    cat = _loaded(request)
    slug = slug_param(request.path_params["slug"])
    if not cat.is_eligible(slug):
        raise ApiError(404, "game_unavailable", "This game is not available.")
    return JSONResponse({**cat.detail(slug), "favorite": slug in set(await request.app.state.db.favorites(uid))})


async def favorite(request: Request):
    limit_ip(request)
    uid = await authed(request, write=True)
    cat = _loaded(request)
    slug = slug_param(request.path_params["slug"])
    on = request.method == "PUT"
    if on and not cat.is_eligible(slug):
        raise ApiError(404, "game_unavailable", "This game is not available.")
    ok = await request.app.state.db.set_favorite(uid, slug, on)
    if not ok:
        raise ApiError(409, "favorites_full", "You reached the favourites limit.")
    return JSONResponse({"slug": slug, "favorite": on})


async def session_start(request: Request):
    limit_ip(request)
    uid = await authed(request, write=True)
    cat = _loaded(request)
    data = await body(request)
    slug = slug_param(data.get("slug", ""))
    if not cat.is_eligible(slug):
        raise ApiError(404, "game_unavailable", "This game is not available.")
    platform = str(data.get("platform", "")).lower()
    sid = await request.app.state.db.start_session(uid, slug, platform if PLATFORM_RX.match(platform) else "")
    return JSONResponse({"session_id": sid, "play_url": cat.embed_url(slug), "game": cat.detail(slug)})


async def session_touch(request: Request):
    limit_ip(request)
    uid = await authed(request, write=True)
    try:
        sid = int(request.path_params["sid"])
    except ValueError:
        raise ApiError(400, "bad_param")
    ended = request.url.path.endswith("/end")
    if not await request.app.state.db.touch_session(uid, sid, ended):
        raise ApiError(404, "no_session")
    return JSONResponse({"ok": True})


async def admin_report(request: Request):
    limit_ip(request)
    uid = await authed(request)
    if uid not in S(request).admin_ids:
        raise ApiError(403, "forbidden")
    cat, sc = request.app.state.cat, request.app.state.scanner
    return JSONResponse({**cat.report(), "scanner": sc.status()})


async def admin_rescan(request: Request):
    limit_ip(request)
    uid = await authed(request, write=True)
    if uid not in S(request).admin_ids:
        raise ApiError(403, "forbidden")
    request.app.state.scanner.start(force=True)
    return JSONResponse({"started": True})


async def api_not_found(request: Request):
    return JSONResponse({"error": "not_found"}, status_code=404)


# ----------------------------------------------------------------------------------------------- middleware
def csp(st: Settings) -> str:
    frames = " ".join(f"https://{h}" if not st.dev else f"http://{h} https://{h}" for h in st.embed_hosts)
    api = " ".join(st.allowed_origins) if not st.serve_frontend else ""
    imgs = " ".join([f"https://{h}" if not st.dev else f"http://{h} https://{h}" for h in st.embed_hosts] + [f"https://{h}" for h in st.image_hosts])
    host = urlparse(st.public_url).netloc
    ws = (f"wss://{host}" + (f" ws://{host}" if st.dev else "")) if host else ""     # Bedroom WebSocket (older Safari does not map 'self' to ws)
    return "; ".join([
        "default-src 'none'",
        "script-src 'self' https://telegram.org",
        "style-src 'self' https://fonts.googleapis.com",
        "font-src https://fonts.gstatic.com",
        f"img-src 'self' data: https://t.me https://*.telegram.org https://*.telesco.pe https://*.saavncdn.com https://*.jiosaavn.com https://*.ytimg.com {imgs} https:",
        "media-src 'self' https://*.saavncdn.com https://*.jiosaavn.com https:",
        f"connect-src 'self' {ws} {api}".strip(),
        f"frame-src {frames}",
        "manifest-src 'self'",
        "base-uri 'none'", "form-action 'none'", "object-src 'none'",
        "frame-ancestors https://web.telegram.org https://webk.telegram.org https://webz.telegram.org https://*.telegram.org",
    ])


class SecurityHeaders:
    """Pure ASGI middleware: security headers on every response + cache policy."""

    def __init__(self, app, st: Settings):
        self.app, self.st, self.csp = app, st, csp(st)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]

        async def wrapped(msg):
            if msg["type"] == "http.response.start":
                h = {k.lower(): v for k, v in msg.get("headers", [])}
                extra = [(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"strict-origin-when-cross-origin"),
                         (b"permissions-policy", b"geolocation=(), microphone=(), camera=(), payment=()"),
                         (b"content-security-policy", self.csp.encode())]
                if b"cache-control" not in h:
                    if path.startswith("/api/") or path == "/healthz":
                        extra.append((b"cache-control", b"no-store"))
                    elif path in ("/", "/index.html"):
                        extra.append((b"cache-control", b"no-cache"))
                    else:
                        extra.append((b"cache-control", b"public, max-age=300"))
                msg["headers"] = list(msg.get("headers", [])) + extra
            await send(msg)
        await self.app(scope, receive, wrapped)


async def api_error_handler(request: Request, exc: ApiError):
    return jerr(exc)


async def unhandled(request: Request, exc: Exception):
    log.exception("unhandled error on %s", request.url.path)
    return JSONResponse({"error": "server_error", "message": "Something went wrong on our side."}, status_code=500)


# ----------------------------------------------------------------------------------------------- app factory
def create_app(st: Settings | None = None) -> Starlette:
    st = st or load()

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette):
        db = Database(st.db_path)
        cat = Catalogue(st)
        scanner = Scanner(st, cat, db)
        app.state.db, app.state.cat, app.state.scanner = db, cat, scanner
        cat.load_disk_cache()
        await scanner.load_verdicts()

        async def maintain():
            while True:
                try:
                    if cat.stale or not cat.games:
                        await cat.refresh(force=True)
                    if st.scan_on_start and cat.games and not scanner.running:
                        scanner.start()
                except Exception:
                    log.exception("maintenance loop error")
                await asyncio.sleep(60 if not cat.games else 900)

        task = asyncio.create_task(maintain())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
            db.close()
            unified.stop_sidecar()

    async def index_page(request: Request):
        return FileResponse(st.web_dir / "index.html", media_type="text/html", headers={"Cache-Control": "no-store"})

    routes = [
        Route("/", index_page, methods=["GET"]),
        Route("/index.html", index_page, methods=["GET"]),
        Route("/healthz", healthz),
        Route("/ads.txt", ads_txt),
        Route("/api/auth/telegram", auth_telegram, methods=["POST"]),
        Route("/api/me", me, methods=["GET"]),
        Route("/api/bot-profile", bot_profile, methods=["GET"]),
        Route("/api/me", patch_me, methods=["PATCH"]),
        Route("/api/home", home, methods=["GET"]),
        Route("/api/leaderboard", leaderboard, methods=["GET"]),
        Route("/api/games", games, methods=["GET"]),
        Route("/api/games/{slug}", game_detail, methods=["GET"]),
        Route("/api/favorites/{slug}", favorite, methods=["PUT", "DELETE"]),
        Route("/api/sessions", session_start, methods=["POST"]),
        Route("/api/sessions/{sid}/ping", session_touch, methods=["POST"]),
        Route("/api/sessions/{sid}/end", session_touch, methods=["POST"]),
        Route("/api/u/audio", unified_audio, methods=["GET"]),
        Route("/api/y/audio", ytmusic_audio, methods=["GET"]),
        Route("/api/ytmusic/health", ytmusic_health, methods=["GET"]),
        Route("/api/unified/health", unified_health, methods=["GET"]),
        Route("/api/music/home", music_home, methods=["GET"]),
        Route("/api/music/search", music_search, methods=["GET"]),
        Route("/api/music/lyrics", music_lyrics, methods=["GET"]),
        Route("/api/music/related", music_related, methods=["GET"]),
        Route("/api/music/category/{cid}", music_category, methods=["GET"]),
        *library.build_routes(sys.modules[__name__]),
        Route("/api/music/{kind}/{cid}", music_collection, methods=["GET"]),
        Route("/api/admin/report", admin_report, methods=["GET"]),
        Route("/api/admin/rescan", admin_rescan, methods=["POST"]),
        *premium.build_routes(sys.modules[__name__]),
        *bedroom.build_routes(sys.modules[__name__]),
        Route("/api/{rest:path}", api_not_found),
    ]
    if st.serve_frontend:
        routes.append(Mount("/", StaticFiles(directory=str(st.web_dir), html=True), name="web"))
    middleware = [Middleware(SecurityHeaders, st=st)]
    if st.allowed_origins:
        middleware.append(Middleware(CORSMiddleware, allow_origins=list(st.allowed_origins), allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                                     allow_headers=["Authorization", "Content-Type"], max_age=600))
    app = Starlette(routes=routes, middleware=middleware, lifespan=lifespan,
                    exception_handlers={ApiError: api_error_handler, Exception: unhandled})
    app.state.st = st
    app.state.rl = RateLimiter()
    return app
