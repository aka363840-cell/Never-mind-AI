"""Owner-only economy abuse report (read-only): who earned abnormally much, and who funnels diamonds to one account."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from database.models import Transaction, User, utcnow
from database.session import db

TRANSFER_KINDS = ("pay_in", "market_sell", "gift_partner")
EXCLUDE = ("give", "take", "setbalance", "start_bonus")        # staff actions are not "earnings"


async def report(hours: int = 24, limit: int = 8) -> dict:
    since = utcnow() - timedelta(hours=hours)
    async with db.tx() as s:
        earners = (await s.execute(
            select(Transaction.user_id, User.first_name, func.sum(Transaction.amount).label("t"), func.count())
            .join(User, User.id == Transaction.user_id)
            .where(Transaction.amount > 0, Transaction.created_at >= since, Transaction.kind.notin_(EXCLUDE + TRANSFER_KINDS))
            .group_by(Transaction.user_id, User.first_name).order_by(func.sum(Transaction.amount).desc()).limit(limit))).all()
        pairs = (await s.execute(
            select(Transaction.counterparty_id, Transaction.user_id, func.count().label("n"), func.sum(Transaction.amount))
            .where(Transaction.kind.in_(TRANSFER_KINDS), Transaction.created_at >= since, Transaction.counterparty_id.isnot(None))
            .group_by(Transaction.counterparty_id, Transaction.user_id).having(func.count() >= 3)
            .order_by(func.sum(Transaction.amount).desc()).limit(limit))).all()
    return {"earners": [(r[0], r[1] or "?", int(r[2]), int(r[3])) for r in earners],
            "pairs": [(r[0], r[1], int(r[2]), int(r[3] or 0)) for r in pairs]}
