"""Log Channel - automatically log a group's moderation & activity to a linked channel.

Set-up (exactly the flow the help page promises):
  1. Add the bot to the log channel as an admin with the right to post.
  2. Run /setlog (or .setlog) IN THE CHANNEL  -> the bot answers there with a link message.
  3. The GROUP OWNER forwards that answer to the group that should be logged -> the group is linked.
Commands: /setlog (channel) · /unsetlog (group owner) · /logchannel (group admins).
Only the group owner (or the bot owner) can link / unlink. Everything that goes through store.log_action (bans, mutes, kicks, warns, locks,
filters, protections, global actions ...) is mirrored; joins and leaves are added from enforce.py. Sending is queued and rate-limited, and a
broken channel never breaks the moderation action itself (one warning per 6 h goes to the group instead)."""
from __future__ import annotations

import asyncio
import logging
import time

from aiogram import Bot, F
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from . import defaults, perms, store
from .base import GROUP, command, prepare, reply, router
from .perms import ModError, esc, explain, tg
from .util import fmt_duration, mention

log = logging.getLogger("moderation.logchannel")

MARK = "LOG-LINK"                      # appears in the bot's channel message: lets the group side recognise it cheaply
TOKEN_TTL = 24 * 3600
NOISY = ("auto-slowmode", "auto-lock-", "auto-nightmode")        # one line per deleted message would drown the channel
TITLES = {
    "ban": ("🔨", "Banned"), "tban": ("🔨", "Temporarily banned"), "unban": ("♻️", "Unbanned"), "kick": ("👢", "Kicked"),
    "mute": ("🔇", "Muted"), "tmute": ("🔇", "Temporarily muted"), "unmute": ("🔊", "Unmuted"), "warn": ("⚠️", "Warned"),
    "unwarn": ("✅", "Warning removed"), "restrict": ("🚧", "Restricted"), "unrestrict": ("🔓", "Restrictions lifted"),
    "raid": ("🚨", "Raid detected"), "suspicious": ("🕵️", "Suspicious activity"), "join": ("📥", "Joined"), "leave": ("📤", "Left"),
    "nightmode-on": ("🌙", "Night mode ON"), "nightmode-off": ("☀️", "Night mode OFF"), "logchannel-set": ("📋", "Log channel linked"),
}
_bot: dict = {"bot": None}
_queue: asyncio.Queue | None = None
_worker: asyncio.Task | None = None
_tasks: set[asyncio.Task] = set()
_titles: dict[int, tuple[float, str]] = {}
_warned: dict[int, float] = {}


# ------------------------------------------------------------------------------------------------------------ pure helpers
def ist_stamp(ts: float | None = None) -> str:
    ts = time.time() if ts is None else ts
    return time.strftime("%d %b %Y, %I:%M %p", time.gmtime(int(ts) + defaults.IST_OFFSET)) + " IST"


def is_noisy(action: str) -> bool:
    return action.startswith(NOISY)


def title_of(action: str) -> tuple[str, str]:
    if action in TITLES:
        return TITLES[action]
    if action.startswith("auto-"):
        return "🛡", "Auto-protection: " + action[5:].replace("-", " ")
    if action.startswith("bulk-"):
        return "📦", "Bulk action: " + action[5:].replace("-", " ")
    return "📝", action.replace("-", " ").capitalize()


def format_entry(action: str, group: str, chat_id: int, actor: str, target: str, reason: str, duration: int | None, result: str, detail: str,
                 source: str, ts: float | None = None) -> str:
    emoji, title = title_of(action)
    lines = [f"{emoji} <b>{esc(title)}</b>", f"👥 Group: <b>{esc(group)}</b> (<code>{chat_id}</code>)"]
    if actor:
        lines.append(f"👮 By: {actor}")
    if target:
        lines.append(f"🎯 User: {target}")
    if duration:
        lines.append(f"⏱ Duration: {fmt_duration(duration)}")
    if reason:
        lines.append(f"📝 Reason: {esc(reason[:200])}")
    if result != "ok":
        lines.append(f"❌ {esc(result)}" + (f": {esc(detail[:150])}" if detail else ""))
    elif detail and action.startswith("bulk-"):
        lines.append(f"ℹ️ {esc(detail[:150])}")
    if source in ("auto", "global", "scheduler", "telegram"):
        lines.append(f"⚙️ Source: {source}")
    lines.append(f"🕒 {ist_stamp(ts)}")
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------------------ sending (queued)
def _later(coro) -> None:
    t = asyncio.create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


async def _run_worker(bot: Bot) -> None:
    assert _queue is not None
    while True:
        channel, text, chat_id = await _queue.get()
        try:
            await tg(bot.send_message, channel, text, disable_web_page_preview=True)
        except Exception as e:
            await _channel_broken(bot, chat_id, channel, e)
        await asyncio.sleep(0.4)            # channels tolerate ~1 post per second: stay well inside


async def _channel_broken(bot: Bot, chat_id: int, channel: int, e: BaseException) -> None:
    log.warning("log channel %s unreachable for group %s: %s", channel, chat_id, e)
    now = time.monotonic()
    if now - _warned.get(chat_id, -1e9) < 6 * 3600:
        return
    _warned[chat_id] = now
    try:
        await bot.send_message(chat_id, "⚠️ I can't post to this group's <b>log channel</b> any more (I may have been removed, or lost the post right).\n"
                                        "Fix it in the channel, or unlink it with <code>/unsetlog</code> (group owner).")
    except Exception:
        pass


def enqueue(channel: int, text: str, chat_id: int) -> None:
    if _queue is None:
        return
    try:
        _queue.put_nowait((channel, text, chat_id))
    except asyncio.QueueFull:
        log.warning("log channel queue is full - dropping an entry")


async def _title(bot: Bot, chat_id: int) -> str:
    hit = _titles.get(chat_id)
    if hit and time.monotonic() - hit[0] < 3600:
        return hit[1]
    try:
        t = (await bot.get_chat(chat_id)).title or str(chat_id)
    except Exception:
        t = hit[1] if hit else str(chat_id)
    _titles[chat_id] = (time.monotonic(), t)
    return t


async def _who(bot: Bot, chat_id: int, uid: int | None) -> str:
    if not uid:
        return ""
    if uid == bot.id:
        return "🤖 Bot"
    row = await store.member_row(chat_id, uid)
    return mention(uid, row.name if row and row.name else str(uid)) + f" (<code>{uid}</code>)"


async def _send_entry(chat_id, actor, target, action, reason, duration, result, detail, source) -> None:
    bot = _bot["bot"]
    st = await store.get_settings(chat_id)
    channel = st.get("logchannel") or 0
    if not channel or bot is None:
        return
    text = format_entry(action, await _title(bot, chat_id), chat_id, (await _who(bot, chat_id, actor) if actor else ("" if source == "activity" else "⚙️ System")),
                        await _who(bot, chat_id, target), reason, duration, result, detail, source)
    enqueue(channel, text, chat_id)


def mirror(chat_id, actor, target, action, reason, duration, result, detail, source) -> None:
    """store.log_action hook (sync, instant): decides whether this entry goes to the channel, the sending happens in a task."""
    if _bot["bot"] is None or is_noisy(action):
        return
    cached = store.peek_settings(chat_id)
    if cached is not None and not cached.get("logchannel"):
        return
    _later(_send_entry(chat_id, actor, target, action, reason, duration, result, detail, source))


def event(chat_id: int, kind: str, user, by=None) -> None:
    """Activity lines that are not moderation actions (join / leave)."""
    if _bot["bot"] is None:
        return
    cached = store.peek_settings(chat_id)
    if cached is not None and not cached.get("logchannel"):
        return
    uid = getattr(user, "id", None)
    if not uid or getattr(user, "is_bot", False) and kind == "leave":
        return
    by_id = getattr(by, "id", None)
    _later(_send_entry(chat_id, by_id if by_id and by_id != uid else 0, uid, kind, "", None, "ok", "", "activity"))


def bind(bot: Bot) -> None:
    """Called once from the scheduler: gives this module the bot, starts the sender and hooks store.log_action."""
    global _queue, _worker
    _bot["bot"] = bot
    if _queue is None:
        _queue = asyncio.Queue(maxsize=1000)
        _worker = asyncio.create_task(_run_worker(bot))
    store.set_mirror(mirror)


# ------------------------------------------------------------------------------------------------------------ step 2: /setlog in the channel
async def on_setlog_channel(m: Message, bot: Bot):
    try:
        sent = await m.reply(f"📋 <b>Log channel ready</b> <code>{MARK}</code>\n\n"
                             f"Channel: <b>{esc(m.chat.title or '')}</b> (<code>{m.chat.id}</code>)\n\n"
                             "👉 Now <b>forward this message</b> to the group you want to log. Only that group's <b>owner</b> can do it.\n"
                             "<i>This link stays valid for 24 hours.</i>")
        await store.meta_set(f"ls:{m.chat.id}:{sent.message_id}", str(int(time.time())))
    except Exception:
        log.warning("could not answer /setlog in channel %s", m.chat.id, exc_info=True)


router.channel_post.register(on_setlog_channel, Command("setlog", prefix="/!."))


# ------------------------------------------------------------------------------------------------------------ step 3: the owner forwards it to the group
@router.message(GROUP, F.forward_origin.type == "channel")
async def on_forward(m: Message, bot: Bot):
    if MARK not in (m.text or ""):
        return UNHANDLED                                    # an ordinary forwarded post: not ours
    fo = m.forward_origin
    ch, mid = fo.chat.id, fo.message_id
    stamp = await store.meta_get(f"ls:{ch}:{mid}")
    if stamp is None:
        return UNHANDLED
    if m.from_user is None:
        return
    uid = m.from_user.id
    if time.time() - int(stamp or 0) > TOKEN_TTL:
        await store.meta_del(f"ls:{ch}:{mid}")
        raise ModError("⌛ That link expired. Run <code>/setlog</code> in the channel again and forward the new message.")
    role = await perms.staff_role(bot, m.chat.id, uid, fresh=True)
    if role not in ("owner", "creator"):
        raise ModError("⛔ Only the <b>group owner</b> can link a log channel.")
    if role != "owner":
        cm = await perms.get_member(bot, ch, uid)
        if perms.status_of(cm) not in ("creator", "administrator"):
            raise ModError("⛔ You must be an admin of that channel too.")
    try:
        await tg(bot.send_message, ch, f"✅ <b>Linked.</b> Moderation & activity of <b>{esc(m.chat.title or '')}</b> (<code>{m.chat.id}</code>) will be logged here.")
    except Exception as e:
        raise ModError("🔒 I can't post in that channel. Make me an admin there with the <b>Post messages</b> right, then forward the link again.\n" + explain(e))
    await store.save_settings(m.chat.id, lambda s: s.update(logchannel=ch))
    await store.meta_del(f"ls:{ch}:{mid}")
    await store.log_action(m.chat.id, uid, None, "logchannel-set", reason=str(ch))
    await reply(m, f"✅ <b>Log channel linked:</b> {esc(fo.chat.title or str(ch))}\nI will now log this group's moderation & activity there. Remove it any time with <code>/unsetlog</code>.")


# ------------------------------------------------------------------------------------------------------------ commands in the group
@command("setlog", cat="report", prefix="/!.", usage="/setlog  (or .setlog) - run it in your LOG CHANNEL",
         desc="Log channel set-up: 1) add me to the channel as admin with post rights  2) run /setlog there  3) the group owner forwards my reply to the group")
async def cmd_setlog(m: Message, command: CommandObject, bot: Bot):
    await reply(m, "📋 <b>Log channel set-up</b>\n1. Add me to your log channel as <b>admin</b> (with post rights)\n2. Run <code>/setlog</code> (or <code>.setlog</code>) <b>in the channel</b>\n"
                   "3. <b>Forward my reply</b> there to this group (group owner only)\n\nOther commands: <code>/logchannel</code> · <code>/unsetlog</code>")


async def _owner_only(m: Message, bot: Bot) -> None:
    role = await perms.staff_role(bot, m.chat.id, m.from_user.id, fresh=True) if m.from_user else "none"
    if role not in ("owner", "creator"):
        raise ModError("🔒 Only the <b>group owner</b> can link or unlink the log channel.")


@command("unsetlog", cat="report", usage="/unsetlog", desc="Remove the log-channel link of this group (group owner only)")
async def cmd_unsetlog(m: Message, command: CommandObject, bot: Bot):
    await _owner_only(m, bot)
    st = await store.get_settings(m.chat.id)
    ch = st.get("logchannel") or 0
    if not ch:
        raise ModError("ℹ️ No log channel is linked to this group.")
    await store.save_settings(m.chat.id, lambda s: s.update(logchannel=0))
    await store.log_action(m.chat.id, m.from_user.id, None, "logchannel-unset", reason=str(ch))
    try:
        await bot.send_message(ch, f"🔌 <b>Unlinked.</b> <b>{esc(m.chat.title or '')}</b> (<code>{m.chat.id}</code>) is no longer logged here.")
    except Exception:
        pass
    await reply(m, "✅ Log channel unlinked. Nothing is logged any more.")


@command("logchannel", cat="report", usage="/logchannel", desc="Show the log channel linked to this group")
async def cmd_logchannel(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right=None, bot_right=None, need_actor_admin=True)
    ch = r.st.get("logchannel") or 0
    if not ch:
        return await reply(m, "📋 No log channel is linked yet. Run <code>/setlog</code> for the steps.")
    try:
        title = (await bot.get_chat(ch)).title or str(ch)
        note = ""
    except Exception:
        title, note = str(ch), "\n⚠️ I can't reach it right now (removed or no rights?)."
    await reply(m, f"📋 <b>Log channel:</b> {esc(title)} (<code>{ch}</code>){note}")
