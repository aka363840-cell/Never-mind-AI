"""Bedroom: live listening rooms for friends (Listen tab).

One server state per room (queue, current song, playing/paused, position) pushed to everybody over a WebSocket
(/ws/bedroom/{code}?t=<session token>). Anybody in the room can add songs and play / pause / seek / skip.
Only the host can close the room; a closed room disappears from the live list for everybody.

Rooms are in memory (like the premium tables): a restart ends them. Codes:
    6 letters/digits  a room made in the Mini App
    G<digits>         the room of a Telegram group (the bot's /bedroom button opens it; created on first open)
Position is stored as (pos, ref): the position at server time `ref`; while playing it is pos + (now - ref)."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import html
import json
import logging
import os
import random
import re
import secrets
import time
from collections import deque

from starlette.responses import JSONResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from . import auth

log = logging.getLogger("ella.bedroom")
ALPHA = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_RX = re.compile(r"^(?:[A-Z2-9]{6}|G\d{5,16})$")
MAX_QUEUE, MAX_MEMBERS, MAX_OWN_ROOMS, EMPTY_TTL, MAX_MSG = 100, 30, 2, 1800, 20_000
REACTIONS = ("❤️", "🔥", "😂", "😮", "👏", "🎶", "😍", "🥹")
ROOMS: dict[str, "Room"] = {}


class Conn:
    """One browser tab with its own outgoing queue, so a slow phone never blocks the others."""

    def __init__(self, ws, uid: int):
        self.ws, self.uid, self.q = ws, uid, asyncio.Queue(maxsize=60)
        self.dead = False

    def push(self, msg) -> None:
        if self.dead and msg is not None:
            return
        try:
            self.q.put_nowait(msg)
        except asyncio.QueueFull:
            self.dead = True                      # hopelessly behind: dropped, the client reconnects and gets a fresh state

    async def pump(self) -> None:
        try:
            while True:
                msg = await self.q.get()
                if msg is None:
                    return
                await self.ws.send_text(json.dumps(msg, separators=(",", ":")))
        except Exception:
            self.dead = True


# ---- the live card /musicroom posts in a group: a photo whose caption shows who is listening (edited by this server)
CARDS: dict[str, dict] = {}        # room code ("G<digits>") -> {chat, msg, link, text, task}


def card_text(r: "Room | None") -> str:
    on = r.online() if r else []
    head = "💎 <b>Music room</b>\n<i>Same song. Same second.</i>\n\n"
    if not on:
        return head + "👑 Quiet right now\n<i>Be the first one in and press play.</i>"
    cur = r.current()
    lines = []
    if cur:
        lines.append(("▶️ " if r.playing else "⏸ ") + f"<b>{html.escape(cur['title'])[:60]}</b>\n<i>{html.escape(cur['artist'])[:60]}</i>")
    else:
        lines.append("✨ Queue is empty, add the first song")
    names = ", ".join(html.escape(m["name"]) for m in on[:5]) + (f" +{len(on) - 5}" if len(on) > 5 else "")
    lines.append(f"🎧 <b>{len(on)}</b> listening\n{names}")
    return head + "\n\n".join(lines)


def card_touch(code: str) -> None:
    c = CARDS.get(code)
    if not c or c.get("task"):
        return
    try:
        c["task"] = asyncio.get_running_loop().create_task(_card_push(code))
    except RuntimeError:
        pass


async def _card_push(code: str) -> None:
    await asyncio.sleep(3)                                     # one edit for a burst of changes (Telegram rate limits)
    c = CARDS.get(code)
    if not c:
        return
    c["task"] = None
    token = os.getenv("ELLA_BOT_TOKEN", "").strip()
    text = card_text(ROOMS.get(code))
    if not token or text == c.get("text"):
        return
    from . import premium
    try:
        await premium.tg(token, "editMessageCaption", chat_id=c["chat"], message_id=c["msg"], caption=text, parse_mode="HTML",
                         reply_markup={"inline_keyboard": [[{"text": "🎧 Join the room", "url": c["link"], "style": "primary"}]]} if c.get("link") else {"inline_keyboard": []})
        c["text"] = text
    except Exception as ex:  # noqa: BLE001
        if "not modified" in str(ex).lower():
            c["text"] = text
        else:
            log.warning("music room card edit failed: %s", ex)


class Room:
    def __init__(self, code: str, host: dict, group: bool):
        self.code, self.group = code, group
        self.host = host["id"]
        self.title = (f"{host['name']}'s music room" if not group else "Group music room")[:40]
        self.members: dict[int, dict] = {}        # uid -> {id, name, photo, conns, joined}
        self.queue: list[dict] = []
        self.idx, self.playing, self.pos, self.ref = -1, False, 0.0, time.time()
        self.touched = time.time()
        self.v = 0
        self.closed = False
        self.control, self.adds = "all", "all"    # who may control playback / add songs: all | host
        self.repeat = "off"                       # off | all | one
        self.auto = True                          # autoplay: similar songs are added when the queue runs low
        self.filling, self.fill_seed = False, ""
        self.chat: deque = deque(maxlen=50)
        self.chat_id = 0
        self.last_say: dict[int, float] = {}      # uid -> time of the last chat message / reaction (rate limit)

    def current(self):
        return self.queue[self.idx] if 0 <= self.idx < len(self.queue) else None

    def duration(self) -> float:
        c = self.current()
        return float(c.get("duration") or 0) if c else 0.0

    def position(self, now: float | None = None) -> float:
        now = time.time() if now is None else now
        p = self.pos + (now - self.ref) if self.playing else self.pos
        d = self.duration()
        return max(0.0, min(p, d) if d else p)

    def _at(self, playing: bool | None = None, pos: float | None = None) -> None:
        now = time.time()
        self.pos = self.position(now) if pos is None else pos
        self.ref = now
        if playing is not None:
            self.playing = playing

    def online(self) -> list[dict]:
        return [m for m in self.members.values() if any(not c.dead for c in m["conns"])]

    def conns(self) -> list[Conn]:
        return [c for m in self.members.values() for c in m["conns"] if not c.dead]

    def view(self) -> dict:
        now = time.time()
        return {"code": self.code, "title": self.title, "group": self.group, "host": self.host, "v": self.v,
                "members": [{"id": m["id"], "name": m["name"], "photo": m["photo"], "host": m["id"] == self.host} for m in self.online()],
                "queue": self.queue, "idx": self.idx, "playing": bool(self.playing and self.current()), "repeat": self.repeat, "auto": self.auto, "control": self.control, "adds": self.adds,
                "pos": round(self.position(now), 2), "at": int(now * 1000)}

    def summary(self) -> dict:
        on, cur, host = self.online(), self.current(), self.members.get(self.host)
        return {"code": self.code, "title": self.title, "group": self.group, "host": self.host,
                "host_name": host["name"] if host else "", "online": len(on),
                "members": [{"id": m["id"], "name": m["name"], "photo": m["photo"]} for m in on[:8]],
                "song": ({"title": cur["title"], "artist": cur["artist"], "image": cur.get("image", "")} if cur else None),
                "playing": bool(self.playing and cur)}

    def broadcast(self) -> None:
        self.v += 1
        self.touched = time.time()
        out = {"t": "state", "room": self.view()}
        for c in self.conns():
            c.push(out)
        card_touch(self.code)

    def go(self, i: int) -> None:
        if 0 <= i < len(self.queue):
            self.idx = i
            self._at(True, 0.0)

    def advance(self, ended: bool = False) -> None:
        if self.repeat == "one" and ended:
            self._at(True, 0.0)
        elif self.idx + 1 < len(self.queue):
            self.go(self.idx + 1)
        elif self.repeat == "all" and self.queue:
            self.go(0)
        else:
            self._at(False, 0.0)                  # last song finished: stop on it

    def event(self, msg: dict) -> None:
        """Something that is not part of the room state (a chat line, a reaction): sent to everybody once, nothing is kept in the state."""
        for c in self.conns():
            c.push(msg)

    def finished(self) -> bool:
        return self.idx >= 0 and not self.playing and self.idx == len(self.queue) - 1 and self.pos == 0

    def add(self, song: dict, now: bool) -> None:
        finished = self.idx >= 0 and not self.playing and self.idx == len(self.queue) - 1 and self.pos == 0
        if now and self.idx >= 0:
            self.queue.insert(self.idx + 1, song)
            self.go(self.idx + 1)
            return
        self.queue.append(song)
        if self.idx < 0 or finished:              # empty room, or the queue had run out: the new song starts by itself
            self.go(len(self.queue) - 1)

    def remove(self, i: int) -> None:
        if not 0 <= i < len(self.queue):
            return
        del self.queue[i]
        if not self.queue:
            self.idx, self.playing, self.pos, self.ref = -1, False, 0.0, time.time()
        elif i < self.idx:
            self.idx -= 1
        elif i == self.idx:
            self.idx = min(self.idx, len(self.queue) - 1)
            self._at(self.playing, 0.0)


def clean_song(s, by: str, auto: bool = False) -> dict | None:
    if not isinstance(s, dict):
        return None
    u = str(s.get("u") or "")
    if u:                                           # unified-API song: same rule, audio only through our server
        from . import unified
        if not unified.valid(u):
            return None
        s = {**s, "url": "u:" + u, "hq": "u:" + u, "id": "u:" + u}
    y = str(s.get("y") or "")
    if y and not u:                                 # YouTube Music song: audio only through our server
        from . import ytmusic
        if not ytmusic.valid(y):
            return None
        s = {**s, "url": "y:" + y, "hq": "y:" + y, "id": "y:" + y}
    p = str(s.get("p") or "")
    if p and not u and not y:                                 # Pandujaat song: resolve its 320 link on our server
        from . import pandujaat
        if not pandujaat.valid_slug(p):
            return None
        s = {**s, "url": "p:" + p, "hq": "p:" + p, "id": "p:" + p}
    url = str(s.get("url") or "")
    if not (url.startswith("https://") or u or p or y) or len(url) > 600:
        return None
    img, hq = str(s.get("image") or ""), str(s.get("hq") or url)
    try:
        dur = max(0, min(36000, int(float(s.get("duration") or 0))))
    except (TypeError, ValueError):
        dur = 0
    return {"id": str(s.get("id") or url)[:60], "title": str(s.get("title") or "Unknown")[:100], "artist": str(s.get("artist") or "")[:100],
            "album": str(s.get("album") or "")[:80], "duration": dur,
            "image": img if img.startswith("https://") and len(img) <= 400 else "",
            "imageFallback": str(s.get("imageFallback") or "") if str(s.get("imageFallback") or "").startswith("https://") else "",
            "url": url, "hq": hq if (hq.startswith("https://") or u or p or y) and len(hq) <= 600 else url, "by": by[:24],
            **({"u": u} if u else {}), **({"y": y} if y and not u else {}), **({"p": p} if p and not u and not y else {}),
            "via": str(s.get("via") or "")[:20], "src": str(s.get("src") or "")[:20], **({"auto": True} if auto else {})}


def purge() -> None:
    now = time.time()
    for code in [c for c, r in ROOMS.items() if not r.online() and now - r.touched > EMPTY_TTL]:
        ROOMS.pop(code, None)


def close_room(r: Room) -> None:
    if r.closed:
        return
    r.closed = True
    card_touch(r.code)
    ROOMS.pop(r.code, None)
    for c in r.conns():
        c.push({"t": "closed"})
        c.push(None)


def leave(r: Room, uid: int, conn: Conn) -> None:
    m = r.members.get(uid)
    if not m:
        return
    conn.dead = True
    m["conns"] = [c for c in m["conns"] if c is not conn]
    if m["conns"]:
        return
    r.members.pop(uid, None)
    if r.closed:
        return
    if not r.online():
        r._at(False)                              # nobody is listening: pause where it was
        r.touched = time.time()
        card_touch(r.code)                        # the group card must say "quiet" again
        return
    if r.host == uid:
        r.host = min(r.online(), key=lambda x: x["joined"])["id"]     # host left: longest-staying member takes over
    r.broadcast()


def _apply(r: Room, me: dict, msg: dict, conn: Conn) -> bool:
    """Run one client message; True = the room state changed (everybody gets the new state)."""
    t = msg.get("t")
    if t == "ping":
        conn.push({"t": "pong", "c": msg.get("c"), "s": int(time.time() * 1000)})
    elif t == "sync":
        conn.push({"t": "state", "room": r.view()})
    elif t == "play":
        if r.idx >= 0 and not r.playing:
            r._at(True)
            return True
    elif t == "pause":
        if r.playing:
            r._at(False)
            return True
    elif t == "seek":
        try:
            pos = float(msg.get("pos"))
        except (TypeError, ValueError):
            return False
        if r.idx >= 0 and pos == pos:
            d = r.duration()
            r._at(None, max(0.0, min(pos, d - 0.5 if d > 1 else pos)))
            return True
    elif t == "next":
        if r.idx >= 0:
            r.advance()
            return True
    elif t == "prev":
        if r.idx >= 0:
            if r.position() > 4 or r.idx == 0:
                r._at(None, 0.0)
            else:
                r.go(r.idx - 1)
            return True
    elif t == "jump":
        i = msg.get("i")
        if isinstance(i, int) and 0 <= i < len(r.queue):
            r.go(i)
            return True
    elif t == "ended":                            # every phone reports it; only a report for the CURRENT song counts
        if msg.get("i") == r.idx and r.playing and r.idx >= 0:
            r.advance(True)
            return True
    elif t == "add":
        if len(r.queue) >= MAX_QUEUE:
            conn.push({"t": "error", "code": "queue_full"})
            return False
        s = clean_song(msg.get("song"), me["name"])
        if s:
            r.add(s, bool(msg.get("now")))
            return True
    elif t == "remove":
        i = msg.get("i")
        if isinstance(i, int) and 0 <= i < len(r.queue):
            r.remove(i)
            return True
    elif t == "repeat":
        v = str(msg.get("v") or "")
        if v in ("off", "all", "one") and v != r.repeat:
            r.repeat = v
            return True
    elif t == "auto":
        on = bool(msg.get("on"))
        if on != r.auto:
            r.auto, r.fill_seed = on, ""
            return True
    elif t == "shuffle":                          # mixes the songs that are still to come, the playing one stays
        tail = r.queue[r.idx + 1:]
        if len(tail) > 1:
            random.shuffle(tail)
            r.queue[r.idx + 1:] = tail
            return True
    elif t == "chat":
        text = re.sub(r"\s+", " ", str(msg.get("text") or "")).strip()[:200]
        now = time.time()
        if text and now - r.last_say.get(me["id"], 0) >= 0.7:
            r.last_say[me["id"]] = now
            r.chat_id += 1
            line = {"id": r.chat_id, "u": me["id"], "n": me["name"], "x": text, "ts": int(now * 1000)}
            r.chat.append(line)
            r.event({"t": "chat", "m": line})
    elif t == "react":
        e = str(msg.get("e") or "")
        now = time.time()
        if e in REACTIONS and now - r.last_say.get(("r", me["id"]), 0) >= 0.2:
            r.last_say[("r", me["id"])] = now
            r.event({"t": "react", "e": e, "n": me["name"], "u": me["id"]})
    elif t == "perm":                             # host decides who may control playback / add songs
        if r.host != me["id"]:
            conn.push({"t": "error", "code": "not_host"})
            return False
        ch = False
        for k in ("control", "adds"):
            v = msg.get(k)
            if v in ("all", "host") and getattr(r, k) != v:
                setattr(r, k, v)
                ch = True
        if ch:
            r.event({"t": "act", "n": me["name"], "x": "changed the room rules: " + ("only the host controls playback" if r.control == "host" else "everybody controls playback") + (", only the host adds songs" if r.adds == "host" else "")})
        return ch
    elif t == "rename":
        title = str(msg.get("title") or "").strip()[:40]
        if r.host == me["id"] and title:
            r.title = title
            return True
    elif t == "close":
        if r.host != me["id"]:
            conn.push({"t": "error", "code": "not_host"})
        else:
            close_room(r)
    return False


PLAYBACK = {"play", "pause", "seek", "next", "prev", "jump", "shuffle", "repeat", "auto"}


def _clock(x: float) -> str:
    x = int(max(0, x))
    return f"{x // 60}:{x % 60:02d}"


def apply(r: Room, me: dict, msg: dict, conn: Conn) -> bool:
    """Permission check + activity feed around _apply (who paused, skipped, sought, added...)."""
    t = msg.get("t")
    host = r.host == me["id"]
    if (t in PLAYBACK and r.control == "host" and not host) or (t in ("add", "remove") and r.adds == "host" and not host):
        conn.push({"t": "error", "code": "locked"})
        return False
    before = r.current()
    n_before = len(r.queue)
    ok = _apply(r, me, msg, conn)
    if ok:
        now = r.current()
        say = None
        if t == "play":
            say = "resumed the music"
        elif t == "pause":
            say = "paused the music"
        elif t == "seek":
            say = f"skipped to {_clock(r.pos)}"
        elif t == "next":
            say = "skipped to the next song"
        elif t == "prev":
            say = "went back"
        elif t == "jump" and now:
            say = f"played “{now['title']}”"
        elif t == "add" and len(r.queue) > n_before:
            say = f"added “{r.queue[-1]['title'] if not msg.get('now') and r.current() is not r.queue[-1] else (now or r.queue[-1])['title']}”" + (" and played it" if msg.get("now") else "")
        elif t == "remove":
            say = "removed a song"
        elif t == "shuffle":
            say = "shuffled the queue"
        elif t == "repeat":
            say = {"off": "turned repeat off", "all": "repeats the whole queue", "one": "repeats this song"}[r.repeat]
        elif t == "auto":
            say = "turned autoplay " + ("on" if r.auto else "off")
        if say:
            r.event({"t": "act", "n": me["name"], "x": say})
    return ok


def build_routes(m):
    ApiError = m.ApiError

    async def who(request, write=False):
        uid = await m.authed(request)
        if write and request.app.state.rl.hit(f"br:{uid}", 60):
            raise ApiError(429, "rate_limited", "Slow down a little.")
        p = await request.app.state.db.get_player(uid)
        if not p:
            raise ApiError(401, "unauthorized", "Unknown player")
        pp = m.public_player(p)
        return {"id": uid, "name": pp["display_name"][:24], "photo": pp["photo_url"] or ""}

    def invite(code: str) -> str:
        from . import premium
        base = os.getenv("ELLA_GAMING_LINK", "").strip() or (f"https://t.me/{premium.BOT_NAME[0]}" if premium.BOT_NAME else "")
        return f"{base}?startapp=br_{code}" if base else ""

    async def rooms(request):
        await who(request)
        purge()
        live = sorted((r.summary() for r in ROOMS.values() if r.online()), key=lambda s: -s["online"])
        return JSONResponse({"rooms": live[:30]}, headers={"Cache-Control": "private, no-store"})

    async def create(request):
        me, data = await who(request, True), await m.body(request)
        from . import premium
        await premium.ensure_bot_name(m.S(request).bot_token)
        purge()
        g = str(data.get("group") or "").strip().lstrip("-")
        if g:
            if not g.isdigit() or not 5 <= len(g) <= 16:
                raise ApiError(400, "bad_group", "Bad group id")
            r = ROOMS.get("G" + g) or ROOMS.setdefault("G" + g, Room("G" + g, me, True))
        else:
            if sum(1 for x in ROOMS.values() if x.host == me["id"] and not x.group) >= MAX_OWN_ROOMS:
                raise ApiError(409, "too_many", "You already host 2 music rooms. Close one first.")
            code = "".join(secrets.choice(ALPHA) for _ in range(6))
            while code in ROOMS:
                code = "".join(secrets.choice(ALPHA) for _ in range(6))
            r = ROOMS[code] = Room(code, me, False)
            t = str(data.get("title") or "").strip()[:40]
            if t:
                r.title = t
        r.touched = time.time()
        return JSONResponse({"code": r.code, "link": invite(r.code), "title": r.title})

    async def get(request):
        await who(request)
        code = str(request.path_params["code"]).upper()
        r = ROOMS.get(code)
        if not r:
            raise ApiError(404, "no_room", "This music room is closed.")
        return JSONResponse({"link": invite(r.code), **r.summary()})

    async def close(request):
        me = await who(request, True)
        r = ROOMS.get(str(request.path_params["code"]).upper())
        if not r:
            raise ApiError(404, "no_room", "This music room is already closed.")
        if r.host != me["id"]:
            raise ApiError(403, "not_host", "Only the host can close the music room.")
        close_room(r)
        return JSONResponse({"ok": True})

    async def bot_card(request):
        """The bot posted a photo card in a group (/musicroom) and tells us which message to keep updated."""
        st = m.S(request)
        key = hmac.new(st.bot_token.encode(), b"bedroom-bot", hashlib.sha256).hexdigest() if st.bot_token else ""
        if not key or not hmac.compare_digest(key, request.headers.get("x-ella-key", "")):
            raise ApiError(403, "forbidden")
        d = await m.body(request)
        chat, msg = d.get("chat_id"), d.get("message_id")
        if not isinstance(chat, int) or not isinstance(msg, int):
            raise ApiError(400, "bad_param")
        code = "G" + str(abs(chat))
        link = str(d.get("link") or "")
        old = CARDS.get(code)
        if old and old.get("task"):
            old["task"].cancel()
        CARDS[code] = {"chat": chat, "msg": msg, "link": link if link.startswith("https://t.me/") else "", "text": "", "task": None}
        if len(CARDS) > 500:
            CARDS.pop(next(iter(CARDS)))
        card_touch(code)
        return JSONResponse({"code": code, "text": CARDS[code]["text"]})

    async def fill(r: Room):
        """Autoplay for a room: songs like the current one are added (same rule as the solo player); never more than ~12 at a time."""
        cur = r.current()
        if not cur or r.filling or not r.auto or r.fill_seed == cur["id"]:
            return
        r.filling, r.fill_seed = True, cur["id"]
        try:
            q = (cur.get("artist") or "").split(",")[0].strip() or cur.get("title") or ""
            if len(q) < 2:
                return
            from . import unified
            songs = await asyncio.wait_for(m._mixed(q, 1, 25), 40)
            have = {unified.dkey(x["title"], x["artist"]) for x in r.queue}
            add = []
            for sg in songs:
                k = unified.dkey(sg.get("title"), sg.get("artist"))
                cs = clean_song(sg, "Autoplay", True) if k not in have else None
                if cs:
                    have.add(k)
                    add.append(cs)
                if len(add) >= 12 or len(r.queue) + len(add) >= MAX_QUEUE:
                    break
            if add and not r.closed and r.auto:
                done = r.finished()
                old = len(r.queue)
                r.queue.extend(add)
                if done:
                    r.go(old)                         # the room had just run out of songs: the first similar one starts by itself
                r.broadcast()
        except Exception:  # noqa: BLE001
            log.debug("bedroom autoplay failed", exc_info=True)
        finally:
            r.filling = False

    def want_fill(r: Room) -> bool:
        return r.auto and not r.closed and r.idx >= 0 and r.idx >= len(r.queue) - 2 and not r.filling and r.repeat != "all"

    async def ws_room(ws: WebSocket):
        app = ws.app
        await ws.accept()
        code = str(ws.path_params["code"]).upper()

        async def bye(reason: str, status: int):
            with contextlib.suppress(Exception):
                await ws.send_text(json.dumps({"t": "error", "code": reason}))
                await ws.close(status)
        try:
            uid = auth.read_token(ws.query_params.get("t", ""), app.state.st.session_secret)
        except auth.AuthError:
            return await bye("unauthorized", 4401)
        p = await app.state.db.get_player(uid)
        if not p:
            return await bye("unauthorized", 4401)
        pp = m.public_player(p)
        me = {"id": uid, "name": pp["display_name"][:24], "photo": pp["photo_url"] or ""}
        r = ROOMS.get(code)
        if not r or r.closed:
            return await bye("no_room", 4404)
        if uid not in r.members and len(r.online()) >= MAX_MEMBERS:
            return await bye("full", 4403)
        conn = Conn(ws, uid)
        mem = r.members.setdefault(uid, {**me, "conns": [], "joined": time.time()})
        mem["name"], mem["photo"] = me["name"], me["photo"]
        mem["conns"] = [c for c in mem["conns"] if not c.dead][-3:] + [conn]
        pump = asyncio.create_task(conn.pump())
        conn.push({"t": "chat_init", "m": list(r.chat)[-30:]})
        r.broadcast()
        try:
            while not conn.dead and not r.closed:
                raw = await ws.receive_text()
                if len(raw) > MAX_MSG or app.state.rl.hit(f"brws:{uid}", 600):
                    continue
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(msg, dict) and apply(r, me, msg, conn):
                    r.broadcast()
                if want_fill(r):
                    asyncio.create_task(fill(r))
        except WebSocketDisconnect:
            pass
        except Exception:
            log.debug("bedroom socket ended", exc_info=True)
        finally:
            leave(r, uid, conn)
            conn.push(None)
            if not r.closed:
                pump.cancel()
            else:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(pump, 2)
            with contextlib.suppress(BaseException):
                await ws.close()

    return [Route("/api/bedroom/rooms", rooms, methods=["GET"]), Route("/api/bedroom/rooms", create, methods=["POST"]),
            Route("/api/bedroom/bot/card", bot_card, methods=["POST"]), Route("/api/bedroom/rooms/{code}", get, methods=["GET"]), Route("/api/bedroom/rooms/{code}/close", close, methods=["POST"]),
            WebSocketRoute("/ws/bedroom/{code}", ws_room)]
