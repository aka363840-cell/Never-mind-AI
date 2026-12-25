"""Ella Gaming's own database (SQLite, WAL). It is a separate file from the bot's database and shares no tables.

All access goes through one connection guarded by a lock and executed in a worker thread (`asyncio.to_thread`),
so the event loop is never blocked. Every statement is parameterised."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS players(
  tg_id INTEGER PRIMARY KEY,
  first_name TEXT NOT NULL DEFAULT '', last_name TEXT NOT NULL DEFAULT '', username TEXT NOT NULL DEFAULT '',
  photo_url TEXT NOT NULL DEFAULT '', language_code TEXT NOT NULL DEFAULT '',
  nickname TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL, last_seen_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS favorites(
  tg_id INTEGER NOT NULL, slug TEXT NOT NULL, created_at INTEGER NOT NULL, PRIMARY KEY(tg_id, slug));
CREATE TABLE IF NOT EXISTS recent_games(
  tg_id INTEGER NOT NULL, slug TEXT NOT NULL, last_played_at INTEGER NOT NULL, play_count INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY(tg_id, slug));
CREATE INDEX IF NOT EXISTS ix_recent_user ON recent_games(tg_id, last_played_at DESC);
CREATE TABLE IF NOT EXISTS launches(
  id INTEGER PRIMARY KEY AUTOINCREMENT, tg_id INTEGER NOT NULL, slug TEXT NOT NULL,
  started_at INTEGER NOT NULL, last_seen_at INTEGER NOT NULL, ended_at INTEGER, duration_s INTEGER,
  platform TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_launch_user ON launches(tg_id, started_at DESC);
CREATE INDEX IF NOT EXISTS ix_launch_slug ON launches(slug, started_at);
CREATE TABLE IF NOT EXISTS premium_results(
  id INTEGER PRIMARY KEY AUTOINCREMENT, tg_id INTEGER NOT NULL, game TEXT NOT NULL, won INTEGER NOT NULL DEFAULT 0, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ix_pr_user ON premium_results(tg_id, at);
CREATE TABLE IF NOT EXISTS game_checks(
  slug TEXT PRIMARY KEY, verdict TEXT NOT NULL, reasons TEXT NOT NULL DEFAULT '[]', warnings TEXT NOT NULL DEFAULT '[]',
  http_status INTEGER, checked_at INTEGER NOT NULL, signature TEXT NOT NULL DEFAULT '', browser_checked INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS music_likes(
  tg_id INTEGER NOT NULL, sid TEXT NOT NULL, song TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(tg_id, sid));
CREATE INDEX IF NOT EXISTS ix_likes_user ON music_likes(tg_id, at DESC);
CREATE TABLE IF NOT EXISTS music_history(
  tg_id INTEGER NOT NULL, sid TEXT NOT NULL, song TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(tg_id, sid));
CREATE INDEX IF NOT EXISTS ix_hist_user ON music_history(tg_id, at DESC);
CREATE TABLE IF NOT EXISTS music_playlists(
  id INTEGER PRIMARY KEY AUTOINCREMENT, tg_id INTEGER NOT NULL, name TEXT NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ix_pl_user ON music_playlists(tg_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS music_playlist_songs(
  playlist_id INTEGER NOT NULL REFERENCES music_playlists(id) ON DELETE CASCADE, sid TEXT NOT NULL, song TEXT NOT NULL, pos INTEGER NOT NULL,
  PRIMARY KEY(playlist_id, sid));
CREATE INDEX IF NOT EXISTS ix_pls_pos ON music_playlist_songs(playlist_id, pos);
"""

MAX_FAVORITES = 500
MAX_RECENT = 60
MAX_LAUNCHES_PER_USER = 300
PREMIUM_DAILY_CAP = 20
MAX_SESSION_SECONDS = 12 * 3600


class Database:
    def __init__(self, path: Path | str):
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            for pragma in ("journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON", "busy_timeout=5000"):
                self._conn.execute(f"PRAGMA {pragma}")
            self._conn.executescript(SCHEMA)

    # -- plumbing -------------------------------------------------------------------------------------------
    def _run(self, fn):
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                out = fn(self._conn)
                self._conn.execute("COMMIT")
                return out
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise

    async def run(self, fn):
        return await asyncio.to_thread(self._run, fn)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- players --------------------------------------------------------------------------------------------
    async def upsert_player(self, u: dict) -> dict:
        now = int(time.time())

        def f(c: sqlite3.Connection):
            c.execute(
                """INSERT INTO players(tg_id,first_name,last_name,username,photo_url,language_code,created_at,last_seen_at)
                   VALUES(?,?,?,?,?,?,?,?)
                   ON CONFLICT(tg_id) DO UPDATE SET first_name=excluded.first_name,last_name=excluded.last_name,
                   username=excluded.username,photo_url=excluded.photo_url,language_code=excluded.language_code,
                   last_seen_at=excluded.last_seen_at""",
                (u["id"], str(u.get("first_name", ""))[:64], str(u.get("last_name", ""))[:64],
                 str(u.get("username", ""))[:64], str(u.get("photo_url", ""))[:300],
                 str(u.get("language_code", ""))[:12], now, now))
            return dict(c.execute("SELECT * FROM players WHERE tg_id=?", (u["id"],)).fetchone())

        return await self.run(f)

    async def get_player(self, uid: int) -> dict | None:
        def f(c):
            r = c.execute("SELECT * FROM players WHERE tg_id=?", (uid,)).fetchone()
            return dict(r) if r else None
        return await self.run(f)

    async def set_nickname(self, uid: int, nick: str) -> None:
        await self.run(lambda c: c.execute("UPDATE players SET nickname=? WHERE tg_id=?", (nick, uid)))

    # -- favourites -----------------------------------------------------------------------------------------
    async def favorites(self, uid: int) -> list[str]:
        def f(c):
            return [r["slug"] for r in c.execute("SELECT slug FROM favorites WHERE tg_id=? ORDER BY created_at DESC", (uid,))]
        return await self.run(f)

    async def set_favorite(self, uid: int, slug: str, on: bool) -> bool:
        """Returns False if the favourites limit is reached."""
        def f(c):
            if on:
                n = c.execute("SELECT COUNT(*) FROM favorites WHERE tg_id=?", (uid,)).fetchone()[0]
                exists = c.execute("SELECT 1 FROM favorites WHERE tg_id=? AND slug=?", (uid, slug)).fetchone()
                if n >= MAX_FAVORITES and not exists:
                    return False
                c.execute("INSERT OR IGNORE INTO favorites(tg_id,slug,created_at) VALUES(?,?,?)", (uid, slug, int(time.time())))
            else:
                c.execute("DELETE FROM favorites WHERE tg_id=? AND slug=?", (uid, slug))
            return True
        return await self.run(f)

    # -- recents / launches / sessions ----------------------------------------------------------------------
    async def recent(self, uid: int, limit: int = 20) -> list[dict]:
        def f(c):
            return [dict(r) for r in c.execute(
                "SELECT slug,last_played_at,play_count FROM recent_games WHERE tg_id=? ORDER BY last_played_at DESC LIMIT ?", (uid, limit))]
        return await self.run(f)

    async def start_session(self, uid: int, slug: str, platform: str) -> int:
        now = int(time.time())

        def f(c):
            cur = c.execute("INSERT INTO launches(tg_id,slug,started_at,last_seen_at,platform) VALUES(?,?,?,?,?)",
                            (uid, slug, now, now, platform[:24]))
            c.execute("""INSERT INTO recent_games(tg_id,slug,last_played_at,play_count) VALUES(?,?,?,1)
                         ON CONFLICT(tg_id,slug) DO UPDATE SET last_played_at=excluded.last_played_at, play_count=play_count+1""",
                      (uid, slug, now))
            c.execute("""DELETE FROM recent_games WHERE tg_id=? AND slug NOT IN
                         (SELECT slug FROM recent_games WHERE tg_id=? ORDER BY last_played_at DESC LIMIT ?)""", (uid, uid, MAX_RECENT))
            c.execute("""DELETE FROM launches WHERE tg_id=? AND id NOT IN
                         (SELECT id FROM launches WHERE tg_id=? ORDER BY id DESC LIMIT ?)""", (uid, uid, MAX_LAUNCHES_PER_USER))
            return cur.lastrowid
        return await self.run(f)

    async def touch_session(self, uid: int, sid: int, ended: bool) -> bool:
        """Heartbeat / end. Duration = last heartbeat - start (measurable only while the app is open)."""
        now = int(time.time())

        def f(c):
            r = c.execute("SELECT started_at,ended_at FROM launches WHERE id=? AND tg_id=?", (sid, uid)).fetchone()
            if not r:
                return False
            if r["ended_at"] is not None:
                return True
            dur = max(0, min(now - r["started_at"], MAX_SESSION_SECONDS))
            if ended:
                c.execute("UPDATE launches SET last_seen_at=?,ended_at=?,duration_s=? WHERE id=?", (now, now, dur, sid))
            else:
                c.execute("UPDATE launches SET last_seen_at=?,duration_s=? WHERE id=?", (now, dur, sid))
            return True
        return await self.run(f)

    async def history(self, uid: int, limit: int = 30) -> list[dict]:
        def f(c):
            return [dict(r) for r in c.execute(
                "SELECT slug,started_at,duration_s FROM launches WHERE tg_id=? ORDER BY id DESC LIMIT ?", (uid, limit))]
        return await self.run(f)

    async def stats(self, uid: int) -> dict:
        """Lifetime activity for the profile: distinct games, sessions and measured play time."""
        def f(c):
            r = c.execute(
                "SELECT COUNT(*) AS sessions, COUNT(DISTINCT slug) AS games_played, "
                "COALESCE(SUM(duration_s), 0) AS seconds, MAX(started_at) AS last_played_at "
                "FROM launches WHERE tg_id=?", (uid,)).fetchone()
            return dict(r)
        return await self.run(f)

    async def record_result(self, uid: int, game: str, won: bool) -> bool:
        """A finished premium table (UNO / Ludo / Chess). At most PREMIUM_DAILY_CAP results per player per day count (anti-farming)."""
        now = int(time.time())

        def f(c):
            n = c.execute("SELECT COUNT(*) FROM premium_results WHERE tg_id=? AND at>=?", (uid, now - 86400)).fetchone()[0]
            if n >= PREMIUM_DAILY_CAP:
                return False
            c.execute("INSERT INTO premium_results(tg_id,game,won,at) VALUES(?,?,?,?)", (uid, game[:16], 1 if won else 0, now))
            c.execute("DELETE FROM premium_results WHERE tg_id=? AND id NOT IN (SELECT id FROM premium_results WHERE tg_id=? ORDER BY id DESC LIMIT 500)", (uid, uid))
            return True
        return await self.run(f)

    async def leaderboard(self, days: int | None, limit: int = 50) -> list[dict]:
        """Ranking by points (days=None -> all time). Points = 10 per session + 1 per minute played (max 30 per session) + 20 per different game tried
        + 15 per finished UNO/Ludo/Chess table + 35 more for winning it."""
        since = 0 if days is None else int(time.time()) - days * 86400

        def f(c):
            rows = {r["id"]: dict(r) for r in c.execute(
                "SELECT tg_id AS id, COUNT(*) AS sessions, COUNT(DISTINCT slug) AS games_played, "
                "SUM(MIN(COALESCE(duration_s,0)/60, 30)) AS minutes, SUM(COALESCE(duration_s,0)) AS seconds "
                "FROM launches WHERE started_at>=? GROUP BY tg_id", (since,))}
            for r in c.execute("SELECT tg_id AS id, COUNT(*) AS tables, SUM(won) AS wins FROM premium_results WHERE at>=? GROUP BY tg_id", (since,)):
                rows.setdefault(r["id"], {"id": r["id"], "sessions": 0, "games_played": 0, "minutes": 0, "seconds": 0}).update(tables=r["tables"], wins=r["wins"])
            for r in rows.values():
                r.setdefault("tables", 0); r.setdefault("wins", 0)
                r["points"] = r["sessions"] * 10 + r["minutes"] + r["games_played"] * 20 + r["tables"] * 15 + r["wins"] * 35
            top = sorted(rows.values(), key=lambda r: (-r["points"], -r["seconds"], r["id"]))[:limit]
            for r in top:
                p = c.execute("SELECT first_name,username,nickname,photo_url FROM players WHERE tg_id=?", (r["id"],)).fetchone()
                r["name"] = (p["nickname"] or p["first_name"] or p["username"] or "Player") if p else "Player"
                r["photo_url"] = p["photo_url"] if p else ""
                r["top"] = [x["slug"] for x in c.execute(
                    "SELECT slug FROM launches WHERE tg_id=? AND started_at>=? GROUP BY slug ORDER BY COUNT(*) DESC, MAX(id) DESC LIMIT 3", (r["id"], since))]
            return top
        return await self.run(f)

    async def popularity(self, days: int = 30) -> dict[str, int]:
        since = int(time.time()) - days * 86400

        def f(c):
            return {r["slug"]: r["n"] for r in c.execute(
                "SELECT slug,COUNT(*) n FROM launches WHERE started_at>=? GROUP BY slug", (since,))}
        return await self.run(f)

    # -- scan verdicts --------------------------------------------------------------------------------------
    async def save_check(self, slug: str, verdict: str, reasons: list[str], warnings: list[str], status: int | None,
                         signature: str, browser: bool) -> None:
        await self.run(lambda c: c.execute(
            """INSERT INTO game_checks(slug,verdict,reasons,warnings,http_status,checked_at,signature,browser_checked)
               VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(slug) DO UPDATE SET verdict=excluded.verdict,reasons=excluded.reasons,
               warnings=excluded.warnings,http_status=excluded.http_status,checked_at=excluded.checked_at,
               signature=excluded.signature,browser_checked=excluded.browser_checked""",
            (slug, verdict, json.dumps(reasons), json.dumps(warnings), status, int(time.time()), signature, int(browser))))

    async def checks(self) -> dict[str, dict]:
        def f(c):
            out = {}
            for r in c.execute("SELECT * FROM game_checks"):
                d = dict(r)
                d["reasons"] = json.loads(d["reasons"])
                d["warnings"] = json.loads(d["warnings"])
                out[d["slug"]] = d
            return out
        return await self.run(f)
