"""Tiny read-only interface for other modules (kept separate so importing it is cheap and cannot trigger moderation actions)."""
from __future__ import annotations

from . import store
from .defaults import legacy_suppressed


async def legacy_welcome_suppressed(chat_id: int, kind: str = "join") -> bool:
    """True when this group configured its OWN welcome / goodbye text,
    so the bot's original greeting must stay quiet to avoid a double message. Never raises."""
    try:
        st = await store.get_settings(chat_id)
        return legacy_suppressed(st, kind)
    except Exception:
        return False


# ---- optional greeting switch (/welcomemsg, /leavemsg) injected by the host bot; moderation never imports bot code
_greeting_gate = None


_greeting_setter = None


def set_greeting_gate(fn, setter=None) -> None:
    """fn(chat_id, kind 'join'|'leave') -> awaitable bool, True = the group switched that greeting OFF.
    setter(chat_id, kind, off: bool) -> awaitable: flips that same switch (so /welcome, /goodbye and the dashboard share ONE switch with /welcomemsg, /leavemsg)."""
    global _greeting_gate, _greeting_setter
    _greeting_gate, _greeting_setter = fn, setter


async def set_greeting_switch(chat_id: int, kind: str, off: bool) -> None:
    if _greeting_setter is not None:
        await _greeting_setter(chat_id, kind, off)


async def greeting_switched_off(chat_id: int, kind: str) -> bool:
    if _greeting_gate is None:
        return False
    try:
        return bool(await _greeting_gate(chat_id, kind))
    except Exception:
        return False


# ---- /captcha EN|DIS (people who never started the bot can't write) lives in the host bot: injected, moderation never imports bot code
_dm_captcha = None


def set_dm_captcha(fn) -> None:
    """fn(message, bot, word 'EN'|'DIS') -> awaitable that switches the DM-start gate of that group."""
    global _dm_captcha
    _dm_captcha = fn


async def dm_captcha(m, bot, word: str) -> bool:
    """True = handled by the host bot's gate."""
    if _dm_captcha is None:
        return False
    await _dm_captcha(m, bot, word)
    return True


# ---- simple keyword-reply filters live in the host bot (/filter hello Hi!, /filters, /stop): injected, moderation never imports game code
_rose = {"add": None, "listing": None}


def set_rose_filters(add, listing) -> None:
    """add(message, bot) -> awaitable (handles `/filter <keyword> <reply>`), listing(chat_id) -> awaitable[str]."""
    _rose["add"], _rose["listing"] = add, listing


async def rose_add(m, bot):
    if _rose["add"] is None:
        raise RuntimeError("keyword filters are not connected")
    return await _rose["add"](m, bot)


async def rose_listing(chat_id: int) -> str:
    return (await _rose["listing"](chat_id)) if _rose["listing"] else ""


# ---- optional public-@username lookup (MTProto) injected by the host bot
_resolver = None


def set_username_resolver(fn) -> None:
    """fn(username) -> awaitable[(user_id, ...) | None]."""
    global _resolver
    _resolver = fn


async def resolve_public_username(username: str):
    return (await _resolver(username)) if _resolver else None


# ---- optional "reaction flair" (e.g. the game's kick GIF) injected by the host bot; moderation never imports game code
_flair_provider = None


def set_flair_provider(fn) -> None:
    """fn(message, flair_name) -> awaitable. Called best-effort BEFORE a moderation action; any error is ignored."""
    global _flair_provider
    _flair_provider = fn


async def flair(message, name: str) -> None:
    if _flair_provider is None:
        return
    try:
        await _flair_provider(message, name)
    except Exception:
        pass


# ---- optional explicit-media scanner (/safesight) injected by the host bot; moderation never imports image / AI code
_scanner = None
_scanner_info = None


def set_media_scanner(fn, info=None) -> None:
    """fn(image_bytes) -> awaitable {"score": 0..1 (probability the picture is explicit), "engine": str} or None when it can't tell.
    info() -> short text describing the engine (shown in /safesight)."""
    global _scanner, _scanner_info
    _scanner, _scanner_info = fn, info


def scanner_ready() -> bool:
    return _scanner is not None


def scanner_info() -> str:
    try:
        return str(_scanner_info()) if _scanner_info else ("available" if _scanner else "not installed")
    except Exception:
        return "unknown"


async def scan_image(data: bytes):
    if _scanner is None:
        return None
    try:
        return await _scanner(data)
    except Exception:
        return None
