"""/app - launcher for Ella Gaming, the separate free HTML5 games Mini App.

This bot is ONLY the launcher: nothing here reads or writes the bot's economy, XP, wallet or database. The Mini App has its
own server and database (see ella_gaming/). The only thing the two share is the bot token, which Telegram uses to sign the
Mini App login.

Two ways in, both open the same URL (ELLA_GAMING_URL):
  * /app                        -> a message with an "Open Ella Gaming" Mini App button
  * the "🎮 Ella Gaming" button on the 🕹 Games hub (reachable from /start)  -> the same button, edited in place
The BotFather "Main Mini App" / menu button (see ella_gaming/README.md) opens the same URL too.

Telegram only allows Mini App ("web_app") inline buttons in PRIVATE chats. In groups the button becomes a normal link:
ELLA_GAMING_LINK (e.g. https://t.me/YourBot/play, a BotFather direct link) if set, otherwise a link to the bot's DM.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
from urllib.parse import urlparse

import aiohttp

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, CallbackQuery, FSInputFile, InlineKeyboardButton as B, InlineKeyboardMarkup, Message, WebAppInfo

from keyboards.menus import kb
from utils.telegram import safe_answer, safe_edit

router = Router()
log = logging.getLogger(__name__)

TITLE = "🎮 <b>𝑬𝒍𝒍𝒂 𝑷𝒍𝒂𝒚 ✦ 𝑳𝒊𝒔𝒕𝒆𝒏 ✦ 𝑻𝒐𝒈𝒆𝒕𝒉𝒆𝒓</b>\n<i>Games, music and your people, one tap away.</i>\n\n♡ Hundreds of free games + UNO, Ludo, Chess\n♡ 🎧 Songs, playlists, albums and synced lyrics\n♡ 🎶 Music rooms: same song, same second, with live chat\n♡ Your favourites, saved"
NOT_READY = "🎮 <b>Ella Gaming</b> isn't switched on yet. The owner needs to set <code>ELLA_GAMING_URL</code>."


def app_url() -> str:
    """The https URL the Mini App is served from, or '' when it is not configured / not a valid https URL."""
    url = os.getenv("ELLA_GAMING_URL", "").strip()
    p = urlparse(url)
    return url if p.scheme == "https" and p.netloc else ""


def direct_link() -> str:
    link = os.getenv("ELLA_GAMING_LINK", "").strip()
    p = urlparse(link)
    return link if p.scheme == "https" and p.netloc in ("t.me", "telegram.me") else ""


def launch_markup(private: bool, bot_username: str = "", back_row: list[B] | None = None) -> InlineKeyboardMarkup | None:
    """The button that opens Ella Gaming. None when the app is not configured."""
    url = app_url()
    if not url:
        return None
    if private:
        row = [B(text="🎮 Open Ella Gaming", web_app=WebAppInfo(url=url))]
    else:
        link = direct_link() or (f"https://t.me/{bot_username}" if bot_username else "")
        if not link:
            return None
        row = [B(text="🎮 Open Ella Gaming", url=link)]
    rows = [row]
    if back_row:
        rows.append(back_row)
    return kb(rows)


def page_text(private: bool) -> str:
    return TITLE if private else TITLE + "\n\n<i>✦ Opens in our private chat, tap below to play or listen.</i>"


@router.message(Command("app"))
async def app_cmd(m: Message):
    private = m.chat.type == "private"
    username = (await m.bot.me()).username or "" if not private else ""
    markup = launch_markup(private, username)
    if markup is None:
        await m.reply(NOT_READY)
        return
    await m.reply(page_text(private), reply_markup=markup)


def bedroom_link(chat_id: int, bot_username: str = "") -> str:
    """Link that opens the group's Music room inside the Mini App (a url button: web_app buttons are not allowed in groups)."""
    base = direct_link() or (f"https://t.me/{bot_username}" if bot_username else "")
    return f"{base}?startapp=br_G{abs(chat_id)}" if base else ""


@router.message(Command("musicroom", "bedroom"))
async def bedroom_cmd(m: Message):
    if m.chat.type == "private":
        url = app_url()
        if not url:
            await m.reply(NOT_READY)
            return
        await m.reply("🎶 <b>Music room</b>\nListen to music together with friends. Open the app, go to <b>Listen → Listen together</b> and create a room, "
                      "or send /musicroom in a group to open that group's room.", reply_markup=kb([[B(text="🎮 Open Ella", web_app=WebAppInfo(url=url))]]))
        return
    if not app_url():
        await m.reply(NOT_READY)
        return
    link = bedroom_link(m.chat.id, (await m.bot.me()).username or "")
    if not link:
        await m.reply("🎶 Music room needs <code>ELLA_GAMING_LINK</code> to be set by the owner.")
        return
    caption = "💎 <b>Music room</b>\n<i>Same song. Same second.</i>\n\n👑 Quiet right now\n<i>Be the first one in and press play.</i>"
    markup = kb([[B(text="🎧 Join the room", url=link, style="primary")]])
    try:
        sent = await m.reply_photo(FSInputFile(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "musicroom.jpg")),
                                   caption=caption, reply_markup=markup)
    except Exception:  # noqa: BLE001
        sent = await m.reply(caption, reply_markup=markup)
        return
    # the Mini App server keeps this card's caption up to date: who is listening, what is playing
    try:
        key = hmac.new(m.bot.token.encode(), b"bedroom-bot", hashlib.sha256).hexdigest()
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
            await s.post(app_url().rstrip("/") + "/api/bedroom/bot/card", json={"chat_id": m.chat.id, "message_id": sent.message_id, "link": link}, headers={"X-Ella-Key": key})
    except Exception:  # noqa: BLE001
        log.warning("music room card could not be registered", exc_info=True)


def _bot_key(bot) -> dict[str, str]:
    return {"X-Ella-Key": hmac.new(bot.token.encode(), b"bedroom-bot", hashlib.sha256).hexdigest()}


@router.message(Command("musicbackup"))
async def music_backup(m: Message):
    """Send the player's liked songs and playlists as a JSON file (private chats only: it is their personal library)."""
    if m.chat.type != "private":
        await m.reply("🎶 Send /musicbackup in my DM: it is your personal library.")
        return
    if not app_url() or m.from_user is None:
        await m.reply(NOT_READY)
        return
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
            async with s.get(app_url().rstrip("/") + f"/api/music/library/bot/backup?uid={m.from_user.id}", headers=_bot_key(m.bot)) as r:
                if r.status != 200:
                    raise RuntimeError(f"status {r.status}")
                data = await r.read()
    except Exception:  # noqa: BLE001
        log.warning("music backup failed", exc_info=True)
        await m.reply("😕 Couldn't reach the music app right now. Try again in a moment.")
        return
    await m.reply_document(BufferedInputFile(data, filename="ella-music-backup.json"),
                           caption="🎶 <b>Your music backup</b>\nLiked songs and playlists.\nReply to this file with /musicrestore to load it back (it is merged, nothing is deleted).")


@router.message(Command("musicrestore"))
async def music_restore(m: Message):
    """/musicrestore as a reply to a backup file: merge it into the player's library."""
    if m.chat.type != "private":
        await m.reply("🎶 Send /musicrestore in my DM, as a reply to your backup file.")
        return
    doc = m.reply_to_message.document if m.reply_to_message else None
    if not doc or doc.file_size is None or doc.file_size > 3_000_000 or not (doc.file_name or "").lower().endswith(".json"):
        await m.reply("🎶 Reply to your <b>ella-music-backup.json</b> file with /musicrestore.")
        return
    if not app_url() or m.from_user is None:
        await m.reply(NOT_READY)
        return
    try:
        buf = await m.bot.download(doc)
        raw = buf.read()
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as s:
            async with s.post(app_url().rstrip("/") + f"/api/music/library/bot/restore?uid={m.from_user.id}", data=raw,
                              headers={**_bot_key(m.bot), "Content-Type": "application/json"}) as r:
                res = await r.json(content_type=None)
                if r.status != 200:
                    await m.reply("😕 That doesn't look like an Ella music backup.")
                    return
    except Exception:  # noqa: BLE001
        log.warning("music restore failed", exc_info=True)
        await m.reply("😕 Couldn't load that file. Try again in a moment.")
        return
    await m.reply(f"✅ Restored <b>{res.get('likes', 0)}</b> liked songs and <b>{res.get('playlists', 0)}</b> playlists.")


@router.callback_query(F.data.in_({"ella:app", "ella:app:m"}))
async def app_from_hub(cb: CallbackQuery):
    """The 🎮 Ella Gaming button on the Games hub: same page as /app, edited in place with a way back to the hub."""
    private = cb.message.chat.type == "private"
    username = (await cb.bot.me()).username or "" if not private else ""
    markup = launch_markup(private, username, back_row=[B(text="⬅️ Menu", callback_data="nav:main")] if cb.data.endswith(":m") else [B(text="⬅️ Games", callback_data="ar:hub")])
    if markup is None:
        await safe_answer(cb, "Ella Gaming isn't switched on yet.", alert=True)
        return
    await safe_edit(cb, page_text(private), markup)
    await safe_answer(cb)
