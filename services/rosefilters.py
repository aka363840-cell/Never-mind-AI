"""Keyword reply filters per chat, stored as AppState `rf:<chat>` = JSON {keyword: [reply, ...]}.
A reply is {"k": "text"|"photo"|"sticker"|..., "f": file_id, "t": html text/caption}. Cached in memory, reloaded on change."""
from __future__ import annotations

import json

from database.models import AppState
from database.session import db
from services.errors import GameError
from utils.rfilters import MAX_KEYWORDS

_cache: dict[int, dict] = {}


async def load(chat_id: int) -> dict:
    if chat_id in _cache:
        return _cache[chat_id]
    async with db.tx() as s:
        row = await s.get(AppState, f"rf:{chat_id}")
    data = json.loads(row.value) if row and row.value else {}
    _cache[chat_id] = data
    return data


async def _save(chat_id: int, data: dict) -> None:
    async with db.tx() as s:
        row = await s.get(AppState, f"rf:{chat_id}")
        val = json.dumps(data, ensure_ascii=False)
        if row:
            row.value = val
        else:
            s.add(AppState(key=f"rf:{chat_id}", value=val))
    _cache[chat_id] = data


async def add(chat_id: int, keyword: str, replies: list[dict]) -> bool:
    """Set the replies of a keyword. True when it replaced an existing filter."""
    data = dict(await load(chat_id))
    if keyword not in data and len(data) >= MAX_KEYWORDS:
        raise GameError(f"📦 This chat already has {MAX_KEYWORDS} filters (the maximum).")
    existed = keyword in data
    data[keyword] = replies
    await _save(chat_id, data)
    return existed


async def remove(chat_id: int, keyword: str) -> bool:
    data = dict(await load(chat_id))
    if keyword not in data:
        return False
    del data[keyword]
    await _save(chat_id, data)
    return True


async def clear(chat_id: int) -> int:
    n = len(await load(chat_id))
    await _save(chat_id, {})
    return n
