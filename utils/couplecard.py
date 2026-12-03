"""The "couple of the day" poster (Pillow). Pure drawing: names, two round photos (bytes or None -> initials), a % and a date. -> JPEG bytes."""
from __future__ import annotations

import hashlib
import io
import math
import os
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont

_BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")
W, H = 900, 1200
_fonts: dict = {}


def _font(name: str, size: int):
    k = (name, size)
    if k not in _fonts:
        try:
            _fonts[k] = ImageFont.truetype(os.path.join(_BASE, name), size)
        except Exception:
            _fonts[k] = ImageFont.load_default()
    return _fonts[k]


def match_pct(a: int, b: int, day: str) -> int:
    """A stable 'compatibility' for the pair and the day (61-100, this is a game)."""
    h = hashlib.sha256(f"{min(a, b)}:{max(a, b)}:{day}".encode()).digest()
    return 61 + h[0] % 40


def _gradient() -> Image.Image:
    top, mid, bot = (38, 12, 64), (150, 36, 110), (255, 120, 120)
    im = Image.new("RGB", (W, H))
    px = im.load()
    for y in range(H):
        t = y / (H - 1)
        c = tuple(int((top[i] + (mid[i] - top[i]) * t / .55) if t < .55 else (mid[i] + (bot[i] - mid[i]) * (t - .55) / .45)) for i in range(3))
        for x in range(W):
            px[x, y] = c
    return im


def _fit(d: ImageDraw.ImageDraw, text: str, fname: str, size: int, maxw: int):
    while size > 18:
        f = _font(fname, size)
        if d.textlength(text, font=f) <= maxw:
            return f
        size -= 2
    return _font(fname, 18)


def _plain(s: str) -> str:
    out = "".join(ch for ch in (s or "") if ch.isprintable() and ord(ch) < 0x2E80 and not (0x1F000 <= ord(ch) <= 0x1FAFF) and not (0x2600 <= ord(ch) <= 0x27BF))
    return " ".join(out.split()) or "Someone"


def _photo(data: bytes | None, name: str, d: int) -> Image.Image:
    if data:
        try:
            im = Image.open(io.BytesIO(data)).convert("RGB")
            s = min(im.size)
            im = im.crop(((im.width - s) // 2, (im.height - s) // 2, (im.width + s) // 2, (im.height + s) // 2)).resize((d, d), Image.LANCZOS)
        except Exception:
            data = None
    if not data:
        from utils.avatars import initial_card
        im = Image.open(io.BytesIO(initial_card(_plain(name), d))).convert("RGB").resize((d, d), Image.LANCZOS)
    mask = Image.new("L", (d * 4, d * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, d * 4 - 1, d * 4 - 1), fill=255)
    out = Image.new("RGBA", (d, d))
    out.paste(im, (0, 0), mask.resize((d, d), Image.LANCZOS))
    return out


def _heart(d: ImageDraw.ImageDraw, cx: float, cy: float, s: float, fill):
    pts = []
    for i in range(0, 360, 4):
        t = math.radians(i)
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        pts.append((cx + x * s, cy + y * s))
    d.polygon(pts, fill=fill)


def render(a_name: str, b_name: str, a_img: bytes | None, b_img: bytes | None, pct: int, date_str: str, seed: int = 0) -> bytes:
    im = _gradient().convert("RGBA")
    rnd = random.Random(seed or 7)
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    for _ in range(46):                                           # soft bokeh lights
        x, y, r = rnd.randint(0, W), rnd.randint(0, H), rnd.randint(8, 46)
        g.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, rnd.randint(14, 40)))
    im = Image.alpha_composite(im, glow.filter(ImageFilter.GaussianBlur(5)))
    d = ImageDraw.Draw(im)
    for _ in range(40):                                           # tiny sparkles
        x, y, r = rnd.randint(20, W - 20), rnd.randint(20, H - 20), rnd.randint(2, 5)
        if 690 < y < 790 or 840 < y < 940:
            continue
        d.polygon([(x, y - r * 2), (x + r, y), (x, y + r * 2), (x - r, y)], fill=(255, 255, 255, rnd.randint(110, 230)))
    d.rounded_rectangle((34, 34, W - 34, H - 34), radius=46, outline=(255, 255, 255, 120), width=3)

    d.text((W / 2, 128), "COUPLE OF THE DAY", font=_font("Poppins-Bold.ttf", 54), fill=(255, 255, 255), anchor="mm")
    d.text((W / 2, 188), date_str, font=_font("Poppins-Regular.ttf", 28), fill=(255, 220, 232), anchor="mm")

    D = 300
    cy = 500
    for img, cx in ((_photo(a_img, a_name, D), 255), (_photo(b_img, b_name, D), W - 255)):
        ring = Image.new("RGBA", (D + 160, D + 160), (0, 0, 0, 0))
        ImageDraw.Draw(ring).ellipse((60, 60, D + 99, D + 99), fill=(255, 255, 255, 90))
        im.alpha_composite(ring.filter(ImageFilter.GaussianBlur(14)), (int(cx - D / 2 - 80), int(cy - D / 2 - 80)))
        d.ellipse((cx - D / 2 - 10, cy - D / 2 - 10, cx + D / 2 + 10, cy + D / 2 + 10), fill=(255, 255, 255))
        im.alpha_composite(img, (int(cx - D / 2), int(cy - D / 2)))
    d = ImageDraw.Draw(im)
    d.ellipse((W / 2 - 62, cy - 62, W / 2 + 62, cy + 62), fill=(255, 255, 255))
    _heart(d, W / 2, cy + 2, 3.1, (236, 52, 112))

    for name, cx in ((a_name, 255), (b_name, W - 255)):
        n = _plain(name)[:24]
        d.text((cx, 735), n, font=_fit(d, n, "Poppins-Bold.ttf", 44, 360), fill=(255, 255, 255), anchor="mm")

    d.rounded_rectangle((W / 2 - 170, 830, W / 2 + 170, 930), radius=50, fill=(255, 255, 255, 235))
    d.text((W / 2, 880), f"{pct}% match", font=_font("Poppins-Bold.ttf", 46), fill=(190, 30, 90), anchor="mm")
    d.text((W / 2, 1030), "made for each other", font=_font("Poppins-Medium.ttf", 34), fill=(255, 235, 242), anchor="mm")
    d.text((W / 2, 1090), "Ella", font=_font("Poppins-Bold.ttf", 30), fill=(255, 200, 220), anchor="mm")
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=90)
    return buf.getvalue()
