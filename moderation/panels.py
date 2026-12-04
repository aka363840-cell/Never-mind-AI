"""Interactive 'Rich Panels' (inline keyboards that edit ONE message in place):

  * /locktypes  - every lock type as a toggle button, 12 per page (3 pages for the 34 types)
  * /promote    - 3-page admin-rights selector (presets on every page, Promote / Cancel at the bottom)

Safety rules (same as the dashboard): viewing a panel proves nothing - the right to CHANGE something is re-checked live on EVERY tap,
by numeric user id, never trusted from the button. The promote panel can only be used by the admin who opened it.
"""
from __future__ import annotations

import secrets
import time

from aiogram import Bot, F
from aiogram.filters import CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardButton as B, InlineKeyboardMarkup, Message

from . import commands_admin, commands_msg, confirm, perms, store
from .base import command, router
from .defaults import LOCKS
from .perms import ModError, esc, status_of
from .util import edit_in_place

PAGE = 12                                              # lock buttons per page
LOCK_NAMES = list(LOCKS)                               # fixed order: the same on every render
LOCK_PAGES = -(-len(LOCK_NAMES) // PAGE)          # ceil division


def _b(text: str, data: str) -> B:
    return B(text=text, callback_data=data)


# ============================================================================================================ lock types panel
def lock_page_items(page: int) -> list[str]:
    page = max(0, min(LOCK_PAGES - 1, page))
    return LOCK_NAMES[page * PAGE:(page + 1) * PAGE]


def _lock_line(n: str, locks: dict) -> str:
    return f"{'🔒' if locks.get(n) else '▫️'} <code>{n}</code> - {esc(LOCKS[n][2])} <i>[{commands_msg.lock_mode(n)}]</i>"


def render_locks(page: int, chat_id: int, locks: dict, editable: bool = True) -> tuple[str, InlineKeyboardMarkup | None]:
    page = max(0, min(LOCK_PAGES - 1, page))
    names = lock_page_items(page)
    active = sum(1 for n in LOCK_NAMES if locks.get(n))
    lines = [f"🔐 <b>Lock types</b> - page {page + 1}/{LOCK_PAGES} · {len(LOCK_NAMES)} types · <b>{active}</b> active",
             "<i>native = Telegram enforces it · bot = I delete the message. Admins and approved members are never affected.</i>", ""]
    for n in names:
        lines.append(_lock_line(n, locks))
    if not editable:
        return "\n".join(lines), None
    lines.append("\n<i>Tap a type to lock / unlock it.</i>")
    c = chat_id
    rows = []
    for i in range(0, len(names), 2):
        rows.append([_b(f"{'🔒' if locks.get(n) else '🔓'} {n}", f"mod:lk:t:{n}:{page}:{c}") for n in names[i:i + 2]])
    nav = [_b("◀️ Prev", f"mod:lk:p:-:{page - 1}:{c}") if page > 0 else _b("·", f"mod:lk:n:-:{page}:{c}"),
           _b(f"{page + 1}/{LOCK_PAGES}", f"mod:lk:n:-:{page}:{c}"),
           _b("Next ▶️", f"mod:lk:p:-:{page + 1}:{c}") if page < LOCK_PAGES - 1 else _b("·", f"mod:lk:n:-:{page}:{c}")]
    rows.append(nav)
    rows.append([_b("🔓 Unlock all", f"mod:lk:u:-:{page}:{c}"), _b("✖️ Close", f"mod:lk:x:-:{page}:{c}")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@command("locktypes", cat="message", usage="/locktypes", desc="Interactive panel of all 34 lock types: tap to lock / unlock (admins). Everyone else sees the list", gate=False)
async def cmd_locktypes(m: Message, bot: Bot):
    st = await store.get_settings(m.chat.id)
    can_edit = False
    if m.from_user is not None and not (m.sender_chat and m.sender_chat.id == m.chat.id):
        try:
            await perms.require_actor(bot, m.chat.id, m.from_user.id, "info")
            can_edit = True
        except ModError:
            can_edit = False
    if can_edit:
        text, kb = render_locks(0, m.chat.id, st["locks"])
        return await m.reply(text, reply_markup=kb)
    # read-only for everybody else: one message with all types (about 3 KB)
    active = sum(1 for n in LOCK_NAMES if st["locks"].get(n))
    await m.reply(f"🔐 <b>Lock types</b> - {len(LOCK_NAMES)} types · <b>{active}</b> active\n<i>native = Telegram enforces it · bot = I delete the message</i>\n\n"
                  + "\n".join(_lock_line(n, st["locks"]) for n in LOCK_NAMES))


@router.callback_query(F.data.startswith("mod:lk:"))
async def lock_panel_cb(cb: CallbackQuery, bot: Bot):
    try:
        _, _, op, arg, page_s, cid = cb.data.split(":")
        chat_id, page = int(cid), int(page_s)
    except ValueError:
        return await cb.answer()
    msg = cb.message if isinstance(cb.message, Message) else None
    if msg is None or msg.chat.id != chat_id:
        return await cb.answer()
    if op == "n":
        return await cb.answer()
    actor = cb.from_user.id
    await perms.require_actor(bot, chat_id, actor, "info")             # live check on EVERY tap
    st = await store.get_settings(chat_id)
    if op == "x":
        try:
            await msg.delete()
        except Exception:
            await edit_in_place(msg, "🔐 Lock panel closed. <code>/locks</code> shows what is active.")
        return await cb.answer()
    if op == "p":
        text, kb = render_locks(page, chat_id, st["locks"])
        await edit_in_place(msg, text, kb)
        return await cb.answer()
    if op == "u":
        active = [k for k, v in st["locks"].items() if v and k in LOCKS]
        if not active:
            return await cb.answer("No locks are active.", show_alert=True)
        await confirm.request(msg, bot, "locks", {"names": active, "value": False}, title="Unlock EVERYTHING", issuer=cb.from_user,
                              lines=[f"Every active lock will be removed ({len(active)}): <b>{esc(', '.join(active))}</b>"],
                              warning="This changes what every member of the group can do.")
        return await cb.answer("Confirm below ⬇️")
    if op == "t":
        if arg not in LOCKS:
            return await cb.answer()
        value = not st["locks"].get(arg)
        if arg == "all":                                                   # 'all' silences the whole group: same YES/NO as /lock all
            await confirm.request(msg, bot, "locks", {"names": ["all"], "value": value}, title=("Lock EVERYTHING" if value else "Unlock EVERYTHING"),
                                  issuer=cb.from_user, lines=["Nobody except admins will be able to send anything." if value else "The 'all' lock will be removed."],
                                  warning="This changes what every member of the group can do.")
            return await cb.answer("Confirm below ⬇️")
        res = await commands_msg.apply_locks(bot, chat_id, [arg], value, actor)
        st = await store.get_settings(chat_id)
        text, kb = render_locks(page, chat_id, st["locks"])
        await edit_in_place(msg, text, kb)
        return await cb.answer(("🔒 " if value else "🔓 ") + arg)
    await cb.answer()


# ============================================================================================================ promote rights panel
PP_TTL = 900
PP_PAGES = (
    ("🛡 Moderation", ("can_delete_messages", "can_restrict_members", "can_pin_messages")),
    ("👥 Group", ("can_change_info", "can_invite_users", "can_manage_topics")),
    ("⚙️ Advanced", ("can_manage_video_chats", "can_manage_chat", "can_promote_members")),
)
PP_FIELDS = [f for _, fs in PP_PAGES for f in fs]
assert sorted(PP_FIELDS) == sorted(commands_admin.RIGHTS), "every Telegram admin right must be on exactly one panel page"
_pp: dict[str, dict] = {}


def _pp_gc() -> None:
    now = time.monotonic()
    for k in [k for k, v in _pp.items() if now - v["t"] > PP_TTL]:
        _pp.pop(k, None)
    while len(_pp) > 300:                                                  # hard cap: drop the oldest
        _pp.pop(min(_pp, key=lambda k: _pp[k]["t"]), None)


def _grantable(me) -> set[str]:
    return set(commands_admin.RIGHTS) if status_of(me) == "creator" else {f for f in commands_admin.RIGHTS if getattr(me, f, False)}


def render_promote(token: str, s: dict) -> tuple[str, InlineKeyboardMarkup]:
    page = s["page"]
    title, fields = PP_PAGES[page]
    sel, can = s["rights"], s["can"]
    chosen = [commands_admin.RIGHTS[f] for f in PP_FIELDS if f in sel]
    text = (f"👮 <b>Promote</b> {esc(s['name'])}" + (" <i>(already an admin: rights will be replaced)</i>" if s["was_admin"] else "") + f"\n"
            f"Page {page + 1}/{len(PP_PAGES)} - <b>{title}</b>\n"
            + (f"🏷 Title: <b>{esc(s['title'])}</b>\n" if s["title"] else "")
            + f"🔑 Selected ({len(chosen)}): {esc(', '.join(chosen)) if chosen else 'none'}\n"
            + ("🔒 = a right I don't hold myself, so I can't give it.\n" if any(f not in can for f in fields) else "")
            + "<i>Tap a right to switch it. Presets set everything at once. Nothing happens until you press Promote.</i>")
    rows = []
    for f in fields:
        mark = "🔒" if f not in can else "✅" if f in sel else "▫️"
        rows.append([_b(f"{mark} {commands_admin.RIGHTS[f]}", f"mod:pp:{token}:t:{PP_FIELDS.index(f)}")])
    rows.append([_b("Basic", f"mod:pp:{token}:s:basic"), _b("Mod", f"mod:pp:{token}:s:mod"), _b("Full", f"mod:pp:{token}:s:full"), _b("None", f"mod:pp:{token}:s:none")])
    rows.append([_b("◀️ Prev", f"mod:pp:{token}:g:{page - 1}") if page > 0 else _b("·", f"mod:pp:{token}:n:0"),
                 _b(f"{page + 1}/{len(PP_PAGES)}", f"mod:pp:{token}:n:0"),
                 _b("Next ▶️", f"mod:pp:{token}:g:{page + 1}") if page < len(PP_PAGES) - 1 else _b("·", f"mod:pp:{token}:n:0")])
    rows.append([_b("✅ Promote", f"mod:pp:{token}:ok:0"), _b("❌ Cancel", f"mod:pp:{token}:x:0")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def open_promote(m: Message, bot: Bot, r, title: str, was_admin: bool) -> None:
    """Called by /promote when no preset was typed. `r` is the prepared request (target already validated)."""
    me = await perms.bot_member(bot, r.chat_id, force=True)
    can = _grantable(me)
    start = {f for f in commands_admin.PRESETS["basic"] if f in can}
    _pp_gc()
    token = secrets.token_urlsafe(6)
    s = {"t": time.monotonic(), "chat": r.chat_id, "issuer": r.actor, "uid": r.target, "name": await perms.label(bot, r.chat_id, r.target, r.user),
         "title": title, "rights": start, "can": can, "page": 0, "was_admin": was_admin}
    _pp[token] = s
    text, kb = render_promote(token, s)
    await m.reply(text, reply_markup=kb, disable_web_page_preview=True)


@router.callback_query(F.data.startswith("mod:pp:"))
async def promote_panel_cb(cb: CallbackQuery, bot: Bot):
    try:
        _, _, token, op, arg = cb.data.split(":")
    except ValueError:
        return await cb.answer()
    s = _pp.get(token)
    msg = cb.message if isinstance(cb.message, Message) else None
    if s is None or msg is None:
        return await cb.answer("This panel expired - run /promote again.", show_alert=True)
    if cb.from_user.id != s["issuer"]:
        return await cb.answer("⛔ Only the admin who ran /promote can use this panel.", show_alert=True)
    if msg.chat.id != s["chat"] or time.monotonic() - s["t"] > PP_TTL:
        _pp.pop(token, None)
        return await cb.answer("This panel expired - run /promote again.", show_alert=True)
    if op == "n":
        return await cb.answer()
    if op == "x":
        _pp.pop(token, None)
        await edit_in_place(msg, "❌ <b>Cancelled.</b> Nobody was promoted.")
        return await cb.answer("Cancelled")
    if op == "g":
        s["page"] = max(0, min(len(PP_PAGES) - 1, int(arg)))
    elif op == "t":
        f = PP_FIELDS[int(arg)] if arg.isdigit() and int(arg) < len(PP_FIELDS) else None
        if f is None:
            return await cb.answer()
        if f not in s["can"]:
            return await cb.answer("🔒 I don't hold this right myself, so I can't give it to anyone.", show_alert=True)
        s["rights"] ^= {f}
    elif op == "s":
        pre = commands_admin.PRESETS.get(arg)
        if pre is None:
            return await cb.answer()
        s["rights"] = {f for f in pre if f in s["can"]}
    elif op == "ok":
        if not s["rights"]:
            return await cb.answer("Select at least one right first (an admin with no rights would just be a demotion).", show_alert=True)
        await perms.require_actor(bot, s["chat"], s["issuer"], "promote")      # the issuer must STILL hold 'Add new admins'
        rights = [f for f in PP_FIELDS if f in s["rights"]]
        _pp.pop(token, None)
        try:
            res = await commands_admin.do_promote(bot, s["chat"], s["issuer"], s["uid"], rights, s["title"])
        except ModError as e:
            await edit_in_place(msg, f"❌ <b>Not promoted.</b>\n{e}")
            return await cb.answer("Failed", show_alert=True)
        await edit_in_place(msg, res)
        return await cb.answer("Done ✔")
    else:
        return await cb.answer()
    s["t"] = time.monotonic()
    text, kb = render_promote(token, s)
    await edit_in_place(msg, text, kb)
    await cb.answer()
