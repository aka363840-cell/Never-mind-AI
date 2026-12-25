"""Music library of every player: liked songs, playlists and listening history, stored in our own database.

Songs are stored as the sanitised JSON the player already uses (`bedroom.clean_song`), so a saved song plays exactly like a fresh one.
The whole library can be exported / imported as one JSON document (`/api/music/library/backup`, `/restore`)."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time

from starlette.responses import JSONResponse
from starlette.routing import Route

MAX_LIKES = 2000
MAX_PLAYLISTS = 50
MAX_PLAYLIST_SONGS = 500
MAX_HISTORY = 100
VERSION = 1


def _song(raw):
    from . import bedroom
    s = bedroom.clean_song(raw, "")
    if not s:
        return None
    s.pop("by", None)
    s.pop("auto", None)
    return s


def _sid(s: dict) -> str:
    return str(s.get("id") or "")[:80]


def _load(row) -> dict | None:
    try:
        return json.loads(row["song"])
    except (TypeError, ValueError):
        return None


def _songs(rows) -> list[dict]:
    return [x for x in (_load(r) for r in rows) if x]


def _name(v) -> str:
    return " ".join(str(v or "").split())[:60]


def build_routes(m):
    ApiError = m.ApiError

    async def uid_of(request, write=False):
        return await m.authed(request, write=write)

    def db(request):
        return request.app.state.db

    async def overview(request):
        uid = await uid_of(request)

        def f(c):
            likes = _songs(c.execute("SELECT song FROM music_likes WHERE tg_id=? ORDER BY at DESC LIMIT ?", (uid, MAX_LIKES)))
            hist = _songs(c.execute("SELECT song FROM music_history WHERE tg_id=? ORDER BY at DESC LIMIT ?", (uid, MAX_HISTORY)))
            pls = []
            for r in c.execute("SELECT id, name, updated_at FROM music_playlists WHERE tg_id=? ORDER BY updated_at DESC", (uid,)).fetchall():
                rows = c.execute("SELECT song FROM music_playlist_songs WHERE playlist_id=? ORDER BY pos LIMIT 4", (r["id"],)).fetchall()
                n = c.execute("SELECT COUNT(*) FROM music_playlist_songs WHERE playlist_id=?", (r["id"],)).fetchone()[0]
                covers = [s.get("image") for s in _songs(rows) if s.get("image")]
                pls.append({"id": r["id"], "name": r["name"], "count": n, "covers": covers[:4]})
            return {"likes": likes, "recent": hist, "playlists": pls}

        return JSONResponse(await db(request).run(f), headers={"Cache-Control": "private, no-store"})

    async def like(request):
        uid = await uid_of(request, True)
        data = await m.body(request)
        on = request.method == "PUT"
        if on:
            s = _song(data.get("song"))
            if not s:
                raise ApiError(400, "bad_song", "That song can't be saved.")

            def f(c):
                n = c.execute("SELECT COUNT(*) FROM music_likes WHERE tg_id=?", (uid,)).fetchone()[0]
                have = c.execute("SELECT 1 FROM music_likes WHERE tg_id=? AND sid=?", (uid, _sid(s))).fetchone()
                if n >= MAX_LIKES and not have:
                    return False
                c.execute("INSERT OR REPLACE INTO music_likes(tg_id,sid,song,at) VALUES(?,?,?,?)", (uid, _sid(s), json.dumps(s, ensure_ascii=False), int(time.time() * 1000)))
                return True

            if not await db(request).run(f):
                raise ApiError(409, "likes_full", "You reached the liked songs limit.")
        else:
            sid = str(data.get("id") or "")[:80]
            await db(request).run(lambda c: c.execute("DELETE FROM music_likes WHERE tg_id=? AND sid=?", (uid, sid)))
        return JSONResponse({"liked": on})

    async def history(request):
        uid = await uid_of(request, True)
        s = _song((await m.body(request)).get("song"))
        if not s:
            raise ApiError(400, "bad_song", "That song can't be saved.")

        def f(c):
            c.execute("INSERT OR REPLACE INTO music_history(tg_id,sid,song,at) VALUES(?,?,?,?)", (uid, _sid(s), json.dumps(s, ensure_ascii=False), int(time.time() * 1000)))
            c.execute("DELETE FROM music_history WHERE tg_id=? AND sid NOT IN (SELECT sid FROM music_history WHERE tg_id=? ORDER BY at DESC LIMIT ?)", (uid, uid, MAX_HISTORY))

        await db(request).run(f)
        return JSONResponse({"ok": True})

    async def clear_history(request):
        uid = await uid_of(request, True)
        await db(request).run(lambda c: c.execute("DELETE FROM music_history WHERE tg_id=?", (uid,)))
        return JSONResponse({"ok": True})

    def owned(c, uid, pid):
        r = c.execute("SELECT id, name FROM music_playlists WHERE id=? AND tg_id=?", (pid, uid)).fetchone()
        if not r:
            raise ApiError(404, "no_playlist", "Playlist not found.")
        return r

    def pid_of(request):
        try:
            return int(request.path_params["pid"])
        except (TypeError, ValueError):
            raise ApiError(404, "no_playlist", "Playlist not found.")

    async def create_playlist(request):
        uid = await uid_of(request, True)
        data = await m.body(request)
        name = _name(data.get("name")) or "My playlist"
        first = _song(data.get("song")) if data.get("song") else None

        def f(c):
            if c.execute("SELECT COUNT(*) FROM music_playlists WHERE tg_id=?", (uid,)).fetchone()[0] >= MAX_PLAYLISTS:
                return None
            now = int(time.time() * 1000)
            pid = c.execute("INSERT INTO music_playlists(tg_id,name,created_at,updated_at) VALUES(?,?,?,?)", (uid, name, now, now)).lastrowid
            if first:
                c.execute("INSERT INTO music_playlist_songs(playlist_id,sid,song,pos) VALUES(?,?,?,0)", (pid, _sid(first), json.dumps(first, ensure_ascii=False)))
            return pid

        pid = await db(request).run(f)
        if pid is None:
            raise ApiError(409, "playlists_full", "You reached the playlist limit.")
        return JSONResponse({"id": pid, "name": name})

    async def get_playlist(request):
        uid = await uid_of(request)
        pid = pid_of(request)

        def f(c):
            r = owned(c, uid, pid)
            return {"id": r["id"], "name": r["name"], "songs": _songs(c.execute("SELECT song FROM music_playlist_songs WHERE playlist_id=? ORDER BY pos", (pid,)))}

        return JSONResponse(await db(request).run(f), headers={"Cache-Control": "private, no-store"})

    async def edit_playlist(request):
        uid = await uid_of(request, True)
        pid = pid_of(request)
        if request.method == "DELETE":
            def d(c):
                owned(c, uid, pid)
                c.execute("DELETE FROM music_playlist_songs WHERE playlist_id=?", (pid,))
                c.execute("DELETE FROM music_playlists WHERE id=?", (pid,))
            await db(request).run(d)
            return JSONResponse({"ok": True})
        data = await m.body(request)
        name = _name(data.get("name"))
        if not name:
            raise ApiError(400, "bad_name", "Give the playlist a name.")

        def f(c):
            owned(c, uid, pid)
            c.execute("UPDATE music_playlists SET name=?, updated_at=? WHERE id=?", (name, int(time.time() * 1000), pid))

        await db(request).run(f)
        return JSONResponse({"id": pid, "name": name})

    async def add_song(request):
        uid = await uid_of(request, True)
        pid = pid_of(request)
        s = _song((await m.body(request)).get("song"))
        if not s:
            raise ApiError(400, "bad_song", "That song can't be saved.")

        def f(c):
            owned(c, uid, pid)
            if c.execute("SELECT 1 FROM music_playlist_songs WHERE playlist_id=? AND sid=?", (pid, _sid(s))).fetchone():
                return "dup"
            n, top = c.execute("SELECT COUNT(*), COALESCE(MAX(pos),-1) FROM music_playlist_songs WHERE playlist_id=?", (pid,)).fetchone()
            if n >= MAX_PLAYLIST_SONGS:
                return "full"
            c.execute("INSERT INTO music_playlist_songs(playlist_id,sid,song,pos) VALUES(?,?,?,?)", (pid, _sid(s), json.dumps(s, ensure_ascii=False), top + 1))
            c.execute("UPDATE music_playlists SET updated_at=? WHERE id=?", (int(time.time() * 1000), pid))
            return "ok"

        out = await db(request).run(f)
        if out == "full":
            raise ApiError(409, "playlist_full", "This playlist is full.")
        return JSONResponse({"added": out == "ok", "duplicate": out == "dup"})

    async def remove_song(request):
        uid = await uid_of(request, True)
        pid = pid_of(request)
        sid = str((await m.body(request)).get("id") or "")[:80]

        def f(c):
            owned(c, uid, pid)
            c.execute("DELETE FROM music_playlist_songs WHERE playlist_id=? AND sid=?", (pid, sid))

        await db(request).run(f)
        return JSONResponse({"ok": True})

    def _backup(c, uid):
        out = {"app": "ella-music", "version": VERSION, "exported": int(time.time()),
               "likes": _songs(c.execute("SELECT song FROM music_likes WHERE tg_id=? ORDER BY at", (uid,))), "playlists": []}
        for r in c.execute("SELECT id, name FROM music_playlists WHERE tg_id=? ORDER BY id", (uid,)).fetchall():
            out["playlists"].append({"name": r["name"], "songs": _songs(c.execute("SELECT song FROM music_playlist_songs WHERE playlist_id=? ORDER BY pos", (r["id"],)))})
        return out

    def _restore(uid, data):
        """Merge a backup into the library (nothing is deleted)."""
        if not isinstance(data, dict) or data.get("app") != "ella-music":
            raise ApiError(400, "bad_backup", "That is not an Ella music backup.")
        likes = [s for s in (_song(x) for x in (data.get("likes") or [])[:MAX_LIKES]) if s]
        lists = []
        for pl in (data.get("playlists") or [])[:MAX_PLAYLISTS]:
            if isinstance(pl, dict):
                lists.append((_name(pl.get("name")) or "Playlist", [s for s in (_song(x) for x in (pl.get("songs") or [])[:MAX_PLAYLIST_SONGS]) if s]))

        def f(c):
            now = int(time.time() * 1000)
            nl = 0
            for i, s in enumerate(likes):
                cur = c.execute("INSERT OR IGNORE INTO music_likes(tg_id,sid,song,at) VALUES(?,?,?,?)", (uid, _sid(s), json.dumps(s, ensure_ascii=False), now + i))
                nl += cur.rowcount
            have = c.execute("SELECT COUNT(*) FROM music_playlists WHERE tg_id=?", (uid,)).fetchone()[0]
            npl = 0
            for name, songs in lists:
                if have + npl >= MAX_PLAYLISTS:
                    break
                pid = c.execute("INSERT INTO music_playlists(tg_id,name,created_at,updated_at) VALUES(?,?,?,?)", (uid, name, now, now)).lastrowid
                npl += 1
                for pos, s in enumerate(dict((_sid(x), x) for x in songs).values()):
                    c.execute("INSERT OR IGNORE INTO music_playlist_songs(playlist_id,sid,song,pos) VALUES(?,?,?,?)", (pid, _sid(s), json.dumps(s, ensure_ascii=False), pos))
            return {"likes": nl, "playlists": npl}

        return f

    async def read_json(request):
        if int(request.headers.get("content-length") or 0) > 3_000_000:
            raise ApiError(413, "too_large", "That backup is too big.")
        try:
            return await request.json()
        except Exception:
            raise ApiError(400, "bad_json", "That is not a backup file.")

    async def backup(request):
        uid = await uid_of(request)
        return JSONResponse(await db(request).run(lambda c: _backup(c, uid)), headers={"Cache-Control": "private, no-store"})

    async def restore(request):
        uid = await uid_of(request, True)
        return JSONResponse(await db(request).run(_restore(uid, await read_json(request))))

    # --- the bot (/musicbackup, /musicrestore): same secret as the group card, signed with the bot token
    def bot_uid(request):
        st = m.S(request)
        key = hmac.new(st.bot_token.encode(), b"bedroom-bot", hashlib.sha256).hexdigest() if st.bot_token else ""
        if not key or not hmac.compare_digest(key, request.headers.get("x-ella-key", "")):
            raise ApiError(403, "forbidden")
        try:
            return int(request.query_params.get("uid", ""))
        except ValueError:
            raise ApiError(400, "bad_param")

    async def bot_backup(request):
        uid = bot_uid(request)
        return JSONResponse(await db(request).run(lambda c: _backup(c, uid)), headers={"Cache-Control": "no-store"})

    async def bot_restore(request):
        uid = bot_uid(request)
        return JSONResponse(await db(request).run(_restore(uid, await read_json(request))))

    # --- import a list of songs ("Title - Artist" per line): each line is searched, the best match is added
    async def import_list(request):
        uid = await uid_of(request, True)
        data = await m.body(request)
        name = _name(data.get("name")) or "Imported playlist"
        lines = [" ".join(str(x).split())[:100] for x in (data.get("lines") or []) if str(x).strip()][:30]
        if not lines:
            raise ApiError(400, "no_lines", "Paste at least one song name.")
        sem = asyncio.Semaphore(4)

        async def find(q):
            async with sem:
                try:
                    rows = m.music.curate(await m._mixed(q, 1, 6), q, 1, allow_edits=True) or (await m._mixed(q, 1, 3))[:1]
                    return _song(rows[0]) if rows else None
                except Exception:  # noqa: BLE001
                    return None

        found = await asyncio.gather(*[find(q) for q in lines])
        songs = list(dict((_sid(x), x) for x in found if x).values())
        if not songs:
            raise ApiError(404, "nothing_found", "None of those songs were found.")

        def f(c):
            if c.execute("SELECT COUNT(*) FROM music_playlists WHERE tg_id=?", (uid,)).fetchone()[0] >= MAX_PLAYLISTS:
                return None
            now = int(time.time() * 1000)
            pid = c.execute("INSERT INTO music_playlists(tg_id,name,created_at,updated_at) VALUES(?,?,?,?)", (uid, name, now, now)).lastrowid
            for pos, s in enumerate(songs):
                c.execute("INSERT OR IGNORE INTO music_playlist_songs(playlist_id,sid,song,pos) VALUES(?,?,?,?)", (pid, _sid(s), json.dumps(s, ensure_ascii=False), pos))
            return pid

        pid = await db(request).run(f)
        if pid is None:
            raise ApiError(409, "playlists_full", "You reached the playlist limit.")
        return JSONResponse({"id": pid, "name": name, "added": len(songs), "missed": len(lines) - len([x for x in found if x])})

    return [
        Route("/api/music/library", overview, methods=["GET"]),
        Route("/api/music/library/likes", like, methods=["PUT", "DELETE"]),
        Route("/api/music/library/history", history, methods=["POST"]),
        Route("/api/music/library/history", clear_history, methods=["DELETE"]),
        Route("/api/music/library/playlists", create_playlist, methods=["POST"]),
        Route("/api/music/library/playlists/import", import_list, methods=["POST"]),
        Route("/api/music/library/playlists/{pid}", get_playlist, methods=["GET"]),
        Route("/api/music/library/playlists/{pid}", edit_playlist, methods=["PATCH", "DELETE"]),
        Route("/api/music/library/playlists/{pid}/songs", add_song, methods=["POST"]),
        Route("/api/music/library/playlists/{pid}/songs", remove_song, methods=["DELETE"]),
        Route("/api/music/library/backup", backup, methods=["GET"]),
        Route("/api/music/library/restore", restore, methods=["POST"]),
        Route("/api/music/library/bot/backup", bot_backup, methods=["GET"]),
        Route("/api/music/library/bot/restore", bot_restore, methods=["POST"]),
    ]
