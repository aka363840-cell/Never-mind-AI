"""/getsong <song>: JioSaavn search -> numbered list with buttons -> the song as audio.

Settings (Railway -> Variables, all optional):
    SAAVN_API         base URL(s) of the JioSaavn API, comma separated, tried in order (default: our Cloudflare worker https://jiosaavn-api.aka363840.workers.dev/api, then the old vercel one)
    VK_DELETE_AFTER   seconds until the sent song is removed (default 60, 0 = keep)
    VK_LIST_CLOSE     seconds until the result list is removed (default 300, 0 = keep)
    SEARCH_LIMIT / SEARCH_WINDOW / SEARCH_GAP / TAP_LIMIT / TAP_WINDOW / TAP_GAP   per-user caps (defaults 5/180 s/5 s and 10/120 s/1.5 s)
The old VK-account version of this feature was taken out on request (kept in a zip by the owner)."""
from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import tempfile
import time
import uuid

import aiohttp
from aiogram import F, Router
from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message

log = logging.getLogger("getsong")
router = Router(name="getsong")
bot = None                                   # set by setup(bot)
_tasks: set = set()


def env_str(name: str, default: str = "") -> str:
    v = (os.getenv(name) or default).strip().strip('"').strip("'")
    return v.lstrip("= ").strip()            # a value pasted as "=300" must not crash the bot at start-up


def _num(name: str, default: float, low: float = 0.0) -> float:
    try:
        return max(low, float(env_str(name, str(default)) or default))
    except ValueError:
        return default


SAAVN_APIS = [a.strip().rstrip("/") for a in env_str("SAAVN_API", "https://jiosaavn-api.aka363840.workers.dev/api,https://jiosaavn-api-privatecvc2.vercel.app").split(",") if a.strip()]
SAAVN_API = SAAVN_APIS[0] if SAAVN_APIS else ""
DELETE_AFTER = _num("VK_DELETE_AFTER", 60)
LIST_CLOSE_AFTER = _num("VK_LIST_CLOSE", 300)
SEARCH_LIMIT, SEARCH_WINDOW, SEARCH_GAP = int(_num("SEARCH_LIMIT", 5, 1)), _num("SEARCH_WINDOW", 180, 5), _num("SEARCH_GAP", 5)
TAP_LIMIT, TAP_WINDOW, TAP_GAP = int(_num("TAP_LIMIT", 10, 1)), _num("TAP_WINDOW", 120, 5), _num("TAP_GAP", 1.5)
DOWNLOAD_DIR = os.path.join(tempfile.gettempdir(), "getsong_downloads")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

_file_ids: dict[str, str] = {}               # song link -> Telegram file_id of the audio we already uploaded (a repeat request is instant)
registry: dict[str, dict] = {}               # list key -> {"songs": [...], "ts": time}
_hits: dict[tuple[str, int], list[float]] = {}
_busy: set[int] = set()                      # one job per user at a time


def allow(kind: str, uid: int) -> str | None:
    """None = go ahead (and the user is marked busy); else a short reason."""
    now = time.time()
    limit, window, gap = (SEARCH_LIMIT, SEARCH_WINDOW, SEARCH_GAP) if kind == "search" else (TAP_LIMIT, TAP_WINDOW, TAP_GAP)
    hits = [t for t in _hits.get((kind, uid), []) if now - t < window]
    _hits[(kind, uid)] = hits
    if uid in _busy:
        return "⏳ Your previous song is still on its way."
    if hits and now - hits[-1] < gap:
        return f"⏳ Slow down - wait {int(gap - (now - hits[-1])) + 1}s."
    if len(hits) >= limit:
        return f"⏳ Limit reached ({limit} per {int(window)}s). Try again in {int(window - (now - hits[0])) + 1}s."
    hits.append(now)
    _busy.add(uid)
    return None


def _spawn(coro) -> None:
    t = asyncio.create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


def _delete_later(chat_id: int, msg_id: int, after: float, note: str | None = None) -> None:
    if not after or bot is None:
        return

    async def _go():
        await asyncio.sleep(after)
        try:
            await bot.delete_message(chat_id, msg_id)
        except Exception:
            return
        if note:
            try:
                await bot.send_message(chat_id, note, parse_mode=None)
            except Exception:
                pass
    _spawn(_go())


def _caption(user) -> dict:
    if not user:
        return {}
    return {"caption": f'🎧 Requested by <a href="tg://user?id={int(user.id)}">{html.escape((user.full_name or "User")[:40])}</a>', "parse_mode": "HTML"}


def parse(data) -> list[dict]:
    """Up to 30 songs (the API's maximum; all of them) out of a /search/songs answer (old `primaryArtists` / `link` shape and the newer `artists` / `url` one)."""
    res = (((data or {}).get("data") or {}).get("results")) or []
    out = []
    for r in res:
        if not isinstance(r, dict):
            continue
        link = None
        for d in reversed(r.get("downloadUrl") or []):               # the last entry is the best quality (320 kbps)
            link = (d.get("link") or d.get("url")) if isinstance(d, dict) else (d if isinstance(d, str) else None)
            if link:
                break
        if not link:
            continue
        artists = r.get("primaryArtists")
        if not isinstance(artists, str) or not artists:
            prim = ((r.get("artists") or {}).get("primary")) or []
            artists = ", ".join(str(a.get("name")) for a in prim if isinstance(a, dict) and a.get("name"))
        try:
            dur = int(float(r.get("duration") or 0))
        except (TypeError, ValueError):
            dur = 0
        sg = {"title": html.unescape(str(r.get("name") or "Unknown"))[:100], "artist": html.unescape(artists or "Unknown")[:100], "duration": dur, "url": link}
        out.append(sg)
        if len(out) >= 30:
            break
    return out


async def search(query: str) -> list[dict]:
    """Tries every configured API in order (a host that is down / over quota, e.g. HTTP 402, just hands over to the next)."""
    for api in SAAVN_APIS:
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as sess:
                async with sess.get(f"{api}/search/songs", params={"query": query, "limit": 30}, headers={"User-Agent": "Mozilla/5.0"}) as r:
                    if r.status != 200:
                        log.info("saavn %s HTTP %s", api, r.status)
                        continue
                    songs = parse(await r.json(content_type=None))
            if songs:
                return songs
        except Exception as e:  # noqa: BLE001
            log.info("saavn %s failed: %s", api, e)
    return []


def _mini() -> tuple[str, dict]:
    """Where the unified API lives (inside the mini-app server) and the header that proves we are the bot. ('', {}) when not available."""
    import hashlib
    import hmac
    base, tok = env_str("ELLA_GAMING_URL").rstrip("/"), env_str("BOT_TOKEN")
    if not base.startswith("http") or not tok:
        return "", {}
    return base, {"X-Bot-Key": hmac.new(tok.encode(), b"unified-api-for-bot", hashlib.sha256).hexdigest()[:40]}


async def _unified(query: str) -> list[dict]:
    """Songs of the unified API (PagalWorld, Gaana, Wynk ...), each with `u` and `via`; the audio link is asked for only when one is picked."""
    base, hdr = _mini()
    if not base:
        return []
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as sess:
            async with sess.get(base + "/api/unified/bot-search", params={"q": query}, headers=hdr) as r:
                if r.status != 200:
                    return []
                rows = (await r.json(content_type=None)).get("songs") or []
    except Exception as e:  # noqa: BLE001
        log.info("unified search failed: %s", e)
        return []
    return [{"title": str(x.get("title") or "Unknown")[:100], "artist": str(x.get("artist") or "Unknown")[:100], "duration": int(x.get("duration") or 0),
             "url": "", "u": str(x["u"]), "via": str(x.get("via") or "")} for x in rows if isinstance(x, dict) and x.get("u")]


async def _unified_link(u: str) -> str:
    base, hdr = _mini()
    if not base:
        raise RuntimeError("unified API not reachable")
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40)) as sess:
        async with sess.get(base + "/api/unified/bot-link", params={"k": u}, headers=hdr) as r:
            if r.status != 200:
                raise RuntimeError(f"no link (HTTP {r.status})")
            return str((await r.json(content_type=None)).get("url") or "")


def _dk(sg: dict) -> str:
    return re.sub(r"\W+", "", sg["title"].lower()) + "|" + re.sub(r"\W+", "", sg["artist"].lower().split(",")[0])


async def search_all(query: str) -> list[dict]:
    """JioSaavn first; the unified API's songs follow (marked with their site), without repeats. The unified part never holds the search up for long."""
    saavn, uni = await asyncio.gather(search(query), asyncio.wait_for(_unified(query), 12), return_exceptions=True)
    saavn = saavn if isinstance(saavn, list) else []
    uni = uni if isinstance(uni, list) else []
    seen = {_dk(x) for x in saavn}
    extra_songs = []
    for x in uni:
        if _dk(x) not in seen:
            seen.add(_dk(x))
            extra_songs.append(x)
    return saavn + extra_songs


PAGE = 10                                    # songs per page


def build_list(query: str, songs: list[dict], page: int = 0, key: str | None = None) -> tuple[str, InlineKeyboardMarkup]:
    now = time.time()
    if key is None or key not in registry:
        key = uuid.uuid4().hex[:8]
        registry[key] = {"songs": songs, "ts": now, "q": query}
        for k in [k for k, v in registry.items() if now - v["ts"] > 1800]:
            registry.pop(k, None)
    pages = max(1, -(-len(songs) // PAGE))
    page = min(max(page, 0), pages - 1)
    lo = page * PAGE
    head = f"🎵 {query}" + (f"  ·  page {page + 1}/{pages}" if pages > 1 else "")
    lines = [head, ""]
    for n, sg in enumerate(songs[lo:lo + PAGE], lo + 1):
        d = f" ({sg['duration'] // 60}:{sg['duration'] % 60:02d})" if sg["duration"] else ""
        lines.append(f"{n}. {sg['title']} - {sg['artist']}{d}" + (f"  ✦ {sg['via']}" if sg.get("via") else ""))
    btns = [InlineKeyboardButton(text=str(n), callback_data=f"js|{key}|{n - 1}") for n in range(lo + 1, min(lo + PAGE, len(songs)) + 1)]
    rows = [btns[i:i + 5] for i in range(0, len(btns), 5)]
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="◀ Prev", callback_data=f"jp|{key}|{page - 1}"))
        nav.append(InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data=f"jp|{key}|{page}"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton(text="Next ▶", callback_data=f"jp|{key}|{page + 1}"))
        rows.append(nav)
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


class _Done(Exception):
    """Already sent from the file_id cache."""


async def _send_audio(**kw):
    try:
        return await bot.send_audio(**kw)
    except TelegramRetryAfter as e:
        if e.retry_after > 20:
            raise
        await asyncio.sleep(e.retry_after + 1)
        return await bot.send_audio(**kw)


async def send_song(chat_id: int, sg: dict, user) -> Message:
    """Telegram fetches the file from the link itself; if it refuses, the bytes are downloaded and uploaded."""
    if sg.get("u") and not sg.get("url"):                         # unified-API song: the link is asked for now, not at search time
        sg = {**sg, "url": await _unified_link(sg["u"])}
        if not sg["url"].startswith("https://"):
            raise RuntimeError("no audio link")
    meta = dict(title=sg["title"], performer=sg["artist"], duration=sg["duration"] or None, **_caption(user))
    try:
        await bot.send_chat_action(chat_id=chat_id, action="upload_voice")
    except Exception:
        pass
    sent = None
    fid = _file_ids.get(sg["url"])
    if fid:
        try:
            sent = await _send_audio(chat_id=chat_id, audio=fid, **meta)
        except Exception:
            _file_ids.pop(sg["url"], None)
            sent = None
    path = os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex + ".m4a")
    try:
        if sent is not None:
            raise _Done()
        # upload the bytes ourselves: with a bare link Telegram made a plain "xxx_320.mp4.m4a" document (no title, no player)
        t0 = time.time()
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as sess:
            async with sess.get(sg["url"], headers={"User-Agent": "Mozilla/5.0"}) as r:
                if r.status != 200:
                    raise RuntimeError(f"file HTTP {r.status}")
                size = 0
                with open(path, "wb") as f:
                    async for chunk in r.content.iter_chunked(256 * 1024):
                        size += len(chunk)
                        if size > 45 * 1024 * 1024:
                            raise RuntimeError("file too big")
                        f.write(chunk)
        t1 = time.time()
        log.info("getsong: downloaded %.1f MB in %.1fs", os.path.getsize(path) / 1e6, t1 - t0)
        name = (re.sub(r'[\\/*?:"<>|]', "", f"{sg['artist']} - {sg['title']}").strip()[:80] or "audio") + ".m4a"
        for attempt in (1, 2):                   # aiogram's default 60 s request timeout is too short for a 10 MB upload from Railway
            try:
                sent = await _send_audio(chat_id=chat_id, audio=FSInputFile(path, filename=name), request_timeout=240, **meta)
                log.info("getsong: uploaded to Telegram in %.1fs", time.time() - t1)
                break
            except TelegramNetworkError:
                if attempt == 2:
                    raise
                log.info("getsong: upload timed out, retrying once")
    except _Done:
        pass
    except Exception:
        log.info("getsong: upload failed, trying the link", exc_info=True)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    if sent is None:
        sent = await _send_audio(chat_id=chat_id, audio=sg["url"], **meta)
    try:
        if sent.audio and sent.audio.file_id:
            if len(_file_ids) > 300:
                _file_ids.pop(next(iter(_file_ids)))
            _file_ids[sg["url"]] = sent.audio.file_id
    except Exception:
        pass
    _delete_later(sent.chat.id, sent.message_id, DELETE_AFTER,
                  "🗑 Song removed (copyright / keeping the chat clean). Send /getsong <song name> to get it again.")
    return sent


@router.message(Command("getsong"))
async def cmd_getsong(message: Message, command: CommandObject):
    if not message.from_user:
        return
    query = (command.args or "").strip()[:100]
    if not query:
        await message.reply("Use: /getsong song name", parse_mode=None)
        return
    why = allow("search", message.from_user.id)
    if why:
        await message.reply(why, parse_mode=None)
        return
    try:
        status = await message.reply(f"🔍 Searching: {query}", parse_mode=None)
        songs = await search_all(query)
        if not songs:
            await status.edit_text("❌ Nothing found. Check the spelling or try artist + song name.", parse_mode=None)
            return
        body, kb = build_list(query, songs)
        try:
            await status.edit_text(body, reply_markup=kb, parse_mode=None)
            _delete_later(status.chat.id, status.message_id, LIST_CLOSE_AFTER)
        except Exception:
            m = await message.answer(body, reply_markup=kb, parse_mode=None)
            _delete_later(m.chat.id, m.message_id, LIST_CLOSE_AFTER)
    except Exception:
        log.exception("getsong search failed")
    finally:
        _busy.discard(message.from_user.id)


@router.callback_query(F.data.startswith("jp|"))
async def on_page(cb: CallbackQuery):
    if not cb.message:
        await cb.answer()
        return
    try:
        _, key, pg = cb.data.split("|")
        rec = registry[key]
        body, kb = build_list(rec.get("q", "songs"), rec["songs"], int(pg), key)
    except (ValueError, KeyError):
        await cb.answer("Expired. Search again.", show_alert=True)
        return
    try:
        await cb.message.edit_text(body, reply_markup=kb, parse_mode=None)
    except Exception:                        # "message is not modified" (same page tapped) etc.
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("js|"))
async def on_button(cb: CallbackQuery):
    if not cb.message:
        await cb.answer()
        return
    try:
        _, key, idx = cb.data.split("|")
        sg = registry[key]["songs"][int(idx)]
    except (ValueError, KeyError, IndexError):
        await cb.answer("Expired. Search again.", show_alert=True)
        return
    why = allow("tap", cb.from_user.id)
    if why:
        await cb.answer(why[:200], show_alert=True)
        return
    await cb.answer("⏬")
    try:
        await send_song(cb.message.chat.id, sg, cb.from_user)
    except Exception as e:  # noqa: BLE001
        log.exception("getsong send failed")
        await cb.message.answer(f"❌ Could not send it: {type(e).__name__}", parse_mode=None)
    finally:
        _busy.discard(cb.from_user.id)


async def setup(the_bot) -> None:
    global bot
    bot = the_bot
