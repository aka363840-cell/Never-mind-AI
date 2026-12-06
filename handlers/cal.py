"""/cal calculator + auto-math in groups. Safe AST, no AI."""
from __future__ import annotations

import html
import logging

from aiogram import BaseMiddleware, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from utils import cal as cal_u

log = logging.getLogger(__name__)
router = Router()


@router.message(Command("cal", "calc", "calculate", "math"))
async def cal_cmd(m: Message, command: CommandObject):
    expr = (command.args or "").strip()
    if not expr and m.reply_to_message:
        expr = (m.reply_to_message.text or m.reply_to_message.caption or "").strip()
    if not expr:
        return await m.reply(
            "🧮 <b>Calculator</b> (no AI)\n"
            "<code>/cal 2+2</code> · <code>/cal (5*3)^2</code> · <code>/cal sqrt(16)</code>\n"
            "Ops: + − * / ^ % ( ) · funcs: sqrt sin cos tan log ln abs floor ceil fact · pi e\n"
            "In groups you can also just type <code>2+2</code>."
        )
    try:
        val = cal_u.calculate(expr)
        out = cal_u.format_result(val)
    except ZeroDivisionError:
        return await m.reply("❌ Division by zero.")
    except Exception as e:
        return await m.reply(f"❌ Couldn't calculate that.\n<code>{html.escape(str(e)[:120])}</code>")
    await m.reply(f"🧮 <code>{html.escape(expr[:120])}</code> = <b>{html.escape(out)}</b>")


class MathMiddleware(BaseMiddleware):
    """Groups only: pure math lines (2+2, sqrt(9)) get an answer. Never blocks."""

    async def __call__(self, handler, event, data):
        try:
            if (
                isinstance(event, Message)
                and event.chat.type in ("group", "supergroup")
                and event.from_user
                and not event.from_user.is_bot
            ):
                text = (event.text or "").strip()
                if text and not text.startswith("/") and cal_u.looks_like_math(text):
                    try:
                        val = cal_u.calculate(text)
                        out = cal_u.format_result(val)
                        await event.reply(f"🧮 <b>{html.escape(out)}</b>")
                    except Exception:
                        pass
        except Exception:
            log.exception("math middleware error")
        return await handler(event, data)
