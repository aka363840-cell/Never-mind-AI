"""Academy inbox (owner request 2026-12-11): no Academy DMs - everything that used to be a private message is stored here and shown
when the player sends /inbox to the bot in private. The groups remind everyone (a footer line on every group announcement).
Pages (several messages per page, ◀️ ▶️, one message edited in place); the Clear button deletes them. Storage is tiny and bounded: KEEP messages per player of at most MAX_TEXT characters, anything older than KEEP_DAYS is purged."""
from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import delete, func, select

from database.models import AcademyInbox, aware, utcnow
from database.session import db
from utils.telegram import split_text

log = logging.getLogger(__name__)
KEEP = 10            # messages kept per player (the oldest go first)
KEEP_DAYS = 7
MAX_TEXT = 1200


async def add(user_id: int, text: str, now: datetime | None = None) -> None:
    """Store one message for a player (prunes the oldest beyond KEEP in the same transaction)."""
    text = (text or "").strip()
    if not text:
        return
    async with db.tx() as s:
        s.add(AcademyInbox(user_id=int(user_id), text=text[:MAX_TEXT], created_at=now or utcnow()))
        await s.flush()
        old = (await s.execute(select(AcademyInbox.id).where(AcademyInbox.user_id == int(user_id))
                               .order_by(AcademyInbox.id.desc()).offset(KEEP))).scalars().all()
        if old:
            await s.execute(delete(AcademyInbox).where(AcademyInbox.id.in_(old)))


async def unread(user_id: int) -> int:
    async with db.tx() as s:
        return int((await s.execute(select(func.count()).select_from(AcademyInbox).where(AcademyInbox.user_id == int(user_id)))).scalar_one())


def ago(then: datetime, now: datetime) -> str:
    sec = max(0, int((aware(now) - aware(then)).total_seconds()))
    if sec < 90:
        return "just now"
    if sec < 3600:
        return f"{sec // 60} min ago"
    if sec < 86400:
        return f"{sec // 3600} h ago"
    return f"{sec // 86400} d ago"


PAGE_CHARS = 3000    # one page = one Telegram message (limit 4096)


async def items(user_id: int) -> list[AcademyInbox]:
    """The player's waiting messages, newest first."""
    async with db.tx() as s:
        return list((await s.execute(select(AcademyInbox).where(AcademyInbox.user_id == int(user_id))
                                     .order_by(AcademyInbox.id.desc()))).scalars())


def build_pages(rows, now: datetime) -> list[str]:
    """Pack the messages into pages of at most PAGE_CHARS characters (a message is never split). [] when empty."""
    now = aware(now)
    pages: list[str] = []
    cur: list[str] = []
    size = 0
    for r in rows:
        block = f"<i>{ago(r.created_at, now)}</i>\n{r.text}"
        if cur and size + len(block) > PAGE_CHARS:
            pages.append(SEP.join(cur)); cur, size = [], 0
        cur.append(block); size += len(block) + len(SEP)
    if cur:
        pages.append(SEP.join(cur))
    n = len(pages)
    return [f"📬 <b>Your Academy mail</b>  <i>({i + 1}/{n})</i>\n{SEP}{pg}" for i, pg in enumerate(pages)]


SEP = "\n┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈\n"


async def clear(user_id: int) -> int:
    async with db.tx() as s:
        res = await s.execute(delete(AcademyInbox).where(AcademyInbox.user_id == int(user_id)))
        return int(res.rowcount or 0)


async def purge(now: datetime | None = None) -> int:
    from datetime import timedelta
    cut = (aware(now) if now else utcnow()) - timedelta(days=KEEP_DAYS)
    async with db.tx() as s:
        res = await s.execute(delete(AcademyInbox).where(AcademyInbox.created_at < cut))
        return int(res.rowcount or 0)
