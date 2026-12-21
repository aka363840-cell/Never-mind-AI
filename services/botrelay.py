"""/dl primary source: let two public downloader bots do the work through a logged-in Telegram USER account (a Telethon session).

  Instagram  -> RELAY_IG_BOT  (default IGdownlaoderinstabot), then RELAY_ALL_BOT
  YouTube    -> RELAY_ALL_BOT (default allsaverbot)

The link is sent to the bot from the account, the media the bot answers with is DOWNLOADED (not forwarded) into the folder, so our own bot sends
the bare video: no caption, no username, no buttons of the other bot. If anything fails (no session, bot silent, file over 50 MB) the caller just
tries its next engine (yt-dlp, Apify ...).

Env (Railway Variables ONLY, never in git): RELAY_SESSION (Telethon StringSession of the account; VK_SESSION is used when it is not set), TELEGRAM_API_ID, TELEGRAM_API_HASH.
Optional: RELAY_IG_BOT, RELAY_ALL_BOT, RELAY_WAIT (seconds to wait for a bot, default 35), RELAY_PER_MIN (default 8). RELAY_OFF=1 switches it off.
Use a spare account, not your main one: a user account that talks to bots automatically can get limited by Telegram."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time

log = logging.getLogger("ella.relay")
MAX_BYTES = 49 * 1024 * 1024


class RelayError(Exception):
    pass


def _env(name: str, default: str = "") -> str:
    v = (os.environ.get(name) or default).strip().strip("\"'")
    return v.lstrip("=").strip()


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _session() -> str:
    return _env("RELAY_SESSION") or _env("VK_SESSION")          # the account already used for the old VK music part works too


def configured() -> bool:
    return bool(_session() and _env("TELEGRAM_API_ID").isdigit() and _env("TELEGRAM_API_HASH")) and _env("RELAY_OFF") not in ("1", "true", "yes")


def bots_for(site: str) -> list[str]:
    ig = _env("RELAY_IG_BOT", "IGdownlaoderinstabot").lstrip("@")
    al = _env("RELAY_ALL_BOT", "allsaverbot").lstrip("@")
    if site == "instagram":
        return [b for b in (ig, al) if b]
    if site == "youtube":
        return [al] if al else []
    return []


def classify(msg) -> str:
    """'video' | 'photo' | '' for a message the bot sent (text-only status messages give '')."""
    try:
        if getattr(msg, "video", None) or getattr(msg, "gif", None):
            return "video"
        doc = getattr(msg, "document", None)
        if doc is not None and str(getattr(doc, "mime_type", "") or "").startswith("video/"):
            return "video"
        if getattr(msg, "photo", None):
            return "photo"
    except Exception:  # noqa: BLE001
        pass
    return ""


_client = None
_conn_lock = asyncio.Lock()
_bot_locks: dict[str, asyncio.Lock] = {}
_sent: list[float] = []                 # times of the last sends (rate limit)
_fails = 0
_pause_until = 0.0


async def client():
    global _client
    async with _conn_lock:
        if _client is not None and _client.is_connected():
            return _client
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        c = TelegramClient(StringSession(_session()), int(_env("TELEGRAM_API_ID")), _env("TELEGRAM_API_HASH"))
        await c.connect()
        if not await c.is_user_authorized():
            await c.disconnect()
            raise RelayError("the relay session is not logged in (make a new RELAY_SESSION)")
        _client = c
        return c


async def whoami() -> str:
    c = await client()
    me = await c.get_me()
    return (me.first_name or me.username or str(me.id))[:30]


def _rate_ok() -> bool:
    now = time.time()
    while _sent and now - _sent[0] > 60:
        _sent.pop(0)
    return len(_sent) < _int("RELAY_PER_MIN", 8)


async def _ask(c, bot: str, url: str, folder: str, max_seconds: int) -> list[tuple[str, str]]:
    from telethon import events
    q: asyncio.Queue = asyncio.Queue()

    async def on_msg(ev):
        q.put_nowait(ev.message)
    c.add_event_handler(on_msg, events.NewMessage(chats=bot, incoming=True))
    out: list[tuple[str, str]] = []
    try:
        sent = await c.send_message(bot, url)
        _sent.append(time.time())
        deadline = time.monotonic() + _int("RELAY_WAIT", 35)
        while True:
            left = deadline - time.monotonic()
            if out:
                left = min(left, 4.0 if any(k == 'video' for _p, k in out) else 12.0)   # album items follow within seconds; a photo may be a preview before the video
            if left <= 0:
                break
            try:
                msg = await asyncio.wait_for(q.get(), left)
            except asyncio.TimeoutError:
                break
            if msg.id <= sent.id:
                continue
            kind = classify(msg)
            if not kind:
                continue
            f = getattr(msg, "file", None)
            if f is not None and getattr(f, "size", 0) and f.size > MAX_BYTES:
                raise RelayError("the bot's file is over Telegram's 50 MB bot limit")
            dur = getattr(f, "duration", 0) or 0
            if dur and dur > max_seconds:
                raise RelayError("too long")
            ext = ".mp4" if kind == "video" else ".jpg"
            path = await c.download_media(msg, file=os.path.join(folder, f"r{len(out) + 1}{ext}"))
            if path:
                out.append((str(path), kind))
            if len(out) >= 5:
                break
        if any(k == 'video' for _p, k in out):
            for p_, k in out:
                if k != 'video':
                    try:
                        os.remove(p_)                              # a preview picture that came before the video
                    except OSError:
                        pass
            out = [x for x in out if x[1] == 'video']
        return out
    finally:
        try:
            c.remove_event_handler(on_msg)
        except Exception:  # noqa: BLE001
            pass


async def fetch(url: str, site: str, folder: str, max_seconds: int = 1200) -> list[tuple[str, str]]:
    """[(path, 'video'|'photo')] from the first bot that answers. Raises RelayError when none does (the caller then uses its other engines)."""
    global _fails, _pause_until
    bots = bots_for(site)
    if not bots or not configured():
        raise RelayError("relay not configured")
    if time.time() < _pause_until:
        raise RelayError("relay paused after repeated silence")
    if not _rate_ok():
        raise RelayError("relay rate limit")
    c = await client()
    errs = []
    for bot in bots:
        lock = _bot_locks.setdefault(bot, asyncio.Lock())
        async with lock:                                     # one link at a time per bot, so answers cannot be mixed up
            try:
                got = await _ask(c, bot, url, folder, max_seconds)
            except RelayError as e:
                if str(e) == "too long":
                    raise
                errs.append(f"{bot}: {e}")
                continue
            except Exception as e:  # noqa: BLE001
                errs.append(f"{bot}: {type(e).__name__}")
                log.warning("relay %s failed: %s", bot, e)
                continue
        if got:
            _fails = 0
            return got
        errs.append(f"{bot}: no media")
    _fails += 1
    if _fails >= 3:
        _pause_until = time.time() + 600
        _fails = 0
        log.warning("relay: 3 silent rounds in a row, paused for 10 minutes")
    raise RelayError("; ".join(errs)[:200] or "no answer")
