"""💬 Keyword filters: /filter <keyword> <reply> · /filter <keyword> (reply to any message/sticker/gif/file) · /filters · /stop <keyword> · /stopall.
Several replies can be separated by %%% (one is picked at random). Keywords with spaces go in quotes. Admin only; /stopall = group owner.
(/filter with a kind - word/phrase/link/domain - is still the moderation filter, see moderation/commands_security.py.)"""
from __future__ import annotations

import html
import logging
import re

from aiogram import BaseMiddleware, Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from moderation import perms
from services import rosefilters as store
from services.errors import GameError
from utils import rfilters as U

log = logging.getLogger(__name__)
router = Router()
GROUPS = {"group", "supergroup"}
KINDS = ("photo", "sticker", "animation", "video", "document", "audio", "voice", "video_note")
USAGE = ("💬 <b>Filters</b>\n<code>/filter hello Hi there!</code>\n<code>/filter \"good morning\" Rise and shine</code>\n"
         "Or reply to a message/sticker/gif/file with <code>/filter keyword</code>.\nSeparate several replies with <code>%%%</code> - one is picked at random.\n"
         "<i>Moderation filters (delete/warn/mute…): /filter phrase warn free money</i>")


def _after_command(m: Message) -> str:
    return re.sub(r"^/\w+(@\w+)?\s*", "", (m.html_text or m.text or "").strip(), count=1)


def _from_message(src: Message) -> dict | None:
    cap = src.html_text if (src.text or src.caption) else ""
    if src.text:
        return {"k": "text", "t": cap}
    for k in KINDS:
        v = getattr(src, k, None)
        if v:
            fid = v[-1].file_id if k == "photo" else v.file_id
            return {"k": k, "f": fid, "t": cap}
    return None


async def _admin(m: Message, bot: Bot):
    if m.chat.type not in GROUPS:
        raise GameError("💬 Filters work in groups.")
    try:
        await perms.require_actor(bot, m.chat.id, m.from_user.id if m.from_user else 0)
    except perms.ModError as e:
        raise GameError(str(e))


async def add_filter(m: Message, bot: Bot) -> None:
    """Called by /filter (directly, or from the moderation /filter when the first word is not a filter kind)."""
    try:
        await _admin(m, bot)
        kw, texts = U.parse_args(_after_command(m))
        if not kw:
            return await m.reply(USAGE)
        replies = [{"k": "text", "t": t} for t in texts]
        if not replies:
            src = m.reply_to_message
            one = _from_message(src) if src else None
            if not one:
                return await m.reply("💬 Add a reply text after the keyword, or reply to a message/sticker/gif with <code>/filter " + html.escape(kw) + "</code>.")
            replies = [one]
        existed = await store.add(m.chat.id, kw, replies)
    except GameError as e:
        return await m.reply(str(e))
    await m.reply(f"✅ Filter <b>{html.escape(kw)}</b> {'updated' if existed else 'saved'}" + (f" ({len(replies)} random replies)." if len(replies) > 1 else "."))


@router.message(Command("filter"))
async def filter_cmd(m: Message, bot: Bot):
    await add_filter(m, bot)


@router.message(Command("stop"))
async def stop_cmd(m: Message, command: CommandObject, bot: Bot):
    try:
        await _admin(m, bot)
        kw, _ = U.parse_args(command.args or "")
        if not kw:
            return await m.reply("Usage: <code>/stop keyword</code>")
        ok = await store.remove(m.chat.id, kw)
    except GameError as e:
        return await m.reply(str(e))
    await m.reply(f"🛑 Filter <b>{html.escape(kw)}</b> stopped." if ok else "ℹ️ No such filter. See /filters.")


@router.message(Command("stopall"))
async def stopall_cmd(m: Message, bot: Bot):
    if m.chat.type not in GROUPS:
        return await m.reply("💬 Filters work in groups.")
    if await perms.staff_role(bot, m.chat.id, m.from_user.id, fresh=True) not in ("owner", "creator"):
        return await m.reply("⛔ Only the group owner can remove every filter.")
    n = await store.clear(m.chat.id)
    await m.reply(f"🧹 Removed {n} filter{'s' if n != 1 else ''}." if n else "ℹ️ There are no filters here.")


async def listing(chat_id: int) -> str:
    kws = sorted(await store.load(chat_id))
    return "💬 <b>Reply filters</b> (" + str(len(kws)) + ")\n" + "\n".join(f"• <code>{html.escape(k)}</code>" for k in kws[:80]) if kws else ""


async def run(m: Message, bot: Bot) -> None:
    """Answers a keyword in a group."""
    text = m.text or m.caption or ""
    if m.chat.type not in GROUPS or text.startswith(("/", "!")):
        return
    data = await store.load(m.chat.id)
    if not data:
        return
    hit = U.matches(text, data)
    if not hit:
        return
    r = U.choose(data[max(hit, key=len)])
    try:
        if r["k"] == "text":
            await m.reply(r["t"] or "…")
        else:                                          # m.reply_sticker / reply_photo / reply_animation ... (replies to the trigger message)
            cap = {"caption": r["t"]} if r.get("t") and r["k"] not in ("sticker", "video_note") else {}
            await getattr(m, "reply_" + r["k"])(r["f"], **cap)
    except Exception:
        log.exception("filter reply failed in %s", m.chat.id)


class FilterMiddleware(BaseMiddleware):
    """Outer middleware: the core middleware drops group chatter that isn't addressed to the bot, so keyword filters
    have to look at the message BEFORE it. Never blocks or changes the message."""

    async def __call__(self, handler, event, data):
        if isinstance(event, Message) and (event.text or event.caption):
            try:
                await run(event, data["bot"])
            except Exception:
                log.exception("filter middleware error")
        return await handler(event, data)
