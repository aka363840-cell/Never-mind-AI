"""Ella's selective emoji reactions: she reacts only where it fits (laughter, thanks, love, congratulations, sadness, greetings,
hype) and to a few photos/videos - never to every message. Pure keyword rules, no AI call per message, a per-group pause
between reactions and an hourly cap. Never blocks the message: it is fire-and-forget."""
import asyncio
import logging
import random
import re
import time
import unicodedata
from collections import defaultdict, deque

from aiogram import BaseMiddleware
from aiogram.types import Message, ReactionTypeEmoji

log = logging.getLogger(__name__)

# (pattern, emojis, chance) - emojis are all in Telegram's free reaction list
RULES: list[tuple[re.Pattern, tuple[str, ...], float]] = [
    (re.compile(r"\b(thanks|thank you|thankyou|thx|tysm|shukriya|dhanyavad|dhanyawad)\b"), ("🙏", "❤", "🥰"), 0.7),
    (re.compile(r"\b(congrats|congratulations|badhai|mubarak|well done|happy birthday|hbd|happy bday)\b|🎂|🥳|🎉"), ("🎉", "🏆", "🥰"), 0.8),
    (re.compile(r"\b(i love you|love you|love u|luv u|miss you|miss u|i miss)\b|😍|🥰|😘"), ("❤", "🥰", "😍"), 0.6),
    (re.compile(r"\b(ha){2,}\b|\bhehe+\b|\blol+\b|\blmao+\b|\brofl\b|😂|🤣|😆|😹"), ("🤣", "😁"), 0.5),
    (re.compile(r"\b(good morning|gm|good night|gn|shubh prabhat|shubh ratri|good evening)\b"), ("❤", "🫡", "🥰"), 0.5),
    (re.compile(r"\b(sad|rip|crying|cry|depressed|heartbroken|miss kar|udaas)\b|😢|😭|💔"), ("😢", "🕊"), 0.5),
    (re.compile(r"\b(fire|op|awesome|amazing|insane|goated|legend|mast|zabardast|badiya|best)\b|🔥|💯"), ("🔥", "💯", "👍"), 0.35),
    (re.compile(r"\b(wow|omg|no way|shocked|seriously)\b|😱|🤯"), ("🤯", "😱"), 0.4),
]
MEDIA_CHANCE = 0.10
MEDIA_EMOJI = ("❤", "🔥", "👍", "😍")
PAUSE_S = 30            # at least this long between two reactions in one group
HOURLY_CAP = 12
_last: dict[int, float] = {}
_hour: dict[int, deque] = defaultdict(deque)


def pick(text: str, has_media: bool, rng=random) -> str | None:
    """Return the emoji to react with, or None (most messages get none)."""
    t = unicodedata.normalize("NFKC", text or "").lower()
    if t:
        for rx, emojis, chance in RULES:
            if rx.search(t):
                return rng.choice(emojis) if rng.random() < chance else None
    if has_media and rng.random() < MEDIA_CHANCE:
        return rng.choice(MEDIA_EMOJI)
    return None


def allowed(chat_id: int, now: float | None = None) -> bool:
    now = time.monotonic() if now is None else now
    if now - _last.get(chat_id, -1e9) < PAUSE_S:
        return False
    q = _hour[chat_id]
    while q and now - q[0] > 3600:
        q.popleft()
    return len(q) < HOURLY_CAP


def _mark(chat_id: int, now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    _last[chat_id] = now
    _hour[chat_id].append(now)


async def _do(m: Message, emoji: str) -> None:
    try:
        await m.react([ReactionTypeEmoji(emoji=emoji)])
    except Exception:
        log.debug("reaction not possible here", exc_info=True)


class AiReactMiddleware(BaseMiddleware):
    """Inner middleware (runs after CoreMiddleware, so `group` is known). Group chats with AI enabled only."""

    async def __call__(self, handler, event, data):
        try:
            m: Message = event
            group = data.get("group")
            text = m.text or m.caption or ""
            if (m.chat.type in ("group", "supergroup") and group is not None and getattr(group, "ai_enabled", False)
                    and m.from_user and not m.from_user.is_bot and not text.startswith("/") and not m.forward_origin
                    and allowed(m.chat.id)):
                media = bool(m.photo or m.animation or m.video or m.video_note)
                emoji = pick(text, media)
                if emoji:
                    _mark(m.chat.id)
                    asyncio.create_task(_do(m, emoji))
        except Exception:
            log.debug("react middleware error", exc_info=True)
        return await handler(event, data)
