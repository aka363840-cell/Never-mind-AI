"""/couple - the couple of the day of a group. Two random members of the chat, the same pair for 24 h whoever asks,
a new pair only after that. Stored as AppState `cpl:<chat>` = JSON {a, b, an, bn, ts}. Pure fun: not a marriage / family."""
from __future__ import annotations

import asyncio
import json
import random
import time

from database.models import AppState
from database.session import db
from services import waifu as wf

HOURS = 24
_locks: dict[int, asyncio.Lock] = {}


def left(ts: float, now: float | None = None) -> int:
    """Seconds until a pair picked at `ts` runs out (0 = already over)."""
    return max(0, int(ts + HOURS * 3600 - (now if now is not None else time.time())))


async def _get(chat_id: int) -> dict | None:
    async with db.tx() as s:
        row = await s.get(AppState, f"cpl:{chat_id}")
    return json.loads(row.value) if row and row.value else None


async def _put(chat_id: int, d: dict) -> None:
    async with db.tx() as s:
        row = await s.get(AppState, f"cpl:{chat_id}")
        if row:
            row.value = json.dumps(d)
        else:
            s.add(AppState(key=f"cpl:{chat_id}", value=json.dumps(d)))


async def today(chat_id: int, check=None, admins=None) -> dict | None:
    """The chat's couple (picking a new one when the old one expired). None when the chat has fewer than two known members.
    check(uid, strict) / admins() work like in services.waifu.pick (network calls are made outside DB transactions)."""
    async with _locks.setdefault(chat_id, asyncio.Lock()):
        cur = await _get(chat_id)
        if cur and left(cur["ts"]) > 0:
            return {**cur, "fresh": False}
        async with db.tx() as s:
            pool = await wf._pool(s, chat_id, 0)
        if check is not None and len(pool) < wf.THIN:
            await wf._discover(chat_id, 0, check, admins)
            async with db.tx() as s:
                pool = await wf._pool(s, chat_id, 0)
        random.shuffle(pool)
        if cur:
            prev = {cur["a"], cur["b"]}
            pool.sort(key=lambda u: u.id in prev)                  # the previous pair goes last: fresh faces when possible
        chosen = []
        for u in pool[:20]:
            if check is None or await check(u.id, False):
                chosen.append(u)
                if len(chosen) == 2:
                    break
        if len(chosen) < 2:
            return None
        d = {"a": chosen[0].id, "b": chosen[1].id, "an": chosen[0].first_name, "bn": chosen[1].first_name, "ts": time.time()}
        await _put(chat_id, d)
        return {**d, "fresh": True}
