"""Pure helpers (no aiogram / database imports): durations, HTML escaping, templates, welcome buttons."""
from __future__ import annotations

import html
import re

MAX_DURATION = 3 * 365 * 86400            # 3 years: longer than that is "permanent" in practice
_UNITS = {"s": 1, "sec": 1, "m": 60, "min": 60, "h": 3600, "hr": 3600, "d": 86400, "w": 604800, "mo": 2592000, "y": 31536000}
_DUR_FULL = re.compile(r"(?:\d{1,6}(?:mo|min|sec|hr|s|m|h|d|w|y))+")
_DUR_PART = re.compile(r"(\d{1,6})(mo|min|sec|hr|s|m|h|d|w|y)")


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=False)


def parse_duration(tok: str) -> int | None:
    """'30m' / '2h' / '1d12h' / '1w' -> seconds. Anything else (plain numbers, words) -> None."""
    tok = (tok or "").strip().lower()
    if not tok or not _DUR_FULL.fullmatch(tok):
        return None
    total = sum(int(n) * _UNITS[u] for n, u in _DUR_PART.findall(tok))
    return min(total, MAX_DURATION) if total > 0 else None


def fmt_duration(sec: int | float | None) -> str:
    if sec is None:
        return "permanent"
    sec = int(sec)
    if sec <= 0:
        return "0s"
    parts = []
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        q, sec = divmod(sec, size)
        if q:
            parts.append(f"{q}{unit}")
    return " ".join(parts[:3])


def mention(uid: int, name: str | None) -> str:
    return f'<a href="tg://user?id={int(uid)}">{esc((name or str(uid))[:64])}</a>'


def clip(s: str | None, n: int) -> str:
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


_VAR = re.compile(r"\{(\w+)\}")


def render(tpl: str, **vals: str) -> str:
    """{first} {last} {fullname} {username} {mention} {id} {chatid} {chatname} {count} {botuser} ... Unknown {words} stay as typed.
    Values must already be HTML-escaped by the caller. Deliberately NOT str.format (admin text may contain braces)."""
    return _VAR.sub(lambda m: str(vals[m.group(1)]) if m.group(1) in vals else m.group(0), tpl or "")


_BTN = re.compile(r"\[([^\]\n]{1,40})\]\(buttonurl://([^)\s]{3,300})\)")
_BTN_OPT = re.compile(r"(?i):(same|primary|success|danger)$")
BUTTON_STYLES = ("primary", "success", "danger")          # Telegram's own button colours (blue / green / red)


def extract_buttons_styled(text: str) -> tuple[str, list[list[tuple[str, str, str | None]]]]:
    """Rose-style buttons: [Label](buttonurl://example.com)
    Options go at the very end of the link, in any order: ':same' = put it on the previous row,
    ':primary' / ':success' / ':danger' = blue / green / red button.   e.g. [Site](buttonurl://https://x.org:same:primary)
    -> (text without the buttons, rows of (label, url, style | None))."""
    rows: list[list[tuple[str, str, str | None]]] = []

    def repl(m: re.Match) -> str:
        label, url = m.group(1), m.group(2)
        same, style = False, None
        while True:                                          # peel the trailing options off the url (ports are digits, so never confused)
            om = _BTN_OPT.search(url)
            if not om or len(url) <= len(om.group(0)) + 2:
                break
            opt = om.group(1).lower()
            if opt == "same":
                same = True
            elif style is None:
                style = opt
            url = url[: om.start()]
        if not re.match(r"(?i)^(https?://|tg://)", url):
            url = "https://" + url
        if same and rows and len(rows[-1]) < 3:
            rows[-1].append((label, url, style))
        else:
            rows.append([(label, url, style)])
        return ""

    clean = _BTN.sub(repl, text or "")
    return clean.strip(), rows[:8]


def extract_buttons(text: str) -> tuple[str, list[list[tuple[str, str]]]]:
    """Same as extract_buttons_styled but rows hold (label, url) only (kept for older callers / tests)."""
    clean, rows = extract_buttons_styled(text)
    return clean, [[(t, u) for t, u, _ in row] for row in rows]


def strip_command(html_text: str) -> str:
    """Remove the leading '/cmd@bot ' (or '!cmd' / '.cmd') from a message's html_text."""
    return re.sub(r"^\s*[/!.]\w+(?:@\w+)?\s*", "", html_text or "", count=1).strip()


def short_id(n: int) -> str:
    return f"{int(n):d}"


async def edit_in_place(msg, text: str, kb=None) -> None:
    """Edit a bot message to a new page. A text message: edit_text. A video/photo message (the /start card): edit its caption in place
    (<= 1024 chars), otherwise replace it with a text message. Never raises."""
    from aiogram.exceptions import TelegramBadRequest
    try:
        await msg.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
        return
    except TelegramBadRequest as e:
        err = str(e).lower()
        if "not modified" in err:
            return
        if "no text in the message" not in err:
            return
    except Exception:
        return
    try:
        if len(text) <= 1000:
            await msg.edit_caption(caption=text, reply_markup=kb)
            return
        await msg.delete()
        await msg.answer(text, reply_markup=kb)
    except Exception:
        pass


# ---------------------------------------------------------------------------------------------- clean-command (pure decision)
CLEAN_MODES = ("off", "all", "admin", "users")
_CMD_START = re.compile(r"^\s*([/!.])(\w{1,64})(?:@(\w{3,64}))?(?:\s|$)")


def command_in(text: str | None) -> tuple[str, str, str | None] | None:
    """'/ban@MyBot x' -> ('/', 'ban', 'mybot'); plain text -> None.  Prefix, lower-cased name, lower-cased @bot (or None)."""
    mt = _CMD_START.match(text or "")
    if not mt:
        return None
    return mt.group(1), mt.group(2).lower(), (mt.group(3) or "").lower() or None


def should_clean_command(mode: str, sender_is_staff: bool) -> bool:
    """/cleancommand all -> every command · admin -> only admin / mod commands · users -> only regular members' commands."""
    if mode == "all":
        return True
    if mode == "admin":
        return bool(sender_is_staff)
    if mode == "users":
        return not sender_is_staff
    return False
