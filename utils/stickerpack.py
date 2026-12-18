"""Pure helpers for /kang: pack names, emoji parsing, image -> 512px PNG."""
from __future__ import annotations

import io
import re

FMT_LETTER = {"static": "s", "animated": "a", "video": "v"}
MAX_PER_PACK = {"static": 120, "animated": 120, "video": 50}
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿\U0001F1E6-\U0001F1FF©®‼⁉™ℹ↔-↙↩↪⌚⌛⌨⏏⏩-⏳⏸-⏺Ⓜ▪▫▶◀◻-◾⤴⤵⬅-⬇〰〽㊗㊙]")


def pack_name(uid: int, fmt: str, n: int, bot_username: str) -> str:
    """Telegram: letters/digits/underscore, starts with a letter, ends with _by_<botusername> (lowercase here)."""
    return f"e{uid}_{FMT_LETTER[fmt]}{n}_by_{bot_username.lower()}"[:64]


def clone_name(uid: int, n: int, bot_username: str) -> str:
    """Name of a /clonepack copy: e<uid>_c<n>_by_<bot> (own letter, so /kang never adds into a clone)."""
    return f"e{uid}_c{n}_by_{bot_username.lower()}"[:64]


def next_clone_index(packs: list[dict]) -> int:
    nums = [int(m.group(1)) for p in packs for m in [re.search(r"_c(\d+)_by_", p.get("n", ""))] if m]
    return max(nums, default=0) + 1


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


def to_square512(data: bytes) -> bytes:
    """Any image -> exactly 512x512 PNG with transparent padding (sendSticker's static sticker rule)."""
    from PIL import Image
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    k = 512 / max(im.size)                                   # fill the 512 box (small pictures were left small with big empty borders)
    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    canvas.paste(im, ((512 - im.width) // 2, (512 - im.height) // 2), im)
    out = io.BytesIO()
    canvas.save(out, "PNG")
    return out.getvalue()


def to_sticker_webp(data: bytes) -> bytes:
    """512x512 WebP for sendSticker; WebP keeps photos under Telegram's 512 KB sticker limit."""
    from PIL import Image
    im = Image.open(io.BytesIO(to_square512(data))).convert("RGBA")
    out = io.BytesIO()
    im.save(out, "WEBP", lossless=True, method=6)             # perfect quality when it fits (graphics, cut-outs)
    if len(out.getvalue()) <= 512 * 1024:
        return out.getvalue()
    for quality in (98, 94, 90, 84, 78, 70, 60):
        out = io.BytesIO()
        im.save(out, "WEBP", quality=quality, method=6)
        if len(out.getvalue()) <= 512 * 1024:
            return out.getvalue()
    return out.getvalue()


def to_webp_static(data: bytes) -> bytes:
    """Static sticker: PNG with the longer side exactly 512 (Telegram accepts PNG/WebP; PNG keeps the transparency)."""
    return to_png512(data)


async def to_video_sticker(data: bytes, suffix: str = ".mp4") -> bytes | None:
    """Any short video / GIF / webm -> a Telegram video sticker (WebM VP9, no audio, max 3 s, 30 fps, longer side 512, under 256 KB).
    Needs ffmpeg; returns None when ffmpeg is missing or the result cannot be made small enough."""
    import asyncio
    import os
    import shutil
    import tempfile
    if not shutil.which("ffmpeg"):
        return None
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "in" + suffix), os.path.join(d, "out.webm")
        with open(src, "wb") as f:
            f.write(data)
        for crf, fps in ((24, 30), (28, 30), (32, 30), (36, 30), (40, 24), (46, 20)):               # try a little smaller each time
            vf = f"fps={fps},scale='if(gt(iw,ih),512,-2)':'if(gt(iw,ih),-2,512)':flags=lanczos,format=yuva420p"
            cmd = ["ffmpeg", "-y", "-v", "error", "-t", "3", "-i", src, "-an", "-vf", vf, "-c:v", "libvpx-vp9", "-b:v", "0",
                   "-crf", str(crf), "-pix_fmt", "yuva420p", "-auto-alt-ref", "0", dst]
            try:
                proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                await asyncio.wait_for(proc.wait(), 60)
            except Exception:
                return None
            if proc.returncode == 0 and os.path.exists(dst):
                out = open(dst, "rb").read()
                if 0 < len(out) <= 256 * 1024:
                    return out
        return None
