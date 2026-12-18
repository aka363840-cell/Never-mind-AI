"""🖼 Stickers: /sticker (photo -> 512×512 sticker) · /kang (reply to a sticker or picture -> into YOUR pack) · /clonepack (reply to a sticker -> a full copy of its pack, owned by you) · /newpack <title> · /mypacks · /unkang.
Packs are real Telegram sticker packs owned by the bot on your behalf; static, animated and video stickers each get their own pack
(Telegram does not mix them). A pack holds 120 stickers (50 video), then a new one is started automatically."""
from __future__ import annotations

import asyncio
import html
import io
import logging

from aiogram import Bot, Router
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, InlineKeyboardButton as B, InputSticker, Message

from keyboards.menus import kb
from services import stickerpacks as store
from utils import stickerpack as SP

log = logging.getLogger(__name__)
router = Router()
USAGE = ("🖼 <b>Sticker packs</b>\nReply to a sticker (also premium, animated, video or emoji ones), a picture, a GIF or a short video with <code>/kang</code> (add emoji: <code>/kang 😍</code>) and I put it in your own pack.\n"
         "<code>/newpack My title</code> - start a new pack with the next one · <code>/mypacks</code> - your packs · <code>/unkang</code> - reply to one of your stickers to remove it.")


def _link(name: str) -> str:
    return f"https://t.me/addstickers/{name}"


async def _download(bot: Bot, file_id: str) -> bytes:
    buf = io.BytesIO()
    await bot.download(file_id, destination=buf)
    return buf.getvalue()


async def _from_sticker(m: Message, bot: Bot, st, emoji_arg: str):
    """A sticker (normal, premium, animated, video, mask or custom emoji) -> (InputSticker, format, fallback) where `fallback` is an
    async function that builds the same sticker from the downloaded file (used when Telegram refuses the plain file_id)."""
    fmt = "video" if st.is_video else "animated" if st.is_animated else "static"
    emo = list(SP.pick_emoji(emoji_arg, st.emoji or "🙂"))
    first = InputSticker(sticker=st.file_id, format=fmt, emoji_list=emo)

    async def again():
        raw = await _download(bot, st.file_id)
        if fmt == "static":
            return InputSticker(sticker=BufferedInputFile(SP.to_png512(raw), "sticker.png"), format="static", emoji_list=emo), fmt
        if fmt == "animated":
            return InputSticker(sticker=BufferedInputFile(raw, "sticker.tgs"), format="animated", emoji_list=emo), fmt
        vid = await SP.to_video_sticker(raw, ".webm") or raw           # re-encode to the exact limits; else try the file as it is
        return InputSticker(sticker=BufferedInputFile(vid, "sticker.webm"), format="video", emoji_list=emo), fmt
    return first, fmt, again


async def _source(m: Message, bot: Bot, emoji_arg: str):
    """-> (InputSticker, format, fallback|None) from the replied-to message, or None."""
    src = m.reply_to_message
    if not src:
        return None
    if src.sticker:
        return await _from_sticker(m, bot, src.sticker, emoji_arg)
    emo = list(SP.pick_emoji(emoji_arg))
    clip = src.animation or src.video or src.video_note
    if clip is None and src.document and (src.document.mime_type or "").startswith("video/"):
        clip = src.document
    if clip is not None:                                            # GIF / video / round video -> video sticker (needs ffmpeg)
        raw = await _download(bot, clip.file_id)
        vid = await SP.to_video_sticker(raw, ".mp4")
        if vid is None:
            raise ValueError("video")
        return InputSticker(sticker=BufferedInputFile(vid, "sticker.webm"), format="video", emoji_list=emo), "video", None
    fid = src.photo[-1].file_id if src.photo else (src.document.file_id if src.document and (src.document.mime_type or "").startswith("image/") else None)
    if not fid:
        return None
    png = SP.to_png512(await _download(bot, fid))
    return InputSticker(sticker=BufferedInputFile(png, "sticker.png"), format="static", emoji_list=emo), "static", None


@router.message(Command("sticker", "stickerize"))
async def sticker_cmd(m: Message, bot: Bot):
    src = m.reply_to_message or m
    fid = None
    if src:
        if src.photo:
            fid = src.photo[-1].file_id
        elif src.sticker and not src.sticker.is_animated and not src.sticker.is_video:
            fid = src.sticker.file_id
        elif src.document and (src.document.mime_type or "").startswith("image/"):
            fid = src.document.file_id
    if not fid:
        return await m.reply("🖼 Reply to a photo (or a PNG/JPG image) with <code>/sticker</code> and I turn it into a 512×512 sticker.")
    try:
        webp = SP.to_sticker_webp(await _download(bot, fid))
    except Exception:
        log.exception("sticker maker failed")
        return await m.reply("❌ I couldn't read that picture. Try a normal photo or PNG/JPG file.")
    await m.reply_sticker(sticker=BufferedInputFile(webp, "sticker.webp"))


@router.message(Command("kang", "addsticker"))
async def kang_cmd(m: Message, command: CommandObject, bot: Bot):
    if not m.from_user:
        return
    try:
        got = await _source(m, bot, command.args or "")
    except ValueError:
        return await m.reply("❌ I couldn't turn that video into a sticker (it needs a short clip; try a shorter one).")
    except Exception:
        log.exception("kang source failed")
        return await m.reply("❌ I couldn't read that. Reply to a sticker, a photo, a GIF/short video or a PNG/JPG file.")
    if not got:
        return await m.reply(USAGE)
    item, fmt, again = got
    uid, uname = m.from_user.id, (await bot.me()).username or ""
    d = await store.load(uid)
    mine = [p for p in d["packs"] if p["f"] == fmt]
    pending = d.get("pending")
    link = None
    tried_again = False
    for attempt in range(4):
        cur = None if pending else (mine[-1] if mine else None)
        try:
            if cur is None:
                n = SP.next_index(d["packs"], fmt)
                name = SP.pack_name(uid, fmt, n, uname)
                title = SP.clean_title(pending or "", f"{m.from_user.first_name}'s {fmt} pack")
                await bot.create_new_sticker_set(user_id=uid, name=name, title=title, stickers=[item])
                d["packs"].append({"n": name, "t": title, "f": fmt})
                d["pending"] = None
                link = name
            else:
                await bot.add_sticker_to_set(user_id=uid, name=cur["n"], sticker=item)
                link = cur["n"]
            break
        except TelegramBadRequest as e:
            err = str(e).lower()
            if cur is not None and "stickers_too_much" in err:           # pack is full: next one
                pending = f"{cur['t']} {SP.next_index(d['packs'], fmt)}"
                continue
            if cur is not None and ("stickerset_invalid" in err or "sticker set not found" in err or "stickerset not found" in err):   # the pack was deleted: forget it and start again
                d["packs"] = [p for p in d["packs"] if p["n"] != cur["n"]]
                mine = [p for p in d["packs"] if p["f"] == fmt]
                continue
            if again is not None and not tried_again and not any(k in err for k in ("peer_id_invalid", "user_is_bot", "bot was blocked", "user_id_invalid")):
                tried_again = True                                  # Telegram refused the plain file_id: upload the real file instead
                try:
                    item, fmt = await again()
                    mine = [p for p in d["packs"] if p["f"] == fmt]
                    continue
                except Exception:
                    log.info("kang re-upload failed for %s", uid, exc_info=True)
            log.info("kang failed for %s: %s", uid, e)
            if "peer_id_invalid" in err or "user_id_invalid" in err or "user not found" in err or "bot was blocked" in err:
                return await m.reply("❌ Open a private chat with me, press <b>Start</b>, then try /kang again (Telegram needs that to create your pack).")
            return await m.reply(f"❌ Telegram refused it: <i>{html.escape(str(e).split(':', 1)[-1].strip()[:150])}</i>")
    if link is None:
        return await m.reply("❌ Couldn't add it. Try again in a moment.")
    await store.save(uid, d)
    await m.reply("✅ Added to your pack!", reply_markup=kb([[B(text="🖼 Open pack", url=_link(link))]]))


async def _clone_item(bot: Bot, st) -> tuple[InputSticker, "callable"]:
    """One sticker of the source pack -> InputSticker by file_id (+ a fallback that re-uploads the real file)."""
    fmt = "video" if st.is_video else "animated" if st.is_animated else "static"
    emo = list(SP.pick_emoji("", st.emoji or "🙂"))
    mask = st.mask_position
    first = InputSticker(sticker=st.file_id, format=fmt, emoji_list=emo, mask_position=mask)

    async def again():
        raw = await _download(bot, st.file_id)
        if fmt == "static":
            f = BufferedInputFile(SP.to_png512(raw), "sticker.png")
        elif fmt == "animated":
            f = BufferedInputFile(raw, "sticker.tgs")
        else:
            f = BufferedInputFile(await SP.to_video_sticker(raw, ".webm") or raw, "sticker.webm")
        return InputSticker(sticker=f, format=fmt, emoji_list=emo, mask_position=mask)
    return first, again


async def _call(fn, *a, **kw):
    """Telegram call that waits out flood limits (the add-sticker calls are strictly rate limited)."""
    for _ in range(6):
        try:
            return await fn(*a, **kw)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
    return await fn(*a, **kw)


@router.message(Command("clonepack", "copypack"))
async def clonepack_cmd(m: Message, bot: Bot):
    """Reply to ANY sticker with /clonepack: every sticker of its pack (regular, animated, video, premium, masks, custom emoji)
    is copied into a brand-new pack that belongs to the person who sent the command."""
    if not m.from_user:
        return
    st = m.reply_to_message.sticker if m.reply_to_message else None
    if st is None:
        return await m.reply("🖼 Reply to any sticker with <code>/clonepack</code> and I copy its whole pack into a new pack that is yours.")
    if not st.set_name:
        return await m.reply("❌ That sticker is not part of a pack (it has no pack to copy). Use /kang to put it in your own pack.")
    try:
        src = await bot.get_sticker_set(st.set_name)
    except TelegramBadRequest:
        return await m.reply("❌ I can't find that pack any more (it may have been deleted).")
    uid, uname = m.from_user.id, (await bot.me()).username or ""
    d = await store.load(uid)
    total = len(src.stickers)
    wait = await m.reply(f"🖼 Cloning <b>{html.escape(src.title)}</b> ({total} stickers)… 0/{total}")
    stype = getattr(src, "sticker_type", "regular") or "regular"
    fmts = {("video" if s.is_video else "animated" if s.is_animated else "static") for s in src.stickers}
    name = title = None
    done = skipped = 0
    for i, s in enumerate(src.stickers, 1):
        try:
            item, again = await _clone_item(bot, s)
        except Exception:
            skipped += 1
            continue
        for attempt in (0, 1):                                      # 0: plain file_id, 1: re-upload the real file
            try:
                if name is None:
                    for _ in range(5):                              # find a free pack name
                        n = SP.next_clone_index(d["packs"])
                        cand, ttl = SP.clone_name(uid, n, uname), SP.clean_title(src.title, "Cloned pack")[:64]
                        try:
                            await _call(bot.create_new_sticker_set, user_id=uid, name=cand, title=ttl, stickers=[item], sticker_type=stype)
                        except TelegramBadRequest as e:
                            if "occupied" in str(e).lower() or "already" in str(e).lower():
                                d["packs"].append({"n": cand, "t": ttl, "f": "clone"})        # taken: skip this number
                                continue
                            raise
                        name, title = cand, ttl
                        d["packs"].append({"n": name, "t": title, "f": "clone"})
                        break
                    else:
                        raise TelegramBadRequest(method=None, message="no free pack name")
                else:
                    await _call(bot.add_sticker_to_set, user_id=uid, name=name, sticker=item)
                done += 1
                break
            except TelegramBadRequest as e:
                err = str(e).lower()
                if any(k in err for k in ("peer_id_invalid", "user_id_invalid", "user not found", "bot was blocked", "user_is_bot")):
                    return await wait.edit_text("❌ Open a private chat with me, press <b>Start</b>, then try /clonepack again (Telegram needs that to create your pack).")
                if "stickers_too_much" in err:
                    skipped += 1
                    break
                if attempt == 0:
                    try:
                        item = await again()
                        continue
                    except Exception:
                        log.info("clonepack re-upload failed", exc_info=True)
                log.info("clonepack: sticker %s skipped: %s", i, e)
                skipped += 1
                break
        if i % 10 == 0:
            try:
                await wait.edit_text(f"🖼 Cloning <b>{html.escape(src.title)}</b>… {i}/{total}")
            except Exception:
                pass
        await asyncio.sleep(0.35)                                   # stay below Telegram's add-sticker flood limit
    if name is None:
        return await wait.edit_text("❌ Telegram refused every sticker of that pack, so no copy was made.")
    await store.save(uid, d)
    note = f" ({skipped} could not be copied)" if skipped else ""
    await wait.edit_text(f"✅ Cloned <b>{html.escape(title)}</b>: {done}/{total} stickers{note}. The pack is yours.",
                         reply_markup=kb([[B(text="🖼 Open pack", url=_link(name))]]))


@router.message(Command("newpack"))
async def newpack_cmd(m: Message, command: CommandObject):
    if not m.from_user:
        return
    title = SP.clean_title(command.args or "", "")
    if not title:
        return await m.reply("🖼 Give the new pack a name: <code>/newpack My cute stickers</code>\nThe next sticker you /kang starts it.")
    d = await store.load(m.from_user.id)
    d["pending"] = title
    await store.save(m.from_user.id, d)
    await m.reply(f"🖼 Next /kang starts a new pack called <b>{html.escape(title)}</b>.")


@router.message(Command("mypacks", "stickerpacks"))
async def mypacks_cmd(m: Message):
    if not m.from_user:
        return
    d = await store.load(m.from_user.id)
    if not d["packs"]:
        return await m.reply("🖼 You have no packs yet. Reply to a sticker or a picture with /kang.")
    rows = [[B(text=f"{p['t']} ({p['f']})", url=_link(p["n"]))] for p in d["packs"][:20]]
    await m.reply(f"🖼 <b>Your sticker packs</b> ({len(d['packs'])})", reply_markup=kb(rows))


@router.message(Command("unkang"))
async def unkang_cmd(m: Message, bot: Bot):
    st = m.reply_to_message.sticker if m.reply_to_message else None
    if not m.from_user or not st:
        return await m.reply("🖼 Reply to one of <b>your</b> stickers with /unkang to remove it from your pack.")
    d = await store.load(m.from_user.id)
    if not st.set_name or st.set_name not in {p["n"] for p in d["packs"]}:
        return await m.reply("⛔ That sticker isn't in one of your packs.")
    try:
        await bot.delete_sticker_from_set(st.file_id)
    except TelegramBadRequest as e:
        return await m.reply(f"❌ Telegram refused it: <i>{html.escape(str(e).split(':', 1)[-1].strip()[:150])}</i>")
    await m.reply("🗑 Removed from your pack.")
