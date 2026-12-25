"""Owner request: in a private chat the bot's commands do nothing (no /kiss, /kill, calculator, translate ...).

Only /start, /menu, /help, /about, /rules, /getsong and the personal music backup (/musicbackup, /musicrestore) answer in a DM (they just show pages, like the menu buttons). The owner keeps every
command (admin tools). Plain text, buttons and inline mode are not touched. The message is dropped silently - no reply."""
from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import Message, TelegramObject

from services import admin as admin_svc

DM_OK = frozenset({"start", "menu", "help", "about", "rules", "rule", "guide", "inbox", "mail", "getsong", "dl", "download", "musicbackup", "musicrestore"})


def command_of(m: Message) -> str | None:
    """'kiss' for '/kiss@bot x' (text or caption); None when the message is not a command."""
    t = (m.text or m.caption or "").lstrip()
    if not t.startswith("/") or len(t) < 2:
        return None
    return t[1:].split(None, 1)[0].split("@", 1)[0].lower() or None


class DmCommandGate(BaseMiddleware):
    async def __call__(self, handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]], event: TelegramObject, data: dict[str, Any]) -> Any:
        if isinstance(event, Message) and event.chat.type == "private":
            cmd = command_of(event)
            if cmd and cmd not in DM_OK:
                u = event.from_user
                if u is None or admin_svc.role(u.id) == "none":
                    return None                                  # silent: nothing happens
        return await handler(event, data)
