"""6. Tidy-up and join requests: /cleancommand, /keepcommand (auto-delete used commands) and /request (join-request cards with Accept / Decline).

The automatic parts live in enforce.py (`clean_used_command`, `on_join_request`); this module only holds the commands that switch them on and the
buttons of the join-request card. Settings are stored per group in the database (`mod_settings`), so they survive restarts."""
from __future__ import annotations

from aiogram import Bot, F
from aiogram.filters import CommandObject
from aiogram.types import CallbackQuery, ChatJoinRequest, InlineKeyboardButton as B, InlineKeyboardMarkup, Message

from . import perms, store
from .base import command, prepare, reply, router
from .perms import ModError, tg
from .util import CLEAN_MODES, clip, edit_in_place, esc, mention

_MODE_TEXT = {"all": "every command (admins' and members')", "admin": "only admin / mod commands", "users": "only regular members' commands", "off": "nothing"}


# ------------------------------------------------------------------------------------------------------------ clean command
async def _require_full_admin(m: Message, command: CommandObject, bot: Bot):
    """Only 'full' admins may change this: the group owner, the bot owner, or an admin holding BOTH 'Change group info' and 'Delete messages'."""
    r = await prepare(m, command, bot, right="info", bot_right=None)
    await perms.require_actor(bot, r.chat_id, r.actor, "delete")
    return r


@command("cleancommand", cat="settings", usage="/cleancommand [all|admin|users]", desc="Auto-delete commands after they are used, to keep the group clean: all = every command · admin = only admin/mod commands · users = only members' commands. No argument shows the current mode. Only full admins; survives restarts")
async def cmd_cleancommand(m: Message, command: CommandObject, bot: Bot):
    arg = (command.args or "").strip().lower().split()
    if not arg:
        await perms.require_actor(bot, m.chat.id, m.from_user.id, None)
        st = await store.get_settings(m.chat.id)
        mode = st["cleancommand"]["mode"]
        return await reply(m, f"🧹 <b>Clean command</b>: {'🟢 ' + mode.upper() if mode != 'off' else '🔴 OFF'} - deleting {_MODE_TEXT.get(mode, 'nothing')}.\n"
                              "<code>/cleancommand all</code> · <code>/cleancommand admin</code> · <code>/cleancommand users</code> · <code>/keepcommand</code> to stop")
    mode = {"on": "all", "everyone": "all", "mods": "admin", "admins": "admin", "user": "users", "members": "users"}.get(arg[0], arg[0])
    if mode not in CLEAN_MODES or mode == "off":
        raise ModError("ℹ️ Usage: <code>/cleancommand all</code> · <code>/cleancommand admin</code> · <code>/cleancommand users</code>\nTo stop: <code>/keepcommand</code>")
    r = await _require_full_admin(m, command, bot)
    await perms.require_bot(bot, r.chat_id, "delete")
    await store.save_settings(r.chat_id, lambda s: s["cleancommand"].update(mode=mode))
    await store.log_action(r.chat_id, r.actor, None, "cleancommand", detail=mode)
    await reply(m, f"🧹 Clean command <b>ON</b>: I will delete {_MODE_TEXT[mode]} after they are used.")


@command("keepcommand", cat="settings", usage="/keepcommand", desc="Stop auto-deleting commands (turns /cleancommand off). Only full admins")
async def cmd_keepcommand(m: Message, command: CommandObject, bot: Bot):
    r = await _require_full_admin(m, command, bot)
    await store.save_settings(r.chat_id, lambda s: s["cleancommand"].update(mode="off"))
    await store.log_action(r.chat_id, r.actor, None, "keepcommand")
    await reply(m, "📌 Clean command <b>OFF</b>: commands stay in the chat.")


# ------------------------------------------------------------------------------------------------------------ join requests
def _jr_card(ev: ChatJoinRequest) -> str:
    """The 'rich table' card shown to the admins."""
    u = ev.from_user
    rows = [("👤 Name", mention(u.id, u.full_name)),
            ("🔗 Username", f"@{esc(u.username)}" if u.username else "—"),
            ("🆔 ID", f"<code>{u.id}</code>")]
    if u.language_code:
        rows.append(("🌐 Language", esc(u.language_code)))
    if getattr(u, "is_premium", None):
        rows.append(("💎 Premium", "yes"))
    bio = clip(getattr(ev, "bio", None), 140)
    if bio:
        rows.append(("📝 Bio", esc(bio)))
    link = getattr(ev, "invite_link", None)
    if link is not None and getattr(link, "name", None):
        rows.append(("🔗 Via link", esc(clip(link.name, 40))))
    when = getattr(ev, "date", None)
    if when is not None:
        try:
            rows.append(("🕒 Requested", when.strftime("%d %b %Y, %H:%M UTC")))
        except Exception:
            pass
    body = "\n".join(f"{k}: <b>{v}</b>" if k in ("👤 Name",) else f"{k}: {v}" for k, v in rows)
    return f"🔔 <b>New join request</b>\n╭────────────────╮\n{body}\n╰────────────────╯\n<i>Admins with the “Invite users” right can decide.</i>"


def _jr_kb(chat_id: int, uid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[B(text="✅ Accept", callback_data=f"mod:jr:a:{chat_id}:{uid}"),
                                                  B(text="❌ Decline", callback_data=f"mod:jr:d:{chat_id}:{uid}")]])


async def announce_join_request(bot: Bot, ev: ChatJoinRequest) -> bool:
    """Post the card in the group. Returns True if it was sent. Never raises (the caller also guards it)."""
    st = await store.get_settings(ev.chat.id)
    if not st["joinreq"]["on"]:
        return False
    try:
        await tg(bot.send_message, ev.chat.id, _jr_card(ev), reply_markup=_jr_kb(ev.chat.id, ev.from_user.id), disable_web_page_preview=True)
        return True
    except Exception:
        return False


@command("request", cat="settings", dot=True, usage="/request [enable|disable]  (also .request on|off)",
         desc="Join requests: announce every new request in the group as a card with Accept / Decline buttons. No argument shows the status. Needs: you admin with 'Invite users', me admin with 'Invite users', and the group's 'approve new members' switched on")
async def cmd_request(m: Message, command: CommandObject, bot: Bot):
    arg = (command.args or "").strip().lower().split()
    st = await store.get_settings(m.chat.id)
    if not arg:
        await perms.require_actor(bot, m.chat.id, m.from_user.id, None)
        bot_ok = await perms.bot_can(bot, m.chat.id, "invite")
        by_req = None
        try:
            by_req = getattr(await tg(bot.get_chat, m.chat.id), "join_by_request", None)
        except Exception:
            pass
        return await reply(m, f"🔔 <b>Join requests</b>: {'🟢 ON' if st['joinreq']['on'] else '🔴 OFF'}\n\n"
                              f"{'✅' if bot_ok else '❌'} I'm admin with <b>Invite users</b>\n"
                              f"{'✅' if by_req else '❔' if by_req is None else '❌'} Group has <b>approve new members</b> turned on"
                              f"{' (I could not check it)' if by_req is None else ''}\n\n"
                              "<code>/request enable</code> · <code>/request disable</code>")
    on = {"enable": True, "on": True, "yes": True, "disable": False, "off": False, "no": False}.get(arg[0])
    if on is None:
        raise ModError("ℹ️ Usage: <code>/request enable</code> · <code>/request disable</code> · <code>/request</code> (status)")
    r = await prepare(m, command, bot, right="invite", bot_right="invite" if on else None)
    await store.save_settings(r.chat_id, lambda s: s["joinreq"].update(on=on))
    await store.log_action(r.chat_id, r.actor, None, "request-on" if on else "request-off")
    await reply(m, "🔔 Join requests will now be announced here with <b>Accept / Decline</b> buttons.\n<i>Reminder: the group must have “approve new members” turned on.</i>" if on
                else "🔕 Join-request notifications are <b>OFF</b>.")


@router.callback_query(F.data.startswith("mod:jr:"))
async def jr_button(cb: CallbackQuery, bot: Bot):
    try:
        _, _, act, chat_s, uid_s = cb.data.split(":", 4)
        chat_id, uid = int(chat_s), int(uid_s)
    except ValueError:
        return await cb.answer()
    if cb.message is None or cb.message.chat.id != chat_id:
        return await cb.answer()
    await perms.require_actor(bot, chat_id, cb.from_user.id, "invite")               # raises a clear ModError (shown as an alert) for non-admins
    accept = act == "a"
    try:
        await tg(bot.approve_chat_join_request if accept else bot.decline_chat_join_request, chat_id, uid)
        outcome = "✅ Accepted" if accept else "❌ Declined"
    except Exception as e:
        msg = str(e).lower()
        if any(s in msg for s in ("hide_requester_missing", "user_already_participant", "already")):
            outcome = "ℹ️ Already handled"
        elif any(s in msg for s in ("not enough rights", "chat_admin_required", "rights")):
            raise ModError("🔒 I'm missing the admin right <b>Invite users via link</b>. Enable it for me, then tap again.")
        else:
            raise ModError(perms.explain(e))
    await store.log_action(chat_id, cb.from_user.id, uid, "joinreq-accept" if accept else "joinreq-decline")
    base_txt = (cb.message.html_text or "").split("\n<i>Admins")[0]
    await edit_in_place(cb.message, f"{base_txt}\n\n{outcome} by {mention(cb.from_user.id, cb.from_user.full_name)}", None)
    await cb.answer(outcome.split(" ", 1)[1] if " " in outcome else outcome)
