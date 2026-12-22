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
import json
import logging
import os
import re
import secrets
import time

from starlette.responses import JSONResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from . import auth

log = logging.getLogger("ella.bedroom")
ALPHA = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_RX = re.compile(r"^(?:[A-Z2-9]{6}|G\d{5,16})$")
MAX_QUEUE, MAX_MEMBERS, MAX_OWN_ROOMS, EMPTY_TTL, MAX_MSG = 100, 30, 2, 1800, 20_000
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


class Room:
    def __init__(self, code: str, host: dict, group: bool):
        self.code, self.group = code, group
        self.host = host["id"]
        self.title = (f"{host['name']}'s bedroom" if not group else "Group bedroom")[:40]
        self.members: dict[int, dict] = {}        # uid -> {id, name, photo, conns, joined}
        self.queue: list[dict] = []
        self.idx, self.playing, self.pos, self.ref = -1, False, 0.0, time.time()
        self.touched = time.time()
        self.v = 0
        self.closed = False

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
                "queue": self.queue, "idx": self.idx, "playing": bool(self.playing and self.current()),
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

    def go(self, i: int) -> None:
        if 0 <= i < len(self.queue):
            self.idx = i
            self._at(True, 0.0)

    def advance(self) -> None:
        if self.idx + 1 < len(self.queue):
            self.go(self.idx + 1)
        else:
            self._at(False, 0.0)                  # last song finished: stop on it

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


def clean_song(s, by: str) -> dict | None:
    if not isinstance(s, dict):
        return None
    x = str(s.get("x") or "")
    if x:                                                     # extra-catalogue song: the audio always comes from OUR server, never a client-given url
        from . import extra
        if not extra.VID.match(x):
            return None
        s = {**s, "url": "x:" + x, "hq": "x:" + x, "id": "x:" + x}
    u = str(s.get("u") or "")
    if u and not x:                                           # unified-API song: same rule, audio only through our server
        from . import unified
        if not unified.valid(u):
            return None
        s = {**s, "url": "u:" + u, "hq": "u:" + u, "id": "u:" + u}
    url = str(s.get("url") or "")
    if not (url.startswith("https://") or x or u) or len(url) > 600:
        return None
    img, hq = str(s.get("image") or ""), str(s.get("hq") or url)
    try:
        dur = max(0, min(36000, int(float(s.get("duration") or 0))))
    except (TypeError, ValueError):
        dur = 0
    return {"id": str(s.get("id") or url)[:60], "title": str(s.get("title") or "Unknown")[:100], "artist": str(s.get("artist") or "")[:100],
            "album": str(s.get("album") or "")[:80], "duration": dur,
            "image": img if img.startswith("https://") and len(img) <= 400 else "",
            "url": url, "hq": hq if (hq.startswith("https://") or x or u) and len(hq) <= 600 else url, "by": by[:24], **({"x": x} if x else {}),
            **({"u": u, "via": str(s.get("via") or "")[:20]} if u and not x else {})}


def purge() -> None:
    now = time.time()
    for code in [c for c, r in ROOMS.items() if not r.online() and now - r.touched > EMPTY_TTL]:
        ROOMS.pop(code, None)


def close_room(r: Room) -> None:
    if r.closed:
        return
    r.closed = True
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
        return
    if r.host == uid:
        r.host = min(r.online(), key=lambda x: x["joined"])["id"]     # host left: longest-staying member takes over
    r.broadcast()


def apply(r: Room, me: dict, msg: dict, conn: Conn) -> bool:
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
            r.advance()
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
                raise ApiError(409, "too_many", "You already host 2 bedrooms. Close one first.")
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
            raise ApiError(404, "no_room", "This bedroom is closed.")
        return JSONResponse({"link": invite(r.code), **r.summary()})

    async def close(request):
        me = await who(request, True)
        r = ROOMS.get(str(request.path_params["code"]).upper())
        if not r:
            raise ApiError(404, "no_room", "This bedroom is already closed.")
        if r.host != me["id"]:
            raise ApiError(403, "not_host", "Only the host can close the bedroom.")
        close_room(r)
        return JSONResponse({"ok": True})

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
            Route("/api/bedroom/rooms/{code}", get, methods=["GET"]), Route("/api/bedroom/rooms/{code}/close", close, methods=["POST"]),
            WebSocketRoute("/ws/bedroom/{code}", ws_room)]
