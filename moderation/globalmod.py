"""Global Actions - owner-level mutes and bans that follow a user into EVERY group the bot manages.

Owner commands (bot owner + ADMIN_IDS):  /gmute  /ungmute  /gmuted  /gban  /ungban  /gbanned
Dev commands (bot owner only):           /ungmuteall  /ungbanall            (both need the word `confirm`)

* gmute  - every message of that user is deleted, in every group where the bot may delete messages (the game never even sees it).
* gban   - banned in every group the bot knows (members it has seen / groups with settings); the groups are RECORDED, so /ungban lifts the
           ban exactly there. A globally banned user is also banned the moment they join or write in any other group.
* The bot owner, ADMIN_IDS, the bot itself and Telegram service accounts can never be targeted.
* The commands work in private chat too (use a numeric ID there) and are silently ignored for everybody else: another bot in the same group
  may own the same command names.
The in-memory sets are loaded from the database at start-up and kept in sync by every command, so the per-message check costs nothing."""
from __future__ import annotations

import asyncio
import logging
import re
import time

from aiogram import BaseMiddleware, Bot
from aiogram.filters import CommandObject
from aiogram.types import ChatMemberUpdated, Message

from config import get_settings
from . import actions, perms, store
from .base import command
from .perms import ModError, SERVICE_IDS, esc
from .util import mention

log = logging.getLogger("moderation.global")
GROUPS = ("group", "supergroup")
_mute: set[int] = set()
_ban: set[int] = set()
_loaded = {"ok": False}
_lock = asyncio.Lock()
_tried: dict[tuple[int, int], float] = {}
_busy = {"sweep": False}
_FAIL_PAUSE, _OK_PAUSE = 3600, 120


# ------------------------------------------------------------------------------------------------------------ who may do what
def is_owner(uid: int) -> bool:
    """Owner commands: the bot owner and ADMIN_IDS."""
    return bool(uid) and (uid == perms.owner_id() or uid in get_settings().admin_ids)


def is_dev(uid: int) -> bool:
    """Dev commands (clear everything): the bot owner only."""
    return bool(uid) and uid == perms.owner_id()


def protected_reason(uid: int, bot_id: int | None = None) -> str | None:
    if bot_id is not None and uid == bot_id:
        return "that's me 🙂"
    if uid == perms.owner_id():
        return "the bot owner is protected"
    if uid in get_settings().admin_ids:
        return "a bot admin is protected"
    if uid in SERVICE_IDS:
        return "a Telegram service account"
    return None


# ------------------------------------------------------------------------------------------------------------ state
async def load() -> None:
    async with _lock:
        rows = await store.gl_all()
        _mute.clear(); _ban.clear()
        for r in rows:
            (_mute if r["kind"] == "mute" else _ban).add(r["user_id"])
        _loaded["ok"] = True
        if rows:
            log.info("global actions loaded: %d muted, %d banned", len(_mute), len(_ban))


async def ensure_loaded() -> None:
    if not _loaded["ok"]:
        try:
            await load()
        except Exception:
            log.exception("could not load the global lists (will retry)")


def muted(uid: int) -> bool:
    return uid in _mute


def banned(uid: int) -> bool:
    return uid in _ban


# ------------------------------------------------------------------------------------------------------------ enforcement
async def enforce_ban(bot: Bot, chat_id: int, uid: int) -> bool:
    """Ban a globally banned user in this chat (rate-limited per chat+user so a failing chat is not hammered)."""
    now = time.monotonic()
    if _tried.get((chat_id, uid), 0) > now:
        return False
    if len(_tried) > 20000:
        for k in [k for k, t in _tried.items() if t < now]:
            _tried.pop(k, None)
    _tried[(chat_id, uid)] = now + _OK_PAUSE
    try:
        await actions.ban(bot, chat_id, uid, actor=bot.id, reason="global ban", source="global")
    except ModError:
        _tried[(chat_id, uid)] = now + _FAIL_PAUSE
        return False
    await store.gl_note_chat("ban", uid, chat_id)
    return True


async def handle_message(bot: Bot, m: Message) -> bool:
    """True = the message was removed / must not reach any other feature."""
    if m.chat.type not in GROUPS:
        return False
    await ensure_loaded()
    if not _mute and not _ban:
        return False
    for u in m.new_chat_members or []:
        if u.id in _ban and u.id != (m.from_user.id if m.from_user else 0):
            await enforce_ban(bot, m.chat.id, u.id)
    user = m.from_user
    if user is None or (m.sender_chat and m.sender_chat.id == m.chat.id) or user.is_bot:
        return False
    uid = user.id
    if protected_reason(uid, bot.id):
        return False
    if uid in _ban:
        await enforce_ban(bot, m.chat.id, uid)
    elif uid not in _mute:
        return False
    if await perms.bot_can(bot, m.chat.id, "delete"):
        return await actions.delete_message(bot, m.chat.id, m.message_id)
    return False


class GlobalGate(BaseMiddleware):
    """FIRST outer middleware of the dispatcher: a globally muted / banned user's message is dropped before any game or AI feature sees it."""
    async def __call__(self, handler, m: Message, data):
        try:
            if await handle_message(data["bot"], m):
                return None
        except Exception:
            log.exception("global gate error (ignored)")
        return await handler(m, data)


class GlobalMemberGate(BaseMiddleware):
    """A globally banned user who joins (or is added / approved) is banned at once - even if they never write a message."""
    async def __call__(self, handler, u: ChatMemberUpdated, data):
        try:
            if u.chat.type in GROUPS and u.new_chat_member.user.id in _ban:
                if str(getattr(u.new_chat_member.status, "value", u.new_chat_member.status)) in ("member", "restricted"):
                    if not protected_reason(u.new_chat_member.user.id, data["bot"].id):
                        await enforce_ban(data["bot"], u.chat.id, u.new_chat_member.user.id)
        except Exception:
            log.exception("global member gate error (ignored)")
        return await handler(u, data)


# ------------------------------------------------------------------------------------------------------------ command helpers
def _plain(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)


def _allowed(m: Message, dev: bool = False) -> bool:
    uid = m.from_user.id if m.from_user else 0
    return is_dev(uid) if dev else is_owner(uid)


async def _target(bot: Bot, m: Message, command: CommandObject) -> tuple[int, list[str], object | None]:
    args = (command.args or "").split()
    for a in args:                                           # @username: look in every group first (private chat has no group to search)
        if a.startswith("@") and len(a) > 2:
            uid = await store.find_username_anywhere(a)
            if uid:
                return uid, [x for x in args if x != a], None
    try:
        uid, rest, user = await perms.resolve_target(bot, m, args)
    except ModError:
        if any(a.startswith("@") for a in args):
            raise ModError("🔎 I haven't seen that @username in any group. Reply to one of their messages or use their numeric <b>user ID</b>.")
        raise
    if uid is None:
        raise ModError("🎯 Who? Reply to their message, or give a <b>numeric user ID</b> / <b>@username</b>.")
    why = protected_reason(uid, bot.id)
    if why:
        raise ModError(f"🛡 I won't do that - {why}.")
    return uid, rest, user


async def _who(uid: int, user=None) -> tuple[str, str | None]:
    if user is not None:
        return (getattr(user, "full_name", "") or str(uid))[:128], getattr(user, "username", None)
    name, username = await store.any_name(uid)
    return (name or str(uid)), username


def _line(i: int, r: dict) -> str:
    base = f"{i}. {mention(r['user_id'], r['name'] or str(r['user_id']))} (<code>{r['user_id']}</code>)"
    if r["reason"]:
        base += f" - {esc(r['reason'][:80])}"
    if r["kind"] == "ban":
        base += f" · {len(r['groups'])} groups"
    return base


async def _listing(m: Message, kind: str, title: str, empty: str) -> None:
    rows = [r for r in await store.gl_all() if r["kind"] == kind]
    if not rows:
        return await m.reply(empty)
    out, size = [f"{title} <b>({len(rows)})</b>"], 0
    for i, r in enumerate(rows, 1):
        ln = _line(i, r)
        if size + len(ln) > 3600:
            out.append(f"… and {len(rows) - i + 1} more")
            break
        out.append(ln); size += len(ln) + 1
    await m.reply("\n".join(out), disable_web_page_preview=True)


async def _sweep(bot: Bot, chats: list[int], op) -> tuple[int, int, int, dict[str, int]]:
    """Run op(chat_id) over chats, 4 at a time. -> (done, skipped, failed, why-counts). ModError starting with ℹ️ / 'isn't' = skipped."""
    sem, ok, skip, fail, why = asyncio.Semaphore(4), [0], [0], [0], {}

    async def one(c: int):
        async with sem:
            try:
                await op(c)
                ok[0] += 1
            except ModError as e:
                t = _plain(str(e))
                if t.startswith("ℹ️") or "isn't banned" in t or "not in this group" in t:
                    skip[0] += 1
                else:
                    fail[0] += 1; why[t[:70]] = why.get(t[:70], 0) + 1
            except Exception as e:
                fail[0] += 1; why[_plain(perms.explain(e))[:70]] = why.get(_plain(perms.explain(e))[:70], 0) + 1
            await asyncio.sleep(0.08)
    await asyncio.gather(*(one(c) for c in chats))
    return ok[0], skip[0], fail[0], why


def _why_text(why: dict[str, int]) -> str:
    top = sorted(why.items(), key=lambda kv: -kv[1])[:3]
    return ("\n<b>Not possible in some groups:</b>\n" + "\n".join(f"• {esc(k)}: {v}" for k, v in top)) if top else ""


# ------------------------------------------------------------------------------------------------------------ commands: owner
@command("gmute", cat="global", group_only=False, gate=False, shared=True, usage="/gmute <reply | ID | @username> [reason]",
         desc="Owner: globally mute a user - every message they send is deleted in every group I manage")
async def cmd_gmute(m: Message, command: CommandObject, bot: Bot):
    if not _allowed(m):
        return
    uid, rest, user = await _target(bot, m, command)
    name, username = await _who(uid, user)
    if not await store.gl_add("mute", uid, m.from_user.id, name, username, " ".join(rest)):
        return await m.reply(f"ℹ️ {mention(uid, name)} is already globally muted.")
    _mute.add(uid)
    await m.reply(f"🔇 <b>Globally muted</b> {mention(uid, name)} (<code>{uid}</code>)\nAll their messages are now deleted in every group where I can delete messages."
                  + (f"\n📝 {esc(' '.join(rest)[:200])}" if rest else ""), disable_web_page_preview=True)


@command("ungmute", cat="global", group_only=False, gate=False, shared=True, usage="/ungmute <reply | ID | @username>",
         desc="Owner: remove a user from the global mute list")
async def cmd_ungmute(m: Message, command: CommandObject, bot: Bot):
    if not _allowed(m):
        return
    args = (command.args or "").split()
    uid, _, user = await _resolve_any(bot, m, args)
    row = await store.gl_remove("mute", uid)
    _mute.discard(uid)
    if row is None:
        return await m.reply("ℹ️ That user is not globally muted.")
    await m.reply(f"🔊 <b>Global mute removed</b> for {mention(uid, row['name'] or str(uid))} (<code>{uid}</code>).", disable_web_page_preview=True)


async def _resolve_any(bot: Bot, m: Message, args: list[str]):
    """Like _target but WITHOUT the protection check (removing an entry must always work)."""
    for a in args:
        if a.startswith("@") and len(a) > 2:
            uid = await store.find_username_anywhere(a)
            if uid:
                return uid, [x for x in args if x != a], None
    try:
        uid, rest, user = await perms.resolve_target(bot, m, args)
    except ModError:
        raise ModError("🔎 I haven't seen that @username in any group. Reply to one of their messages or use their numeric <b>user ID</b>.")
    if uid is None:
        raise ModError("🎯 Who? Reply to their message, or give a <b>numeric user ID</b> / <b>@username</b>.")
    return uid, rest, user


@command("gmuted", cat="global", group_only=False, gate=False, shared=True, usage="/gmuted", desc="Owner: list all globally muted users")
async def cmd_gmuted(m: Message, command: CommandObject, bot: Bot):
    if _allowed(m):
        await _listing(m, "mute", "🔇 <b>Globally muted users</b>", "🔇 Nobody is globally muted.")


@command("gban", cat="global", group_only=False, gate=False, shared=True, usage="/gban <reply | ID | @username> [reason]",
         desc="Owner: globally ban a user across all groups I manage (also banned on joining or writing anywhere else)")
async def cmd_gban(m: Message, command: CommandObject, bot: Bot):
    if not _allowed(m):
        return
    uid, rest, user = await _target(bot, m, command)
    name, username = await _who(uid, user)
    reason = " ".join(rest)[:300]
    new = await store.gl_add("ban", uid, m.from_user.id, name, username, reason)
    _ban.add(uid)                                            # from now on every message / join is blocked, even while the sweep runs
    chats = await store.known_chats()
    head = f"🔨 <b>Globally banned</b> {mention(uid, name)} (<code>{uid}</code>)" if new else f"ℹ️ {mention(uid, name)} was already globally banned - applying it again."
    note = await m.reply(f"{head}\n⏳ Banning in <b>{len(chats)}</b> known groups…", disable_web_page_preview=True)

    async def op(c: int):
        await actions.ban(bot, c, uid, actor=m.from_user.id, reason=reason or "global ban", source="global")
        await store.gl_note_chat("ban", uid, c)
    ok, skip, fail, why = await _sweep(bot, chats, op)
    text = (f"{head}\n✅ Banned in <b>{ok}</b> of {len(chats)} groups" + (f" · ⚠️ could not in <b>{fail}</b>" if fail else "") + (f" · ⏭ {skip} skipped" if skip else "")
            + _why_text(why) + "\n<i>Groups I don't know yet are covered the moment they join or write there.</i>" + (f"\n📝 {esc(reason[:200])}" if reason else ""))
    try:
        await note.edit_text(text, disable_web_page_preview=True)
    except Exception:
        await m.reply(text, disable_web_page_preview=True)


@command("ungban", cat="global", group_only=False, gate=False, shared=True, usage="/ungban <reply | ID | @username>",
         desc="Owner: remove a global ban and unban the user in the groups where it was applied")
async def cmd_ungban(m: Message, command: CommandObject, bot: Bot):
    if not _allowed(m):
        return
    uid, _, _u = await _resolve_any(bot, m, (command.args or "").split())
    row = await store.gl_remove("ban", uid)
    _ban.discard(uid)
    if row is None:
        return await m.reply("ℹ️ That user is not globally banned.")
    who = mention(uid, row["name"] or str(uid))
    chats = row["groups"]
    note = await m.reply(f"♻️ <b>Global ban removed</b> for {who} (<code>{uid}</code>)\n⏳ Unbanning in <b>{len(chats)}</b> recorded groups…", disable_web_page_preview=True)

    async def op(c: int):
        await actions.unban(bot, c, uid, actor=m.from_user.id, reason="global ban removed", source="global")
    ok, skip, fail, why = await _sweep(bot, chats, op)
    text = (f"♻️ <b>Global ban removed</b> for {who} (<code>{uid}</code>)\n✅ Unbanned in <b>{ok}</b> of {len(chats)} recorded groups"
            + (f" · ⏭ {skip} already unbanned" if skip else "") + (f" · ⚠️ could not in <b>{fail}</b>" if fail else "") + _why_text(why))
    try:
        await note.edit_text(text, disable_web_page_preview=True)
    except Exception:
        await m.reply(text, disable_web_page_preview=True)


@command("gbanned", cat="global", group_only=False, gate=False, shared=True, usage="/gbanned", desc="Owner: list all globally banned users")
async def cmd_gbanned(m: Message, command: CommandObject, bot: Bot):
    if _allowed(m):
        await _listing(m, "ban", "🔨 <b>Globally banned users</b>", "🔨 Nobody is globally banned.")


# ------------------------------------------------------------------------------------------------------------ commands: dev
def _confirmed(command: CommandObject) -> bool:
    return (command.args or "").strip().lower() == "confirm"


@command("ungmuteall", cat="global", group_only=False, gate=False, shared=True, usage="/ungmuteall confirm",
         desc="Dev (bot owner): clear the whole global mute list - needs the word confirm")
async def cmd_ungmuteall(m: Message, command: CommandObject, bot: Bot):
    if not _allowed(m, dev=True):
        return
    if not _confirmed(command):
        return await m.reply(f"⚠️ This removes <b>all {len(_mute)}</b> globally muted users.\nSend <code>/ungmuteall confirm</code> to do it.")
    rows = await store.gl_clear("mute")
    _mute.clear()
    await m.reply(f"🧹 Global mute list cleared: <b>{len(rows)}</b> users are no longer muted.")


@command("ungbanall", cat="global", group_only=False, gate=False, shared=True, usage="/ungbanall confirm",
         desc="Dev (bot owner): clear the whole global ban list and unban everyone in their recorded groups - needs the word confirm")
async def cmd_ungbanall(m: Message, command: CommandObject, bot: Bot):
    if not _allowed(m, dev=True):
        return
    if not _confirmed(command):
        return await m.reply(f"⚠️ This removes <b>all {len(_ban)}</b> global bans and unbans those users in the groups where they were banned.\nSend <code>/ungbanall confirm</code> to do it.")
    if _busy["sweep"]:
        return await m.reply("⏳ Another global sweep is still running. Try again in a moment.")
    _busy["sweep"] = True
    try:
        rows = await store.gl_clear("ban")
        _ban.clear()
        note = await m.reply(f"⏳ Lifting <b>{len(rows)}</b> global bans…")
        done = skipped = failed = 0
        for r in rows:
            async def op(c: int, uid=r["user_id"]):
                await actions.unban(bot, c, uid, actor=m.from_user.id, reason="all global bans cleared", source="global")
            ok, skip, fail, _why = await _sweep(bot, r["groups"], op)
            done += ok; skipped += skip; failed += fail
        text = f"🧹 Global ban list cleared: <b>{len(rows)}</b> users · unbanned {done} times · ⏭ {skipped} already unbanned" + (f" · ⚠️ {failed} failed" if failed else "")
        try:
            await note.edit_text(text)
        except Exception:
            await m.reply(text)
    finally:
        _busy["sweep"] = False
