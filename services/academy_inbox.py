"""Academy inbox (owner request 2026-12-11): no Academy DMs - everything that used to be a private message is stored here and shown
when the player sends /inbox to the bot in private. The groups remind everyone (a footer line on every group announcement).
Read messages are deleted; at most KEEP unread messages per player (the oldest go first); anything older than KEEP_DAYS is purged."""
from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import delete, func, select

from database.models import AcademyInbox, aware, utcnow
from database.session import db
from utils.telegram import split_text

log = logging.getLogger(__name__)
KEEP = 40            # unread messages kept per player
KEEP_DAYS = 30
SHOW = 8             # messages shown per /inbox
MAX_TEXT = 3900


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


async def read(user_id: int, now: datetime | None = None) -> list[str]:
    """The newest SHOW messages as ready-to-send HTML parts (and deletes them); [] when the inbox is empty."""
    now = aware(now) if now else utcnow()
    async with db.tx() as s:
        rows = list((await s.execute(select(AcademyInbox).where(AcademyInbox.user_id == int(user_id))
                                     .order_by(AcademyInbox.id.desc()))).scalars())
        if not rows:
            return []
        shown = rows[:SHOW]
        await s.execute(delete(AcademyInbox).where(AcademyInbox.id.in_([r.id for r in shown])))
    rest = len(rows) - len(shown)
    body = "\n┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈\n".join(f"<i>{ago(r.created_at, now)}</i>\n{r.text}" for r in shown)
    head = f"📬 <b>Your Academy mail</b> · {len(shown)} of {len(rows)} new\n┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈\n"
    foot = f"\n┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈\n📥 {rest} more waiting - send /inbox again." if rest else ""
    return split_text(head + body + foot, 3900)


async def purge(now: datetime | None = None) -> int:
    from datetime import timedelta
    cut = (aware(now) if now else utcnow()) - timedelta(days=KEEP_DAYS)
    async with db.tx() as s:
        res = await s.execute(delete(AcademyInbox).where(AcademyInbox.created_at < cut))
        return int(res.rowcount or 0)
