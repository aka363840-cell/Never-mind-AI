"""Word Drop picture - a small dark landscape card with liquid-chrome edges and only the word.

The reference style: black background, metallic liquid shapes at the sides, one big word in the middle. No badges,
no reward text, no round numbers - the caption in the chat carries all of that.
"""
from __future__ import annotations

import io
import math
import random
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

W, H = 960, 540
FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
FONTS = ("Poppins-Bold.ttf", "Inter-Bold.otf", "FreeSansBold.ttf")

# dark / mid / bright colours for the liquid-metal blobs
TINTS = (
    {"dark": (8, 10, 18), "mid": (92, 110, 150), "light": (245, 248, 255)},
    {"dark": (12, 8, 20), "mid": (120, 90, 160), "light": (250, 240, 255)},
    {"dark": (6, 12, 18), "mid": (80, 130, 160), "light": (235, 250, 255)},
    {"dark": (14, 10, 12), "mid": (140, 120, 130), "light": (255, 250, 245)},
)

_fonts: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    key = (name, size)
    if key not in _fonts:
        try:
            _fonts[key] = ImageFont.truetype(str(FONT_DIR / name), size)
        except Exception:
            try:
                _fonts[key] = ImageFont.load_default(size=size)
            except Exception:
                _fonts[key] = ImageFont.load_default()
    return _fonts[key]


def _lerp(a, b, t: float):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def _gradient(size: tuple[int, int], stops, diagonal: bool = True) -> Image.Image:
    sw, sh = 64, 64
    small = Image.new("RGB", (sw, sh))
    px = small.load()
    for y in range(sh):
        for x in range(sw):
            t = ((x + y) / (sw + sh - 2)) if diagonal else (y / (sh - 1))
            seg = t * (len(stops) - 1)
            i = min(int(seg), len(stops) - 2)
            px[x, y] = _lerp(stops[i], stops[i + 1], seg - i)
    return small.resize(size, Image.BICUBIC).convert("RGBA")


def _char_advance(font: ImageFont.FreeTypeFont, ch: str, spacing: float) -> float:
    return font.getlength(ch) + spacing


def _text_width(font: ImageFont.FreeTypeFont, text: str, spacing: float) -> float:
    if not text:
        return 0.0
    return sum(_char_advance(font, ch, spacing) for ch in text) - spacing


def _liquid_edge(img: Image.Image, side: str, rng: random.Random) -> None:
    """One continuous liquid-metal ribbon hugging the edge, plus a thinner second ribbon."""
    base = rng.randint(46, 92) if side == "left" else W - rng.randint(46, 92)
    amp = rng.randint(18, 46)
    phase = rng.uniform(0, math.tau)
    n = rng.randint(20, 26)
    main_r = rng.randint(38, 58)

    def ribbon(offset: float, radius: int, tint: dict) -> None:
        mask = Image.new("L", (W, H), 0)
        md = ImageDraw.Draw(mask)
        points = []
        for i in range(n):
            y = -70 + (H + 140) * i / (n - 1)
            x = base + offset + amp * math.sin(phase + i * 0.62) + rng.randint(-2, 2)
            r = max(16, int(radius + rng.randint(-5, 5) + 6 * math.sin(i * 0.9)))
            points.append((x, y, r))
            md.ellipse((x - r, y - r, x + r, y + r), fill=255)

        metal = _gradient((W, H), [tint["dark"], tint["mid"], tint["light"], tint["mid"], tint["dark"]])
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        layer.paste(metal, (0, 0), mask)

        streak = Image.new("L", (W, H), 0)
        sd = ImageDraw.Draw(streak)
        sd.line([(x - 7, y - 7) for x, y, _ in points], fill=255,
                width=max(3, int(radius * 0.34)), joint="curve")
        sd.line([(x - 13, y - 13) for x, y, _ in points], fill=255,
                width=max(2, int(radius * 0.16)), joint="curve")
        streak = ImageChops.multiply(streak, mask).filter(ImageFilter.GaussianBlur(4))
        hi = Image.new("RGBA", (W, H), (255, 255, 255, 0))
        hi.putalpha(streak.point(lambda v: int(v * 0.85)))
        layer.alpha_composite(hi)
        img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(0.9)))

    ribbon(0, main_r, rng.choice(TINTS))
    if rng.random() < 0.9:
        ribbon(34 if side == "left" else -34, rng.randint(20, 32), rng.choice(TINTS))


def _background(rng: random.Random) -> Image.Image:
    top = rng.choice(((7, 8, 12), (8, 9, 15), (10, 8, 14)))
    bottom = rng.choice(((16, 18, 26), (18, 16, 24), (14, 20, 26)))
    img = _gradient((W, H), [top, bottom])

    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((W * 0.18, H * 0.10, W * 0.82, H * 0.90),
                                 fill=rng.choice(((90, 110, 160, 26), (120, 90, 160, 24), (80, 130, 160, 22))))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(95)))

    noise = Image.effect_noise((W, H), 15)
    img.alpha_composite(Image.merge("RGBA", (noise, noise, noise, Image.new("L", (W, H), 11))))

    rad = Image.radial_gradient("L").resize((W, H))
    dark = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    dark.putalpha(rad.point(lambda v: int(v * 0.58)))
    img.alpha_composite(dark)
    return img


def _word_layer(text: str, font, spacing: float, c1, c2, glow) -> Image.Image:
    asc, desc = font.getmetrics()
    pad = 70
    size = (int(_text_width(font, text, spacing)) + pad * 2, asc + desc + pad * 2)
    mask = Image.new("L", size, 0)
    md = ImageDraw.Draw(mask)
    x = pad
    for ch in text:
        md.text((x, pad + asc), ch, font=font, fill=255, anchor="ls")
        x += _char_advance(font, ch, spacing)

    shadow = Image.new("RGBA", size, (0, 0, 0, 0))
    shadow.paste(Image.new("RGBA", size, (0, 0, 0, 190)), (0, 6), mask)
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    out.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(9)))

    halo = Image.new("RGBA", size, (0, 0, 0, 0))
    halo.paste(Image.new("RGBA", size, glow + (120,)), (0, 0), mask)
    out.alpha_composite(halo.filter(ImageFilter.GaussianBlur(24)))

    core = Image.new("RGBA", size, (0, 0, 0, 0))
    core.paste(_gradient(size, [c1, c2]), (0, 0), mask)
    out.alpha_composite(core)
    return out


def render(word: str, rng: random.Random | None = None) -> bytes:
    """JPEG bytes of a small dark card with liquid-chrome edges and the word in the middle."""
    rng = rng or random.SystemRandom()
    word = "".join(ch for ch in (word or "").upper() if ch.isalpha()) or "WORD"
    img = _background(rng)

    _liquid_edge(img, "left", rng)
    _liquid_edge(img, "right", rng)

    name = rng.choice(FONTS)
    size = 130
    spacing = size * 0.035
    while True:
        font = _font(name, size)
        if _text_width(font, word, spacing) <= W * 0.52 or size <= 46:
            break
        size -= 4
        spacing = size * 0.035

    layer = _word_layer(word, font, spacing, (255, 255, 255), (214, 224, 240), (150, 180, 230))
    img.alpha_composite(layer, (int(W / 2 - layer.width / 2), int(H / 2 - layer.height / 2)))

    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=90, optimize=True)
    return out.getvalue()
