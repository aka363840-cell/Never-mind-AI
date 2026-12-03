"""Which sticker packs (made with /kang) belong to a person. AppState `skp:<uid>` = JSON {"packs": [{"n": name, "t": title, "f": format}], "pending": title|None}."""
from __future__ import annotations

import json

from database.models import AppState
from database.session import db


async def load(uid: int) -> dict:
    async with db.tx() as s:
        row = await s.get(AppState, f"skp:{uid}")
    d = json.loads(row.value) if row and row.value else {}
    d.setdefault("packs", [])
    d.setdefault("pending", None)
    return d


async def save(uid: int, d: dict) -> None:
    async with db.tx() as s:
        row = await s.get(AppState, f"skp:{uid}")
        v = json.dumps(d, ensure_ascii=False)
        if row:
            row.value = v
        else:
            s.add(AppState(key=f"skp:{uid}", value=v))
