"""Quote stickers (/q) — QuotLy-style chat bubbles with Pillow → WebP/PNG.
Pure drawing; no Telegram I/O here.
"""
from __future__ import annotations

import colorsys
import io
import os
import random
import re
import unicodedata

from PIL import Image, ImageDraw, ImageFilter, ImageFont

_BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")

COLORS = {
    "red": "#e5393f", "blue": "#2f80ed", "green": "#27ae60", "yellow": "#f2c94c",
    "orange": "#f2994a", "purple": "#9b51e0", "pink": "#ff7eb6", "black": "#17171b",
    "white": "#f5f5f7", "gray": "#6b7280", "grey": "#6b7280", "teal": "#14b8a6",
    "cyan": "#22d3ee", "brown": "#8d6e63", "lavender": "#cbafff", "mint": "#7ee0b0",
    "dark": "#1c1b29", "indigo": "#5c6bc0", "violet": "#7c4dff", "lime": "#c6ff00",
    "amber": "#ffc107", "navy": "#1a237e", "maroon": "#880e4f", "olive": "#827717",
    "telegram": "#182533", "midnight": "#0b0f1a", "ocean": "#0c3b5c",
    "sunset": "#3b1d2f", "neon": "#0f0f1a", "slate": "#1e293b", "forest": "#0f2922",
    "rose": "#3b1524", "gold": "#2a2110", "transparent": "#000000",
}
DEFAULT_BG = "#182533"
_cache: dict = {}
_have: dict = {}
_NAME_PAL = [
    (238, 105, 105), (108, 173, 245), (110, 210, 160), (240, 185, 80),
    (186, 140, 255), (255, 140, 190), (100, 210, 210), (255, 160, 100),
    (160, 200, 100), (200, 140, 160),
]


def parse_color(tok: str) -> tuple[int, int, int] | None:
    t = tok.lower().strip()
    if t in ("random", "rand"):
        h, s, v = random.random(), random.uniform(0.40, 0.75), random.uniform(0.35, 0.75)
        return tuple(int(c * 255) for c in colorsys.hsv_to_rgb(h, s, v))
    hx = COLORS.get(t) or (t if re.fullmatch(r"#?[0-9a-fA-F]{6}|#?[0-9a-fA-F]{3}", t) else None)
    if not hx:
        return None
    hx = hx.lstrip("#")
    if len(hx) == 3:
        hx = "".join(c * 2 for c in hx)
    return tuple(int(hx[i:i + 2], 16) for i in (0, 2, 4))


def _font(name: str, size: int):
    k = (name, size)
    if k not in _cache:
        try:
            _cache[k] = ImageFont.truetype(os.path.join(_BASE, name), size)
        except Exception:
            _cache[k] = ImageFont.load_default()
    return _cache[k]


def _lum(c) -> float:
    return (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255


def _has(font, ch: str) -> bool:
    k = (id(font), ch)
    if k not in _have:
        try:
            _have[k] = ch.isspace() or bytes(font.getmask(ch)) != bytes(font.getmask("\uffff"))
        except Exception:
            _have[k] = False
    return _have[k]


class Stack:
    """Inter first; FreeSans / FreeSerif / DejaVu for Hindi, Cyrillic, symbols."""

    def __init__(self, main: str, size: int, bold: bool = False):
        order = [main]
        if bold:
            order += ["Inter-Bold.otf", "Poppins-Bold.ttf", "FreeSansBold.ttf"]
        order += ["FreeSans.ttf", "FreeSerif.ttf", "DejaVuMathTeXGyre.ttf", "DejaVuSans.ttf"]
        seen, fonts = set(), []
        for n in order:
            if n in seen:
                continue
            seen.add(n)
            fonts.append(_font(n, size))
        self.fonts = fonts

    def clean(self, text: str) -> str:
        out = []
        for c in text or "":
            if c in ("\n", "\t"):
                out.append("\n" if c == "\n" else " ")
                continue
            if not c.isprintable() and c not in ("\u200d", "\ufe0f", "\u20e3"):
                continue
            if any(_has(f, c) for f in self.fonts) or c in ("\u200d", "\ufe0f", "\u20e3"):
                out.append(c)
        return "".join(out)

    def _f(self, ch: str):
        return next((f for f in self.fonts if _has(f, ch)), self.fonts[0])

    def _runs(self, text: str):
        out: list[list] = []
        for c in text:
            f = self._f(c) if not c.isspace() or not out else out[-1][0]
            if out and out[-1][0] is f:
                out[-1][1] += c
            else:
                out.append([f, c])
        return out

    def length(self, text: str) -> float:
        return sum(f.getlength(t) for f, t in self._runs(text))

    def draw(self, d, xy, text: str, fill) -> None:
        x, y = xy
        for f, t in self._runs(text):
            d.text((x, y), t, font=f, fill=fill)
            x += f.getlength(t)


def _wrap(text: str, font: Stack, width: int) -> list[str]:
    lines: list[str] = []
    for para in (text or "").split("\n"):
        cur = ""
        for word in para.split(" "):
            while font.length(word) > width:
                k = max(1, int(len(word) * width / max(1, font.length(word))))
                if cur:
                    lines.append(cur)
                    cur = ""
                lines.append(word[:k])
                word = word[k:]
            trial = (cur + " " + word).strip()
            if font.length(trial) <= width:
                cur = trial
            else:
                if cur:
                    lines.append(cur)
                cur = word
        lines.append(cur)
    return lines or [""]


def _name_color(name: str, bg) -> tuple[int, int, int]:
    col = _NAME_PAL[sum(map(ord, name or "?")) % len(_NAME_PAL)]
    if _lum(bg) > 0.6:
        col = tuple(int(c * 0.55) for c in col)
    if abs(_lum(col) - _lum(bg)) < 0.25:
        return (20, 20, 24) if _lum(bg) > 0.6 else (245, 245, 250)
    return col


def _circle(av: bytes | None, name: str, size: int, tint) -> Image.Image:
    im = None
    if av:
        try:
            im = Image.open(io.BytesIO(av)).convert("RGB").resize((size, size), Image.LANCZOS)
        except Exception:
            im = None
    if im is None:
        im = Image.new("RGB", (size, size), tint)
        d = ImageDraw.Draw(im)
        ch = next(
            (c for c in unicodedata.normalize("NFKC", name or "?") if c.isalnum() and _has(_font("Poppins-Bold.ttf", 40), c)),
            "?",
        ).upper()
        d.text((size / 2, size / 2), ch, font=_font("Poppins-Bold.ttf", int(size * 0.48)), fill=(255, 255, 255), anchor="mm")
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask.resize((size, size), Image.LANCZOS))
    return out


def _thumb(photo: bytes | None, max_w: int, max_h: int = 320, crop: bool = False) -> Image.Image | None:
    if not photo:
        return None
    try:
        im = Image.open(io.BytesIO(photo)).convert("RGBA")
    except Exception:
        return None
    if crop:
        side = min(im.size)
        left = (im.size[0] - side) // 2
        top = (im.size[1] - side) // 2
        im = im.crop((left, top, left + side, top + side))
        im = im.resize((min(max_w, 320), min(max_w, 320)), Image.LANCZOS)
    else:
        im.thumbnail((max_w, max_h), Image.LANCZOS)
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.size[0] - 1, im.size[1] - 1), radius=18, fill=255)
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    return out


def render(
    items: list[dict],
    bg: tuple[int, int, int] | None = None,
    reply: dict | None = None,
    max_lines: int = 18,
    scale: float = 1.0,
    crop_media: bool = False,
    fmt: str = "webp",
) -> bytes:
    """items: [{name, text, avatar, username?, photo?, uid?}]; reply: {name, text}.
    fmt: 'webp' | 'png'. scale multiplies internal resolution before sticker fit.
    """
    bg = bg or parse_color(DEFAULT_BG)
    dark = _lum(bg) <= 0.55
    fg = (245, 247, 250) if dark else (22, 24, 28)
    sub = (170, 178, 190) if dark else (100, 108, 120)
    mute = (130, 140, 155) if dark else (120, 128, 140)
    bubble = tuple(min(255, max(0, int(c + (14 if dark else -10)))) for c in bg)
    panel = tuple(min(255, max(0, int(c * 0.92))) for c in bg)

    scale = max(0.5, min(4.0, float(scale or 1.0)))
    base = int(round(42 * scale))
    W = int(round(920 * scale))
    PAD = int(round(36 * scale))
    AV = int(round(88 * scale))
    f_t = Stack("Inter-Regular.otf", base)
    f_n = Stack("Inter-SemiBold.otf", int(round(36 * scale)), bold=True)
    f_u = Stack("Inter-Regular.otf", int(round(28 * scale)))
    f_s = Stack("Inter-Regular.otf", int(round(30 * scale)))
    tw = W - AV - PAD * 3 - int(16 * scale)
    lh = int(round(50 * scale))
    nh = int(round(42 * scale))
    uh = int(round(30 * scale))
    pad_in = int(round(28 * scale))

    blocks = []
    budget = max_lines
    prev_key = None
    for it in items:
        name = f_n.clean(it.get("name") or "User").strip() or "User"
        text = f_t.clean(it.get("text") or "").strip()
        uname = f_u.clean((it.get("username") or "").lstrip("@")).strip()
        photo = it.get("photo")
        if not text and not photo:
            text = "…"
        lines = _wrap(text, f_t, tw - 2 * pad_in) if text else []
        if len(lines) > budget:
            lines = lines[: max(1, budget)]
            if lines:
                lines[-1] = lines[-1].rstrip() + "…"
        budget = max(0, budget - max(1, len(lines) or 1))
        key = (it.get("uid") or name, name)
        head = key != prev_key
        prev_key = key
        nlines = _wrap(name, f_n, tw - 2 * pad_in)[:2]
        blocks.append((it, name, uname, lines, head, nlines, photo))

    rep_lines: list[str] = []
    if reply:
        rep_lines = _wrap(f_s.clean(reply.get("text") or "…").strip() or "…", f_s, tw - int(70 * scale))[:2]

    h = PAD + int(8 * scale)
    layout = []
    if reply:
        rh = int(28 * scale) + int(36 * scale) * max(1, len(rep_lines)) + int(20 * scale)
        layout.append(("reply", h, rh))
        h += rh + int(16 * scale)
    for it, name, uname, lines, head, nlines, photo in blocks:
        thumb = _thumb(photo, tw - 2 * pad_in, int(320 * scale), crop=crop_media) if photo else None
        ph = (thumb.size[1] + int(12 * scale)) if thumb else 0
        head_h = (nh * len(nlines) + (uh if uname else 0) + int(6 * scale)) if head else 0
        body_h = lh * max(1, len(lines)) if lines else 0
        bh = pad_in * 2 + head_h + body_h + ph
        layout.append(("msg", h, bh, it, name, uname, lines, head, nlines, thumb))
        h += bh + int(16 * scale)
    h += PAD - int(8 * scale)

    im = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((int(8 * scale), int(8 * scale), W - int(8 * scale), h - int(8 * scale)),
                        radius=int(40 * scale), fill=panel + (245,))

    x0 = PAD + AV + int(16 * scale)
    for ent in layout:
        if ent[0] == "reply":
            _, y, rh = ent
            d.rounded_rectangle((x0, y, W - PAD, y + rh), radius=int(22 * scale), fill=bubble + (160,))
            d.rounded_rectangle((x0 + int(12 * scale), y + int(14 * scale), x0 + int(18 * scale), y + rh - int(14 * scale)),
                                radius=int(3 * scale), fill=sub)
            rn = f_s.clean(reply.get("name") or "User")[:40]
            f_s.draw(d, (x0 + int(34 * scale), y + int(12 * scale)), rn, fg)
            for i, ln in enumerate(rep_lines):
                f_s.draw(d, (x0 + int(34 * scale), y + int(12 * scale) + int(36 * scale) * (i + 1)), ln, mute)
            continue

        _, y, bh, it, name, uname, lines, head, nlines, thumb = ent
        shadow = Image.new("RGBA", (W, h), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shadow)
        sd.rounded_rectangle((x0 + int(3 * scale), y + int(5 * scale), W - PAD + int(3 * scale), y + bh + int(5 * scale)),
                             radius=int(30 * scale), fill=(0, 0, 0, 55))
        shadow = shadow.filter(ImageFilter.GaussianBlur(max(2, int(6 * scale))))
        im.alpha_composite(shadow)
        d = ImageDraw.Draw(im)

        d.rounded_rectangle((x0, y, W - PAD, y + bh), radius=int(30 * scale), fill=bubble + (255,))
        ty = y + pad_in
        col = _name_color(name, bubble)
        if head:
            for nl in nlines:
                f_n.draw(d, (x0 + pad_in, ty), nl, col)
                ty += nh
            if uname:
                f_u.draw(d, (x0 + pad_in, ty), f"@{uname}", mute)
                ty += uh
            ty += int(4 * scale)
            im.alpha_composite(_circle(it.get("avatar"), name, AV, col), (PAD, y + int(4 * scale)))
            d = ImageDraw.Draw(im)
        if thumb is not None:
            im.alpha_composite(thumb, (x0 + pad_in, ty))
            ty += thumb.size[1] + int(10 * scale)
            d = ImageDraw.Draw(im)
        for ln in lines:
            f_t.draw(d, (x0 + pad_in, ty), ln, fg)
            ty += lh

    max_side = 512 if fmt == "webp" else max(512, int(512 * min(scale, 2.5)))
    fit = min(max_side / W, max_side / max(1, h))
    if fit < 1.0 or fmt == "webp":
        fit = min(512 / W, 512 / max(1, h))
        im = im.resize((max(1, int(W * fit)), max(1, int(h * fit))), Image.LANCZOS)
    elif fit != 1.0:
        im = im.resize((max(1, int(W * fit)), max(1, int(h * fit))), Image.LANCZOS)

    buf = io.BytesIO()
    if fmt == "png":
        im.save(buf, "PNG", optimize=True)
    else:
        im.save(buf, "WEBP", quality=95, method=6)
    return buf.getvalue()
