import asyncio
import logging
import os
import random
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import ReactionTypeEmoji, BufferedInputFile, CallbackQuery, FSInputFile, InlineKeyboardButton as B, InlineKeyboardMarkup, Message

from database.models import AppState, GroupSetting, User
from database.session import db
from game.rules import R
from handlers import views
from keyboards.menus import back, kb
from utils import brand, effects
from services.errors import GameError
from utils.telegram import safe_answer, safe_edit

router = Router()
log = logging.getLogger(__name__)

PAGES = {
    "main": None, "profile": views.profile, "balance": views.balance, "powers": views.powers,
    "missions": views.missions,
}


async def _render(name: str, user: User, page: int = 0, home: bool = False):
    if name == "modhelp":
        rows: list = []
        try:                                        # moderation is a separate optional module; never let /start break if it's missing
            from moderation.commands_misc import _help_kb
            rows = list(_help_kb().inline_keyboard)
        except Exception:
            log.exception("moderation help unavailable")
        if not rows:
            return ("🛡 <b>Moderation help</b>\nNot available right now — try <code>/modhelp</code> directly.", kb([back("main")]))
        rows.insert(0, [B(text="👋 Welcome & Leave on/off", callback_data="wl:page")])
        return ("🛡 <b>Moderation help</b>\nEvery admin command, explained simply.\n👋 Welcome / leave on-off: <code>/welcomemsg on|off</code> · <code>/leavemsg on|off</code>\nPick a category:", kb(rows))
    if name == "main":
        return await views.main(user.first_name, page, home)
    if name in ("profile", "balance", "powers", "missions"):
        return await PAGES[name](user.id)
    if name == "combat": return views.combat_help()
    if name == "shop": return views.shop_home()
    if name == "pet": return views.pet_help()
    if name == "realm": return views.realm_help()
    if name == "casino": return views.casino_help()
    if name == "fun": return views.fun_help()
    if name == "music": return views.music_help()
    if name == "tools": return views.group_tools()
    if name == "ai": return views.ai_info()
    if name == "about": return await views.about()
    if name == "help": return views.command_guide()
    if name == "family": return views.family_help()
    if name == "settings": return views.settings()
    if name == "arcade":
        from handlers import arcade as arcade_page
        return await arcade_page.hub(user.id)
    if name == "academy":
        return await views.academy_help(user.id)
    raise GameError("❌ Unknown page.")


# (no longer shown as buttons - owner request) every start page got "📖 All commands" buttons that open the matching /help categories, so no command is out of reach
PAGE_HELP = {
    "profile": ("Basics",), "balance": ("Economy", "Property"), "powers": ("Shop",), "shop": ("Shop",),
    "missions": ("Progress",), "combat": ("Combat",), "pet": ("Adventure",), "realm": ("Adventure",),
    "casino": ("Casino",), "fun": ("Social", "Games", "Tools"), "music": ("Music",), "family": ("Love",), "academy": ("Academy",), "ai": ("AI Chat",),
    "arcade": ("Games",),
}


async def render(name: str, user: User, page: int = 0, home: bool = False):
    """A menu page. Owner's rule: a page has NO extra buttons beyond its own content and ⬅️ Back (the '📖 All … commands' shortcuts are gone;
    every command is still listed by /help and on the last page of the big menu)."""
    return await _render(name, user, page, home)


VIDEO_PATH = Path(__file__).resolve().parent.parent / "assets" / "start_intro.mp4"
_VIDEO_FID_KEY = "start_video_fid"


async def _video(m: Message, media, caption: str | None, markup):
    """Send the intro video as ONE message (video + caption + buttons) with the configured start effect; without it if Telegram refuses."""
    effect = effects.effect_for(m, effects.start_emoji())
    if effect:
        try:
            return await m.answer_video(media, supports_streaming=True, caption=caption, reply_markup=markup, message_effect_id=effect)
        except TelegramBadRequest as e:
            log.debug("video effect rejected (%s) - sending without it", e)
    return await m.answer_video(media, supports_streaming=True, caption=caption, reply_markup=markup)


async def _effect_page(cb: CallbackQuery, text: str, markup, emoji: str) -> None:
    """Callback pages are edits, and Telegram cannot animate edits. In a DM send the page as a new text message with the effect and remove the old one."""
    msg = cb.message
    if msg is not None and getattr(msg.chat, "type", None) == "private" and effects.effect_for(msg, emoji):
        try:
            await effects.answer(msg, text, markup, emoji=emoji)
            try:
                await msg.delete()
            except TelegramBadRequest:
                pass
            return
        except TelegramBadRequest:
            log.debug("effect page could not be sent - falling back to edit", exc_info=True)
    await safe_edit(cb, text, markup)


async def _intro_video(m: Message, caption: str | None = None, markup=None) -> Message | None:
    """The /start intro video. Uploaded to Telegram only ONCE ever: the resulting file_id is cached in app_state
    (-> included in every database backup) and reused for every later /start by every user - instant delivery,
    no re-upload, no quality loss. If the cached id ever goes stale, we silently re-upload and re-cache it.
    Never raises: a video problem must never block the rest of /start."""
    try:
        async with db.tx() as s:
            row = await s.get(AppState, _VIDEO_FID_KEY)
            fid = row.value if row else None
        if fid:
            try:
                return await _video(m, fid, caption, markup)
            except TelegramBadRequest:
                fid = None            # stale/invalid cached id - fall through and re-upload below
        if not VIDEO_PATH.exists():
            return None
        sent = await _video(m, FSInputFile(VIDEO_PATH), caption, markup)
        try:                                                  # caching the id is optional: if it fails the video + caption are ALREADY sent as one message
            media = sent.video or sent.animation or sent.document
            new_fid = media.file_id if media else None
            if new_fid:
                async with db.tx() as s:
                    row = await s.get(AppState, _VIDEO_FID_KEY)
                    if row:
                        row.value = new_fid
                    else:
                        s.add(AppState(key=_VIDEO_FID_KEY, value=new_fid))
        except Exception:
            log.exception("could not cache the intro video id")
        return sent
    except Exception:
        log.exception("intro video failed - continuing without it")
        return None


@router.message(Command("rules", "rule", "guide"))
async def rules_cmd(m: Message, command: CommandObject):
    text, markup = views.rules((command.args or "").strip().lower() or None)
    await m.reply(text, reply_markup=markup)


@router.callback_query(F.data.startswith("rules:"))
async def rules_cb(cb: CallbackQuery):
    topic = cb.data.split(":", 1)[1]
    text, markup = views.rules(None if topic == "home" else topic)
    await safe_edit(cb, text, markup)
    await safe_answer(cb)


_contact_cache: dict[int, str] = {}


async def _owner_url(bot: Bot, uid: int) -> str:
    """Prefer a public t.me/<username> link (tg://user links can be rejected by Telegram privacy settings)."""
    if uid in _contact_cache:
        return _contact_cache[uid]
    url = f"tg://user?id={uid}"
    try:
        chat = await bot.get_chat(uid)
        if chat.username:
            url = f"https://t.me/{chat.username}"
    except Exception:
        pass
    _contact_cache[uid] = url
    return url


async def _owner_link(bot: Bot) -> str | None:
    from config import get_settings
    uid = get_settings().owner_id
    return await _owner_url(bot, uid) if uid else None


async def _flash(m: Message) -> None:
    """After /start a ⚡ appears for 1.5 s, is deleted, then the start card follows. Pure flair: never raises."""
    try:
        sent = await m.answer("⚡")
        await asyncio.sleep(1.5)
        try:
            await sent.delete()
        except TelegramBadRequest:
            pass
    except Exception:
        log.debug("start flash failed", exc_info=True)


async def _send_start(m: Message, bot: Bot, user: User) -> None:
    """DM /start: the intro video with the welcome text as its caption and the two buttons - ONE message."""
    text, markup = views.welcome(user.id, user.first_name, await _owner_link(bot))
    sent = await _intro_video(m, text, markup)
    if sent is None:                                          # no video available: plain text
        await effects.answer(m, text, markup, emoji="❤️")


@router.message(Command("start", "menu"), F.chat.type == "private")      # owner request: /start does nothing in groups (use /help there)
async def start(m: Message, command: CommandObject, bot: Bot, db_user: User):
    payload = (command.args or "").strip().lower()
    if payload == "inbox":                                           # the link under the group Academy announcements
        from handlers.academy_remind import show_inbox
        return await show_inbox(m, db_user.id)
    if payload.startswith("verify_") and payload[7:].isdigit():       # Captcha: the "Click to verify" button of a group
        from handlers.captcha import verified_in_dm
        return await verified_in_dm(m, -int(payload[7:]))
    if payload.startswith("chw_") and payload[4:].isdigit():          # Charades: the host tapped "Write word" in the group
        from handlers.charades import writer_start
        return await writer_start(m, -int(payload[4:]))
    if payload in ("about", "help"):
        text, markup = await views.about() if payload == "about" else views.command_guide()
        emoji = effects.start_emoji() if payload == "about" else effects.help_emoji()
        await effects.answer(m, text, markup, emoji=emoji)
        return
    try:
        await _flash(m)                                              # ⚡ for 1.5 s, then the video card
        await _send_start(m, bot, db_user)
    except Exception:                                                # /start must never fail: fall back to the plain menu
        log.exception("welcome screen failed")
        text, markup = await views.main(db_user.first_name)
        await effects.answer(m, text, markup, emoji=effects.start_emoji())


def _origin(name: str) -> int:
    """The menu page that holds the button with callback `name` (so Back returns exactly there)."""
    for i, (_, rows) in enumerate(views.menu_pages()):
        if any(c == name for r in rows for _, c in r):
            return i
    return 0


def _with_back(markup: InlineKeyboardMarkup | None, name: str = "") -> InlineKeyboardMarkup | None:
    """Every page has exactly one way out: ⬅️ Back to the menu page it was opened from (its own back button is pointed there too)."""
    target = f"nav:main:{_origin(name)}"
    rows = [[B(text=b.text, callback_data=target) if b.callback_data == "nav:main" else b for b in r] for r in (markup.inline_keyboard if markup else [])]
    if not any(b.callback_data == target for r in rows for b in r):
        rows.append([B(text="⬅️ Back", callback_data=target)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(Command("help"))
async def help_cmd(m: Message, db_user: User):
    """/help (groups and DMs) = the same big menu the start button opens."""
    text, markup = await views.main(db_user.first_name)
    await effects.reply(m, text, markup, emoji=effects.help_emoji())


@router.callback_query(F.data.regexp(r"^help:(home|\d+|c\d+(:\d+)?)$"))
async def help_page(cb: CallbackQuery):
    in_group = cb.message is not None and cb.message.chat.type != "private"
    part = cb.data.split(":")[1:]                      # help:home | help:c3 | help:c3:1 | help:2 (old A-Z message -> home)
    cat = page = None
    if part[0].startswith("c"):
        cat, page = int(part[0][1:]), int(part[1]) if len(part) > 1 else 0
    text, markup = views.command_guide(cat, compact=in_group, page=page or 0)
    if not in_group:
        await _effect_page(cb, text, markup, effects.help_emoji())
    else:
        await safe_edit(cb, text, markup)
    await safe_answer(cb)


@router.message(Command("about"))
async def about_cmd(m: Message):
    text, markup = await views.about()
    await m.reply(text, reply_markup=markup)


@router.callback_query(F.data.startswith("nav:"))
async def nav(cb: CallbackQuery, db_user: User):
    part = cb.data.split(":")                          # nav:<page> or nav:main:<menu page>
    private = cb.message is not None and cb.message.chat.type == "private"
    if part[1] == "start" and private:                 # ◀️ on the first menu page: back to the start card
        text, markup = views.welcome(db_user.id, db_user.first_name, await _owner_link(cb.bot))
        await _effect_page(cb, text, markup, effects.start_emoji())
        return await safe_answer(cb)
    text, markup = await render(part[1], db_user, int(part[2]) if len(part) > 2 and part[2].isdigit() else 0, private)
    start_card = private and part[1] == "main" and cb.message is not None and "Welcome," in (cb.message.text or cb.message.caption or "")
    if start_card:                                     # 🎮 Open menu from the DM start card: animate the menu too
        await _effect_page(cb, text, markup, effects.start_emoji())
    else:
        await safe_edit(cb, text, markup if part[1] in ("main", "help") else _with_back(markup, f"nav:{part[1]}"))
    await safe_answer(cb)


@router.message(Command("profile", "me"))
async def profile_cmd(m: Message, db_user: User):
    text, markup = await views.profile(db_user.id)
    await m.reply(text, reply_markup=markup if m.chat.type == "private" else None)


async def _send_card(m: Message, uid: int):
    import asyncio
    from game.rules import ACHIEVEMENTS, PET_SPECIES
    from services import economy, progress
    from database.models import Pet
    from utils import profilecard
    async with db.tx() as s:
        u = await s.get(User, uid)
        w = await economy.wallet_of(s, uid)
        pet = await s.get(Pet, uid)
    n_ach = len(await progress.achievements_of(uid))
    try:
        streak = await economy.streak_of(uid)
    except Exception:
        streak = 0
    png = await asyncio.to_thread(
        profilecard.render, name=u.first_name or "Player", level=u.level, xp=u.xp, xp_need=u.level * R.xp_per_level,
        diamonds=w.balance + w.bank, kills=u.kills, deaths=u.deaths, wins=u.wins, title=u.title or "",
        pet=f"{PET_SPECIES[pet.species][0]} {pet.name} Lv{pet.level}" if pet else "",
        clan="", badges=n_ach, badges_total=len(ACHIEVEMENTS), streak=streak)
    await m.answer_photo(BufferedInputFile(png, "profile.png"), caption="🪪 Your profile card — share it anywhere!")


@router.message(Command("card", "pcard", "profilecard"))
async def card_cmd(m: Message, db_user: User):
    try:
        await _send_card(m, db_user.id)
    except Exception:
        log.exception("profile card failed")
        await m.reply("⚠️ Couldn't make the card right now, try again in a bit.")


@router.callback_query(F.data == "card:me")
async def card_cb(c: CallbackQuery, db_user: User):
    await c.answer()
    try:
        await _send_card(c.message, db_user.id)
    except Exception:
        log.exception("profile card failed")
        await c.message.answer("⚠️ Couldn't make the card right now, try again in a bit.")


# ------------------------------------------------------------ group settings (Telegram group admins)
async def _is_group_admin(bot: Bot, chat_id: int, uid: int) -> bool:
    mem = await bot.get_chat_member(chat_id, uid)
    return mem.status in ("administrator", "creator")


def _gs_kb(g: GroupSetting, welcome: bool = True) -> InlineKeyboardMarkup:
    # welcome / leave messages are always on, so there is no button for them
    return kb([[B(text=f"🤖 AI replies: {'ON' if g.ai_enabled else 'OFF'}", callback_data="gs:ai")],
               [B(text=f"🎮 Game commands: {'ON' if g.games_enabled else 'OFF'}", callback_data="gs:games")]])


async def _welcome_flag(chat_id: int) -> bool:
    from handlers.welcome import welcome_on
    return await welcome_on(chat_id)


@router.message(Command("settings"), F.chat.type.in_({"group", "supergroup"}))
async def group_settings(m: Message, bot: Bot, group: GroupSetting):
    if not await _is_group_admin(bot, m.chat.id, m.from_user.id):
        raise GameError("⛔ Only group admins can change settings.")
    await m.reply("⚙️ <b>Group settings</b>", reply_markup=_gs_kb(group))


@router.callback_query(F.data.startswith("gs:"))
async def group_toggle(cb: CallbackQuery, bot: Bot):
    if cb.message.chat.type not in ("group", "supergroup") or not await _is_group_admin(bot, cb.message.chat.id, cb.from_user.id):
        raise GameError("⛔ Group admins only.")
    chat_id = cb.message.chat.id
    if cb.data == "gs:welcome":                      # old settings message still showing the removed button
        await safe_answer(cb, "👋 Welcome messages are always on.")
        return
    async with db.tx() as s:
        g = await s.get(GroupSetting, chat_id)
        field = "ai_enabled" if cb.data == "gs:ai" else "games_enabled"
        setattr(g, field, not getattr(g, field))
        await s.flush()
        markup = _gs_kb(g)
    await safe_edit(cb, "⚙️ <b>Group settings</b>", markup)
    await safe_answer(cb, "Saved")
