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


def sessions() -> list[str]:
    """Every user session that may ask the bots: RELAY_SESSION, VK_SESSION and VK_EXTRA_SESSIONS (comma / space / newline separated), no duplicates."""
    raw = [_env("RELAY_SESSION"), _env("VK_SESSION")] + re.split(r"[,\s;]+", _env("VK_EXTRA_SESSIONS"))
    out: list[str] = []
    for x in raw:
        x = x.strip().strip("\"'")
        if x and x not in out:
            out.append(x)
    return out


def configured() -> bool:
    return bool(sessions() and _env("TELEGRAM_API_ID").isdigit() and _env("TELEGRAM_API_HASH")) and _env("RELAY_OFF") not in ("1", "true", "yes")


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


_clients: dict[int, object] = {}
_conn_lock = asyncio.Lock()
_bot_locks: dict[tuple[int, str], asyncio.Lock] = {}
_sent: dict[int, list[float]] = {}      # account -> times of its last sends (rate limit per account)
_bad_acc: dict[int, float] = {}         # account -> skip until (logged out / limited)
_rr = 0
_fails = 0
_pause_until = 0.0


async def client(i: int = 0):
    async with _conn_lock:
        c = _clients.get(i)
        if c is not None and c.is_connected():
            return c
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        c = TelegramClient(StringSession(sessions()[i]), int(_env("TELEGRAM_API_ID")), _env("TELEGRAM_API_HASH"))
        await c.connect()
        if not await c.is_user_authorized():
            await c.disconnect()
            raise RelayError("session is not logged in (make a new one)")
        _clients[i] = c
        return c


async def whoami_all() -> list[str]:
    """One line per account for /livetest (name or the problem). Never prints a session."""
    out = []
    for i in range(len(sessions())):
        try:
            me = await (await client(i)).get_me()
            out.append(f"#{i + 1} ✅ {(me.first_name or me.username or str(me.id))[:24]}")
        except Exception as e:  # noqa: BLE001
            out.append(f"#{i + 1} ❌ {type(e).__name__}: {str(e)[:40]}")
    return out


def _rate_ok(i: int) -> bool:
    now = time.time()
    lst = _sent.setdefault(i, [])
    while lst and now - lst[0] > 60:
        lst.pop(0)
    return len(lst) < _int("RELAY_PER_MIN", 8)


_last_note: dict[str, str] = {}      # bot -> what it answered when it sent no media (owner diagnostics, logs only)


def _pick_button(msg):
    """The button to press when a bot asks for a quality / format: best video quality first, else a 'download' button."""
    want = ("1080", "720", "hd", "best", "video", "mp4", "download", "скач", "480", "360")
    try:
        flat = [b for row in (msg.buttons or []) for b in row]
    except Exception:  # noqa: BLE001
        return None
    for w in want:
        for b in flat:
            if w in (getattr(b, "text", "") or "").lower() and getattr(b, "data", None) is not None:
                return b
    return None


async def _ask(c, i: int, bot: str, url: str, folder: str, max_seconds: int) -> list[tuple[str, str]]:
    from telethon import events
    q: asyncio.Queue = asyncio.Queue()

    async def on_msg(ev):
        q.put_nowait(ev.message)
    c.add_event_handler(on_msg, events.NewMessage(chats=bot, incoming=True))
    c.add_event_handler(on_msg, events.MessageEdited(chats=bot, incoming=True))      # some bots first send "wait..." and then EDIT that message into the video
    out: list[tuple[str, str]] = []
    seen: set[int] = set()
    clicked = False
    notes: list[str] = []
    try:
        sent = await c.send_message(bot, url)
        _sent.setdefault(i, []).append(time.time())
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
                txt = (getattr(msg, "message", "") or "").strip().replace("\n", " ")[:100]
                if txt and txt not in notes:
                    notes.append(txt)
                    log.info("relay %s said: %s", bot, txt)
                if not clicked and getattr(msg, "buttons", None):
                    pick = _pick_button(msg)                    # a "choose quality / download" keyboard instead of the file
                    if pick is not None:
                        clicked = True
                        try:
                            await pick.click()
                            deadline = max(deadline, time.monotonic() + 25)
                        except Exception as e:  # noqa: BLE001
                            log.info("relay button click failed: %s", e)
                continue
            if msg.id in seen:
                continue
            seen.add(msg.id)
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
        if not out and notes:
            _last_note[bot] = notes[0][:80]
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
        for ev_ in (events.NewMessage, events.MessageEdited):
            try:
                c.remove_event_handler(on_msg, ev_)
            except Exception:  # noqa: BLE001
                pass


async def fetch(url: str, site: str, folder: str, max_seconds: int = 1200) -> list[tuple[str, str]]:
    """[(path, 'video'|'photo')] from the first bot that answers. The accounts take turns (round robin); one that is logged out, limited or over its
    per-minute cap is skipped. Raises RelayError when nobody answers (the caller then uses its other engines)."""
    global _fails, _pause_until, _rr
    bots = bots_for(site)
    n = len(sessions())
    if not bots or not configured():
        raise RelayError("relay not configured")
    if time.time() < _pause_until:
        raise RelayError("relay paused after repeated silence")
    errs = []
    start = _rr % n
    _rr += 1
    for k in range(n):
        i = (start + k) % n
        if _bad_acc.get(i, 0) > time.time() or not _rate_ok(i):
            continue
        try:
            c = await client(i)
        except Exception as e:  # noqa: BLE001
            _bad_acc[i] = time.time() + 900
            errs.append(f"account {i + 1}: {type(e).__name__}")
            continue
        for bot in bots:
            lock = _bot_locks.setdefault((i, bot), asyncio.Lock())
            async with lock:                                 # one link at a time per account and bot, so answers cannot be mixed up
                try:
                    got = await _ask(c, i, bot, url, folder, max_seconds)
                except RelayError as e:
                    if str(e) == "too long":
                        raise
                    errs.append(f"{bot}: {e}")
                    continue
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{bot}: {type(e).__name__}")
                    log.warning("relay account %d, %s failed: %s", i + 1, bot, e)
                    if "flood" in type(e).__name__.lower() or "peer" in type(e).__name__.lower():
                        _bad_acc[i] = time.time() + 600
                        break
                    continue
            if got:
                _fails = 0
                return got
            errs.append(f"{bot}: no media" + (f" ({_last_note[bot]})" if _last_note.get(bot) else ""))
        break                                                # this account asked every bot and got nothing: the bots are silent, another account will not help
    _fails += 1
    if _fails >= 3:
        _pause_until = time.time() + 600
        _fails = 0
        log.warning("relay: 3 silent rounds in a row, paused for 10 minutes")
    raise RelayError("; ".join(errs)[:200] or "no answer")
