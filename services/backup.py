"""SQLite backups (daily + on demand via /backup). For PostgreSQL use pg_dump instead."""
from __future__ import annotations

import asyncio
import os
import sqlite3
from datetime import datetime
from pathlib import Path

BACKUP_DIR = Path(os.getenv("BACKUP_DIR", "backups"))


def sqlite_file(url: str) -> str | None:
    if not url.startswith("sqlite") or ":///" not in url:
        return None
    path = url.split(":///", 1)[1]
    return None if path in ("", ":memory:") else path


def _do(src_path: str, keep: int) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    out = BACKUP_DIR / f"bot_{datetime.utcnow():%Y%m%d_%H%M%S}.db"
    src, dst = sqlite3.connect(src_path), sqlite3.connect(out)
    try:
        src.backup(dst)
    finally:
        dst.close(); src.close()
    for old in sorted(BACKUP_DIR.glob("bot_*.db"))[:-keep]:
        old.unlink(missing_ok=True)
    return out


async def make_backup(url: str, keep: int = int(os.getenv("BACKUP_KEEP", "2") or 2)) -> Path | None:
    path = sqlite_file(url)
    if path is None or not os.path.exists(path):
        return None
    return await asyncio.to_thread(_do, path, keep)


async def daily_backup(url: str) -> Path | None:
    """Creates one backup per UTC day."""
    if sqlite_file(url) is None:
        return None
    today = f"bot_{datetime.utcnow():%Y%m%d}"
    if BACKUP_DIR.exists() and any(p.name.startswith(today) for p in BACKUP_DIR.glob("bot_*.db")):
        return None
    return await make_backup(url)


def _restore(src_path: str, live_path: str) -> int:
    """Validate an uploaded SQLite backup and copy it over the live DB. Returns the number of users restored."""
    chk = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    try:
        if chk.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("The file is corrupted (integrity check failed).")
        tables = {r[0] for r in chk.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"users", "wallets"} <= tables:
            raise ValueError("This is not a valid bot database (users/wallets tables missing).")
        n = chk.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    finally:
        chk.close()
    src, dst = sqlite3.connect(src_path), sqlite3.connect(live_path, timeout=30)
    try:
        src.backup(dst)               # overwrites the live DB contents in one consistent step
    finally:
        dst.close(); src.close()
    return n


# what a backup must contain (table -> label). Everything lives in the one SQLite file, so all of it is saved & restored together.
TRACKED = {"users": "players", "wallets": "wallets", "marriages": "marriages", "children": "kids", "relations": "relatives",
           "properties": "houses", "clans": "clans", "pets": "pets", "app_state": "settings"}


def _summary(path: str) -> str:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        parts = [f"{con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]} {label}" for t, label in TRACKED.items() if t in have]
        line = "📦 " + " · ".join(parts)
        if "users" in have:
            cols = {r[1] for r in con.execute("PRAGMA table_info(users)")}
            if {"blocked_bot", "deleted_account"} <= cols:
                blocked = con.execute("SELECT COUNT(*) FROM users WHERE blocked_bot=1").fetchone()[0]
                deleted = con.execute("SELECT COUNT(*) FROM users WHERE deleted_account=1").fetchone()[0]
                line += f"\n🚫 {blocked} blocked the bot · 👻 {deleted} deleted accounts"
            if "started_dm" in cols:
                st = con.execute("SELECT COUNT(*) FROM users WHERE started_dm=1").fetchone()[0]
                go = con.execute("SELECT COUNT(*) FROM users WHERE started_dm=0").fetchone()[0]
                line += f"\n✅ {st} started the bot in DM · 👀 {go} only seen in groups"
        extra = []
        for t, label in (("group_members", "group members remembered"), ("waifu_picks", "waifu picks")):
            if t in have:
                extra.append(f"{con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]} {label}")
        if extra:
            line += "\n🌸 " + " · ".join(extra)
        if "group_settings" in have:
            cols = {r[1] for r in con.execute("PRAGMA table_info(group_settings)")}
            if "removed" in cols:
                groups = con.execute("SELECT COUNT(*) FROM group_settings WHERE removed=0").fetchone()[0]
                removed = con.execute("SELECT COUNT(*) FROM group_settings WHERE removed=1").fetchone()[0]
                line += f"\n💬 {groups} groups (+{removed} removed, kept for history)"
    finally:
        con.close()
    return line


async def summary(path: Path | str) -> str:
    try:
        return await asyncio.to_thread(_summary, str(path))
    except Exception:
        return ""


async def restore_backup(url: str, src_path: str) -> int:
    live = sqlite_file(url)
    if live is None:
        raise ValueError("Restore works only with SQLite.")
    if os.path.exists(live):
        await make_backup(url)        # safety copy of the current data first
    n = await asyncio.to_thread(_restore, src_path, live)
    from database.session import db
    await db.create_all()             # an older backup may lack newer tables (e.g. relations): create them empty
    await db.ensure_columns()         # ...or lack newer columns on an existing table: add those too
    return n


MAX_UNPACKED = 600 * 1024 * 1024


def zip_backup(path: Path) -> Path:
    """The same backup as a .zip next to it (a SQLite file shrinks about 4-5x), so a big one fits through /restoredb."""
    import zipfile
    zp = Path(str(path) + ".zip")
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.write(path, arcname=Path(path).name)
    return zp


def unpack_upload(raw: Path, dest: Path) -> None:
    """An uploaded backup: a plain .db, a .zip or a .gz of one -> `dest` (a SQLite file). ValueError with a plain message if it is not one."""
    import gzip
    import shutil
    import zipfile
    head = open(raw, "rb").read(16)
    if head.startswith(b"SQLite format 3"):
        shutil.move(str(raw), str(dest))
        return
    if zipfile.is_zipfile(raw):
        with zipfile.ZipFile(raw) as z:
            names = [i for i in z.infolist() if not i.is_dir() and i.file_size <= MAX_UNPACKED]
            names.sort(key=lambda i: (not i.filename.lower().endswith((".db", ".sqlite", ".sqlite3")), -i.file_size))
            if not names:
                raise ValueError("The zip has no database file inside.")
            with z.open(names[0]) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
    elif head[:2] == b"\x1f\x8b":
        with gzip.open(raw, "rb") as src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out)
    else:
        raise ValueError("That is not a backup file (send the .db, or a .zip / .gz of it).")
    if os.path.getsize(dest) > MAX_UNPACKED or not open(dest, "rb").read(16).startswith(b"SQLite format 3"):
        dest.unlink(missing_ok=True)
        raise ValueError("The file inside is not a SQLite backup.")
