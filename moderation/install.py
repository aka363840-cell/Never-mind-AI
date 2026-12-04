"""Wires the moderation module into the Dispatcher. The only entry point the bot calls."""
from __future__ import annotations

import logging

from aiogram import F

log = logging.getLogger("moderation")


def _first(manager, mw) -> None:
    """Put `mw` at the very front of an observer's outer-middleware chain (the game's middlewares were registered before moderation)."""
    chain = getattr(manager, "_middlewares", None)
    if isinstance(chain, list):
        chain.insert(0, mw)
    else:
        manager.register(mw)


def install(dp):
    """-> (head_router, tail_router). The caller must include head_router BEFORE the game routers and tail_router just before the AI chat router."""
    from . import (base, commands_admin, commands_bulk, commands_member, commands_misc, commands_msg, commands_security,  # noqa: F401  (import = register)
                   commands_settings, commands_clean, confirm, dashboard, enforce, globalmod, guard, logchannel, nightmode,   # noqa: F401
                   nsfwguard, panels, sweep, wordshield)
    base.set_dispatcher(dp)
    _first(dp.message.outer_middleware, globalmod.GlobalGate())        # globally muted / banned users never reach any other feature
    dp.message.outer_middleware(enforce.MessageEnforcer())
    _first(dp.edited_message.outer_middleware, globalmod.GlobalGate())
    dp.edited_message.outer_middleware(enforce.EditEnforcer())
    dp.chat_member.outer_middleware(globalmod.GlobalMemberGate())
    dp.chat_member.outer_middleware(enforce.MemberWatcher())
    dp.chat_join_request.outer_middleware(enforce.JoinRequestWatcher())
    dp.my_chat_member.outer_middleware(enforce.MemberWatcher())
    base.router.callback_query.register(confirm.handle_callback, F.data.startswith("mod:cf:"))
    # commands that only make sense in a group: answer politely in private chats (names the game also uses are left to the game)
    from aiogram.filters import Command
    own = sorted(n for n, i in base.COMMANDS.items() if not i["shared"])
    async def _private_notice(m):
        await m.reply("🛡 This is a group-moderation command - use it inside your group. <code>/modhelp</code> lists them all.")
    base.router.message.register(_private_notice, Command(*own, prefix="/!"), F.chat.type == "private")
    log.info("moderation installed: %d commands", len(base.COMMANDS))
    return base.router, base.tail_router
