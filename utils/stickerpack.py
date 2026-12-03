"""Pure helpers for /kang: pack names, emoji parsing, image -> 512px PNG."""
from __future__ import annotations

import io
import re

FMT_LETTER = {"static": "s", "animated": "a", "video": "v"}
MAX_PER_PACK = {"static": 120, "animated": 120, "video": 50}
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿\U0001F1E6-\U0001F1FF]")


def pack_name(uid: int, fmt: str, n: int, bot_username: str) -> str:
    """Telegram: letters/digits/underscore, starts with a letter, ends with _by_<botusername> (lowercase here)."""
    return f"e{uid}_{FMT_LETTER[fmt]}{n}_by_{bot_username.lower()}"[:64]


def next_index(packs: list[dict], fmt: str) -> int:
    """Next free pack number for a format (survives deleted packs)."""
    nums = [int(m.group(1)) for p in packs if p.get("f") == fmt for m in [re.search(r"_[sav](\d+)_by_", p.get("n", ""))] if m]
    return max(nums, default=0) + 1


def pick_emoji(arg: str, fallback: str = "🙂") -> str:
    """Up to 5 emoji from the command text, else the fallback."""
    found = _EMOJI.findall(arg or "")
    return "".join(found[:5]) or fallback


def clean_title(t: str, default: str) -> str:
    t = " ".join((t or "").split())[:60]
    return t or default[:60]


def to_png512(data: bytes) -> bytes:
    """Any image -> PNG whose longer side is 512 (Telegram's sticker rule). Transparent background kept."""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im = im.convert("RGBA")
    w, h = im.size
    k = 512 / max(w, h)
    im = im.resize((max(1, round(w * k)), max(1, round(h * k))), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()
