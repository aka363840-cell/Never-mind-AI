"""Word Drop guess catcher.

There are deliberately NO commands for this game: the background loop in services/worddrop.py posts a picture every
two hours by itself. This middleware only watches group messages and closes the round for the first exact answer.
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import Message, TelegramObject

from services import worddrop as wd

log = logging.getLogger(__name__)


class WordDropMiddleware(BaseMiddleware):
    async def __call__(self, handler: Callable[[TelegramObject, dict], Awaitable[Any]],
                       event: TelegramObject, data: dict[str, Any]) -> Any:
        try:
            if (isinstance(event, Message) and event.from_user and not event.from_user.is_bot
                    and event.chat.type in ("group", "supergroup") and event.chat.id in wd.ROUNDS):
                text = event.text or ""
                if text and not text.startswith("/") and await wd.try_win(data["bot"], event):
                    return None
        except Exception:
            log.exception("word drop guess failed")
        return await handler(event, data)
