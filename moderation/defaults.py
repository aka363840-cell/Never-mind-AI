"""Per-group configuration defaults, lock table and protection presets. Pure Python (testable without Telegram)."""
from __future__ import annotations

import copy
import re
from typing import Any

from .lexicon import default_topics

# Everything security-related is OFF by default: adding the bot to a group changes nothing until an admin opts in.
DEFAULTS: dict[str, Any] = {
    "rules": "",
    "welcome": {"on": False, "text": "", "clean": False},
    "goodbye": {"on": False, "text": "", "clean": False},
    "warn": {"limit": 3, "mode": "mute", "duration": 3600, "expire": 0},       # expire: seconds a warning stays active (0 = forever)
    "locks": {},
    # flood has TWO independent rules: the timer rule (on / limit / window) and the consecutive rule (consec = N messages in a row, 0 = off).
    # action + duration are shared by both. duration 0 = permanent (only meaningful for mute / ban); tmute / tban always carry a duration.
    "flood": {"on": False, "limit": 8, "window": 10, "action": "mute", "duration": 600, "consec": 0, "clear": False},
    "spam": {"on": False, "dup_limit": 3, "dup_window": 60, "repeat_chars": 15, "mentions": 10,
             "suspicious_links": True, "cross_user": True, "action": "delete", "duration": 3600},
    "antibot": {"on": False, "action": "kick"},
    "antiforward": {"on": False, "action": "delete", "duration": 3600},
    "antilink": {"on": False, "action": "delete", "duration": 3600},
    "antiraid": {"on": False, "joins": 8, "window": 30, "lockdown": 600, "action": "kick", "until": 0},
    "captcha": {"on": False, "mode": "button", "timeout": 120, "fail": "kick"},
    "slowmode": 0,
    "cleanservice": {"on": False, "types": ["join", "leave"]},
    "whitelist_domains": [],
    "protected_ids": [],
    "report": {"on": True, "cooldown": 60},
    "protection": "off",
    "lockdown": {"on": False, "until": 0, "prev": None},
    "suspicious": {"on": True},
    "cleancommand": {"mode": "off"},                                          # off | all | admin | users  (/cleancommand, /keepcommand)
    "joinreq": {"on": True},                                                  # announce join requests with Accept / Decline buttons (/request) - ON by default
    "nightmode": {"on": False, "state": ""},            # stickers & GIFs deleted 12 AM - 7 AM IST; state = what the group was last told ("night" | "day")
    "logchannel": 0,                                    # id of the linked log channel (0 = none)
    # delayed clean-up of edited messages / media (/sweep). delays in seconds, 0 = off. `trusted` = people the sweep ignores
    "sweep": {"on": False, "edit": 0, "media": 0, "trusted": [], "kinds": [], "notice": False},
    # abusive / scam / adult text filter (/wordshield). action: none | warn | mute | ban ; strikes: repeat offenders within 10 min escalate (0 = off)
    "wordshield": {"on": False, "delete": True, "action": "none", "duration": 600, "strikes": 0, "topics": default_topics(), "words": [], "allow": [],
                   "scope": "both"},
}

ACTIONS = ("delete", "warn", "mute", "kick", "ban")          # what a security feature does after deleting the message
FLOOD_ACTIONS = ACTIONS + ("tmute", "tban")                   # anti-flood also knows the timed forms (tmute / tban always have a duration)
TIMED_ACTIONS = ("mute", "ban", "tmute", "tban")               # actions that can carry a duration
WARN_MODES = ("ban", "kick", "mute", "tmute", "tban")
SERVICE_TYPES = ("join", "leave", "pin", "title", "photo", "other")


def deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            # a default of {} is a free-form map (e.g. "locks": {name: bool}): keep whatever was stored
            out[k] = deep_merge(out[k], v) if out[k] else copy.deepcopy(v)
        elif k in out:
            out[k] = v
    return out


def with_defaults(stored: dict | None) -> dict:
    return deep_merge(DEFAULTS, stored or {})


# ---------------------------------------------------------------------------------------------- locks
SEND_FIELDS = ("can_send_messages", "can_send_audios", "can_send_documents", "can_send_photos", "can_send_videos",
               "can_send_video_notes", "can_send_voice_notes", "can_send_polls", "can_send_other_messages",
               "can_add_web_page_previews")
ALL_PERM_FIELDS = SEND_FIELDS + ("can_change_info", "can_invite_users", "can_pin_messages", "can_manage_topics")
MEDIA_FIELDS = ("can_send_photos", "can_send_videos", "can_send_audios", "can_send_documents",
                "can_send_video_notes", "can_send_voice_notes")

# lock name -> (Telegram permission fields it switches off natively, message kinds the bot deletes, description)
# "native" = enforced by Telegram itself for every member; "bot-side" = enforced by deleting the message.
LOCKS: dict[str, tuple[tuple[str, ...], frozenset[str], str]] = {
    "all":        (SEND_FIELDS, frozenset({"*"}), "everything: nobody but admins can send anything"),
    "text":       (("can_send_messages",), frozenset({"text"}), "text messages"),
    "media":      (MEDIA_FIELDS, frozenset({"photo", "video", "audio", "document", "voice", "video_note", "gif"}), "photos, videos, audio, files, voice, video notes, GIFs"),
    "photos":     (("can_send_photos",), frozenset({"photo"}), "photos"),
    "videos":     (("can_send_videos",), frozenset({"video"}), "videos"),
    "audios":     (("can_send_audios",), frozenset({"audio"}), "music / audio files"),
    "documents":  (("can_send_documents",), frozenset({"document"}), "files / documents"),
    "voice":      (("can_send_voice_notes",), frozenset({"voice"}), "voice messages"),
    "videonotes": (("can_send_video_notes",), frozenset({"video_note"}), "round video messages"),
    "polls":      (("can_send_polls",), frozenset({"poll"}), "polls"),
    "gifs":       ((), frozenset({"gif"}), "GIFs (bot-side: Telegram has no separate GIF permission)"),
    "stickers":   ((), frozenset({"sticker"}), "stickers (bot-side)"),
    "animations": ((), frozenset({"gif", "animated_sticker", "dice"}), "animated / video stickers, GIFs, dice (bot-side)"),
    "other":      (("can_send_other_messages",), frozenset({"sticker", "gif", "dice", "game"}), "stickers + GIFs + games + inline bots (native, all-or-nothing)"),
    "links":      ((), frozenset({"link"}), "links (bot-side)"),
    "previews":   (("can_add_web_page_previews",), frozenset(), "link previews (native)"),
    "forwarded":  ((), frozenset({"forward"}), "forwarded messages (bot-side)"),
    "contact":    ((), frozenset({"contact"}), "shared contacts (bot-side)"),
    "location":   ((), frozenset({"location"}), "shared locations / venues (bot-side)"),
    "invite":     (("can_invite_users",), frozenset(), "members inviting others (native)"),
    "pin":        (("can_pin_messages",), frozenset(), "members pinning messages (native)"),
    "info":       (("can_change_info",), frozenset(), "members changing group info (native)"),
    # ---- bot-side locks added later (the bot deletes the message); each one is detected from the message itself ----
    "commands":   ((), frozenset({"command"}), "bot commands like /start or /help@bot (bot-side)"),
    "inline":     ((), frozenset({"inline"}), "messages sent through inline bots, e.g. @gif / @vid (bot-side)"),
    "email":      ((), frozenset({"email"}), "e-mail addresses (bot-side)"),
    "phone":      ((), frozenset({"phone"}), "phone numbers (bot-side)"),
    "mention":    ((), frozenset({"mention"}), "@username mentions and tagging people by name (bot-side)"),
    "hashtag":    ((), frozenset({"hashtag"}), "#hashtags and $cashtags (bot-side)"),
    "rtl":        ((), frozenset({"rtl"}), "right-to-left scripts (Arabic, Hebrew, Urdu...) and RTL-override tricks (bot-side)"),
    "customemoji": ((), frozenset({"custom_emoji"}), "premium / custom emoji (bot-side)"),
    "dice":       ((), frozenset({"dice"}), "dice / dart / basketball / slot emoji games (bot-side)"),
    "spoiler":    ((), frozenset({"spoiler"}), "spoiler-hidden text or media (bot-side)"),
    "buttons":    ((), frozenset({"buttons"}), "messages that carry inline buttons (bot-side)"),
    "forwardchannel": ((), frozenset({"forward_channel"}), "messages forwarded from a channel (bot-side)"),
}
LOCK_ALIASES = {"gif": "gifs", "sticker": "stickers", "photo": "photos", "video": "videos", "audio": "audios",
                "document": "documents", "doc": "documents", "docs": "documents", "file": "documents", "files": "documents",
                "voicemessages": "voice", "voicenotes": "voice", "videonote": "videonotes", "poll": "polls",
                "link": "links", "url": "links", "urls": "links", "forward": "forwarded", "forwards": "forwarded",
                "contacts": "contact", "locations": "location", "animation": "animations", "everything": "all",
                "messages": "text", "preview": "previews",
                "command": "commands", "cmd": "commands", "cmds": "commands", "via": "inline", "inlinebot": "inline", "inlinebots": "inline",
                "emails": "email", "mail": "email", "phones": "phone", "number": "phone", "numbers": "phone",
                "mentions": "mention", "username": "mention", "usernames": "mention", "hashtags": "hashtag", "cashtag": "hashtag", "tag": "hashtag",
                "arabic": "rtl", "hebrew": "rtl", "customemojis": "customemoji", "emojicustom": "customemoji", "premiumemoji": "customemoji",
                "emojigame": "dice", "dices": "dice", "spoilers": "spoiler", "button": "buttons", "keyboard": "buttons", "inlinebuttons": "buttons",
                "forwardchannels": "forwardchannel", "fwdchannel": "forwardchannel", "forwardedchannel": "forwardchannel"}


def lock_name(raw: str) -> str | None:
    r = (raw or "").lower().strip()
    r = LOCK_ALIASES.get(r, r)
    return r if r in LOCKS else None


def managed_fields() -> set[str]:
    return {f for fields, _, _ in LOCKS.values() for f in fields}


def compute_permissions(current: dict[str, bool | None], locks: dict[str, bool], previous: dict[str, bool] | None = None) -> dict[str, bool]:
    """Merge the active locks into the chat's current default permissions.
    * a field covered by an active lock            -> False
    * a field covered by a lock that was ON before (`previous`) and is OFF now -> True (the lock gives it back)
    * every other field                            -> left exactly as the admins set it in Telegram"""
    out = {f: bool(current.get(f)) if current.get(f) is not None else True for f in ALL_PERM_FIELDS}

    def covered(lk: dict[str, bool]) -> set[str]:
        c: set[str] = set()
        for name, on in (lk or {}).items():
            if on and name in LOCKS:
                c.update(LOCKS[name][0])
        return c
    now, before = covered(locks), covered(previous or {})
    for f in before - now:
        out[f] = True
    for f in now:
        out[f] = False
    return out


_RTL_CHARS = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff\u200f\u202b\u202e\u2067]")


def has_rtl(text: str | None) -> bool:
    """True for text containing right-to-left script letters (Hebrew / Arabic / Syriac / Thaana / N'Ko ...) or RTL control marks."""
    return bool(text) and _RTL_CHARS.search(text) is not None


_ENTITY_KIND = {"bot_command": "command", "email": "email", "phone_number": "phone", "mention": "mention", "text_mention": "mention",
                "hashtag": "hashtag", "cashtag": "hashtag", "custom_emoji": "custom_emoji", "spoiler": "spoiler"}


def kinds_of(m) -> set[str]:
    """Message kinds present in a Telegram message (duck-typed: works with aiogram Message or a test stub)."""
    g = lambda a: getattr(m, a, None)  # noqa: E731
    k: set[str] = set()
    if g("text"):
        k.add("text")
    if g("photo"):
        k.add("photo")
    if g("video"):
        k.add("video")
    if g("audio"):
        k.add("audio")
    if g("document") and not g("animation"):
        k.add("document")
    if g("animation"):
        k.add("gif")
    st = g("sticker")
    if st:
        k.add("sticker")
        if getattr(st, "is_animated", False) or getattr(st, "is_video", False):
            k.add("animated_sticker")
    if g("voice"):
        k.add("voice")
    if g("video_note"):
        k.add("video_note")
    if g("poll"):
        k.add("poll")
    if g("contact"):
        k.add("contact")
    if g("location") or g("venue"):
        k.add("location")
    if g("dice"):
        k.add("dice")
    if g("game"):
        k.add("game")
    fo = g("forward_origin")
    if fo or g("forward_date"):
        k.add("forward")
        ft = getattr(fo, "type", None)
        if getattr(ft, "value", ft) == "channel":
            k.add("forward_channel")
    for e in list(g("entities") or ()) + list(g("caption_entities") or ()):
        et = getattr(e, "type", None)
        kind = _ENTITY_KIND.get(str(getattr(et, "value", et)))
        if kind:
            k.add(kind)
    if g("via_bot"):
        k.add("inline")
    if g("has_media_spoiler"):
        k.add("spoiler")
    if getattr(g("reply_markup"), "inline_keyboard", None):
        k.add("buttons")
    if has_rtl(g("text")) or has_rtl(g("caption")):
        k.add("rtl")
    return k


def locked_by(locks: dict[str, bool], kinds: set[str], has_link: bool) -> str | None:
    """Name of the first active lock that forbids this message (bot-side enforcement), else None."""
    kinds = set(kinds) | ({"link"} if has_link else set())
    for name, on in locks.items():
        if not on or name not in LOCKS:
            continue
        blocked = LOCKS[name][1]
        if "*" in blocked:
            if kinds:
                return name
        elif blocked & kinds:
            return name
    return None


# ---------------------------------------------------------------------------------------------- protection levels
PRESETS: dict[str, dict[str, Any]] = {
    "off": {"flood": {"on": False, "consec": 0}, "spam": {"on": False}, "antibot": {"on": False}, "antiforward": {"on": False},
            "antilink": {"on": False}, "antiraid": {"on": False}, "captcha": {"on": False}, "slowmode": 0},
    "low": {"flood": {"on": True, "limit": 10, "window": 10, "action": "mute", "duration": 300},
            "spam": {"on": True, "action": "delete"}, "antibot": {"on": True}},
    "medium": {"flood": {"on": True, "limit": 8, "window": 10, "action": "mute", "duration": 600},
               "spam": {"on": True, "action": "warn"}, "antibot": {"on": True}, "antilink": {"on": True, "action": "delete"},
               "captcha": {"on": True, "mode": "button"}, "antiraid": {"on": True, "joins": 8, "window": 30}},
    "high": {"flood": {"on": True, "limit": 6, "window": 10, "action": "mute", "duration": 1800},
             "spam": {"on": True, "dup_limit": 2, "action": "warn"}, "antibot": {"on": True},
             "antilink": {"on": True, "action": "warn"}, "antiforward": {"on": True, "action": "delete"},
             "captcha": {"on": True, "mode": "math"}, "antiraid": {"on": True, "joins": 5, "window": 30},
             "slowmode": 3},
}
LEVELS = tuple(PRESETS)


def legacy_suppressed(st: dict, kind: str) -> bool:
    """True only when the group wrote its OWN welcome / goodbye text and enabled it. Otherwise the bot's original greeting stays."""
    sec = st["goodbye" if kind == "leave" else "welcome"]
    return bool(sec["on"] and sec["text"])


def apply_preset(settings: dict, level: str) -> dict:
    out = deep_merge(deep_merge(settings, PRESETS["off"]), PRESETS[level])   # every level starts from "all off", so going high -> medium really drops the extras
    out["protection"] = level
    return out


def flood_active(st: dict) -> bool:
    """Anti-flood is active when EITHER rule is on (timer rule `on`, consecutive rule `consec` > 0)."""
    f = st.get("flood", {})
    return bool(f.get("on") or f.get("consec"))


def flood_punishment(f: dict) -> tuple[str, int | None]:
    """-> (action, duration seconds or None) exactly as enforcement will use them. tmute / tban always have a duration (default 1h);
    mute / ban use the stored duration when it is > 0 (older settings) and are permanent when it is 0; the other actions never have one."""
    act, dur = f.get("action", "mute"), int(f.get("duration") or 0)
    if act in ("tmute", "tban"):
        return act, dur or 3600
    if act in ("mute", "ban"):
        return act, dur or None
    return act, None


# ---------------------------------------------------------------------------------------------- night mode (pure)
IST_OFFSET = 5 * 3600 + 1800          # India has no daylight saving: a fixed UTC+5:30
NIGHT_START, NIGHT_END = 0, 7         # 12:00 AM (inclusive) to 07:00 AM (exclusive), IST
NIGHT_KINDS = frozenset({"sticker", "gif"})


def ist_parts(ts: float) -> tuple[int, int]:
    """(hour, minute) in IST for a UNIX timestamp."""
    t = int(ts) + IST_OFFSET
    return (t // 3600) % 24, (t // 60) % 60


def is_night(ts: float) -> bool:
    h, _ = ist_parts(ts)
    return NIGHT_START <= h < NIGHT_END


def night_blocks(kinds) -> bool:
    """True if a message made of these kinds is a sticker or a GIF (what night mode deletes)."""
    return bool(NIGHT_KINDS & set(kinds))


def next_night_change(ts: float) -> int:
    """Seconds until night mode next switches (on at 12 AM, off at 7 AM IST)."""
    t = int(ts) + IST_OFFSET
    day = t - t % 86400
    target = day + (NIGHT_END if is_night(ts) else 24 + NIGHT_START) * 3600
    return max(1, target - t)
