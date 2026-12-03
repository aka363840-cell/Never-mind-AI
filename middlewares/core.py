from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.dispatcher.event.bases import CancelHandler, RejectHandler, SkipHandler
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import CallbackQuery, Message, TelegramObject

from game.rules import R
from services import admin as admin_svc, users
from services.errors import GameError
from services.kv import kv
from utils import brand
from utils.addressed import addressed
from utils.fmt import esc
from utils.commands import ensure_scope
from utils.telegram import safe_answer, strip_html

log = logging.getLogger(__name__)
GROUP_OK = ("/start", "/help", "/settings", "/menu", "/about")


async def maintenance_on() -> bool:
    cached = await kv.get("maint")
    if cached is None:
        cached = await users.get_state("maintenance", "0")
        await kv.put("maint", cached, 5)
    return cached == "1"


CMD_MAX, CMD_WINDOW_S, CMD_COOLDOWN_S = 5, 60, 20      # max 5 commands per minute, then a 20 s cooldown


async def _command_allowed(uid: int, event: Message) -> bool:
    """Max CMD_MAX commands per CMD_WINDOW_S per user; going over triggers a CMD_COOLDOWN_S lock (owner is exempt)."""
    left = await kv.ttl(f"cmdlock:{uid}")
    if left > 0:
        return False                                   # silent while locked: no reply spam
    if await kv.incr_window(f"cmd:{uid}", CMD_WINDOW_S) > CMD_MAX:
        await kv.put(f"cmdlock:{uid}", "1", CMD_COOLDOWN_S)
        try:
            await event.reply(f"⏳ Too many commands! Max {CMD_MAX} per minute. Try again in {CMD_COOLDOWN_S}s.")
        except Exception:
            pass
        return False
    return True


def _others(m: Message) -> list:
    """Other real people a group message points at: the replied-to author, @-text-mentions, the forwarded-from user."""
    out = {}
    r = m.reply_to_message
    if r and r.from_user and not r.from_user.is_bot and r.sender_chat is None:
        out[r.from_user.id] = r.from_user
    for e in (m.entities or m.caption_entities or []):
        if e.type == "text_mention" and e.user and not e.user.is_bot:
            out[e.user.id] = e.user
    fo = getattr(m, "forward_origin", None)
    fu = getattr(fo, "sender_user", None)
    if fu and not fu.is_bot:
        out[fu.id] = fu
    return [u for uid, u in out.items() if uid != getattr(m.from_user, "id", None)]


class ErrorMiddleware(BaseMiddleware):
    """Turns expected GameErrors into friendly replies; never leaks internals."""

    async def __call__(self, handler: Callable, event: TelegramObject, data: dict[str, Any]) -> Any:
        try:
            return await handler(event, data)
        except GameError as e:
            if isinstance(event, CallbackQuery):
                await safe_answer(event, str(e), alert=True)
            elif isinstance(event, Message):
                await event.reply(str(e))
        except TelegramForbiddenError:
            # Only a PRIVATE chat refusing us means "this person blocked the bot". In a group it just means the bot may
            # not write there (muted, no rights...) - that says nothing about the user.
            uid = getattr(data.get("event_from_user"), "id", None)
            chat = data.get("event_chat")
            if uid and chat is not None and chat.type == "private":
                await users.mark_blocked(uid)
        except TelegramBadRequest as e:
            if "query is too old" in str(e) or "not modified" in str(e):
                return
            log.exception("Telegram bad request")
        except (SkipHandler, CancelHandler, RejectHandler):
            raise                                   # control flow, not an error: let the dispatcher try the next handler
        except Exception:
            log.exception("Unhandled error in handler")
            try:
                if isinstance(event, CallbackQuery):
                    await safe_answer(event, "Something went wrong. Please try again.", alert=True)
                elif isinstance(event, Message):
                    await event.reply("⚠️ Something went wrong. Please try again in a moment.")
            except Exception:
                pass


def _is_mod_handler(data: dict) -> bool:
    """Handlers registered by the moderation module carry flags={'moderation': True} (belt and braces next to data['mod_ns'])."""
    try:
        from aiogram.dispatcher.flags import get_flag
        return bool(get_flag(data, "moderation"))
    except Exception:
        return False


class CoreMiddleware(BaseMiddleware):
    """Throttling, callback-replay guard, auto-registration, ban/mute/maintenance, group settings."""

    async def __call__(self, handler: Callable, event: TelegramObject, data: dict[str, Any]) -> Any:
        if data.get("mod_ns") or _is_mod_handler(data):                      # moderation module handlers: fully separate from game gating (see moderation/base.py)
            return await handler(event, data)
        tg = data.get("event_from_user")
        if tg is None or tg.is_bot:
            return await handler(event, data)
        in_group = isinstance(event, Message) and event.chat.type in ("group", "supergroup")
        if in_group and event.new_chat_members:
            for nm in event.new_chat_members:        # register new joiners instantly, before they ever write
                if not nm.is_bot:
                    try:
                        await users.touch(nm.id, nm.username, nm.full_name or nm.first_name)
                        await users.note_member(event.chat.id, nm.id)
                    except Exception:
                        pass
        if in_group:
            from services import events as _ev
            _ev.note_activity(event.chat.id)
        if in_group and not event.left_chat_member:
            await users.note_member(event.chat.id, tg.id)      # per-group roster /waifu picks from (commands count too)
        if in_group:
            for other in _others(event):                       # also: who was replied to / tagged / forwarded - they are in this group too
                await users.note_seen(other)
                await users.note_member(event.chat.id, other.id)
            import asyncio as _aio
            from services import avatar as _av
            _aio.create_task(_av.refresh_quietly(data["bot"], tg.id))
            from services import members as _mem
            _aio.create_task(_mem.auto_scan(data["bot"], event.chat.id))     # thin roster -> one quiet scan a day      # keeps a profile picture on file (at most every 3 days)
        if in_group and not (event.text or "").startswith("/") and not (event.new_chat_members or event.left_chat_member):
            await users.note_seen(tg)          # remember who is in the group, so tagging them later always works
            # group chatter that isn't for the bot (no @mention / reply / its name): skip the rest of the DB work
            if "plain_mod" not in data and not addressed(event, await data["bot"].me())[0]:
                return
        if isinstance(event, Message) and admin_svc.role(tg.id) != "none":
            await ensure_scope(data["bot"], event.chat.id, tg.id, group=in_group)   # owner/mod '/' menu
        if isinstance(event, Message) and (event.text or "").startswith("/") and admin_svc.role(tg.id) != "owner":
            if not await _command_allowed(tg.id, event):
                return
        if admin_svc.role(tg.id) != "owner" and await kv.incr_window(f"thr:{tg.id}", R.command_rate_window_s) > R.command_rate_max:
            if isinstance(event, CallbackQuery):
                await safe_answer(event, "Slow down a little ✋")
            return
        if isinstance(event, CallbackQuery):
            mid = event.message.message_id if event.message else 0
            if not await kv.set_nx(f"cb:{tg.id}:{mid}:{event.data}", 1.5):   # double-tap / replay
                await safe_answer(event)
                return
        user = await users.touch(tg.id, tg.username, tg.full_name or tg.first_name)
        _chat = data.get("event_chat")
        if _chat is not None and _chat.type == "private" and user.started_dm is not True:
            await users.mark_started(tg.id)            # they talked to the bot in private: we can DM them
        if user.is_banned:
            if isinstance(event, Message) and event.chat.type == "private":
                await event.answer("🚫 Your account is suspended.")
            elif isinstance(event, CallbackQuery):
                await safe_answer(event, "Your account is suspended.", True)
            return
        if user.is_muted:
            return
        if await maintenance_on() and admin_svc.role(tg.id) == "none":
            if isinstance(event, Message) and event.chat.type == "private":
                await event.answer(f"🛠 {esc(brand.name())} is under maintenance. Back soon!")
            elif isinstance(event, CallbackQuery):
                await safe_answer(event, "Maintenance in progress.", True)
            return
        chat = data.get("event_chat")
        if chat and chat.type in ("group", "supergroup"):
            g = await users.touch_group(chat.id, chat.title)
            data["group"] = g
            text = event.text if isinstance(event, Message) else None
            if text and text.startswith("/") and not g.games_enabled and text.split()[0].split("@")[0].lower() not in GROUP_OK:
                return
        data["db_user"] = user
        return await handler(event, data)
