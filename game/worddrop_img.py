"""Word Drop picture - a glossy, randomly themed card that shows the word to guess (pure Pillow).

Every render picks a different palette, background pattern and decoration layout, so a chat never sees the same card
twice. Returns PNG bytes; the caller falls back to plain text if Pillow or a font is unavailable.
"""
from __future__ import annotations

import io
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1350
FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"

THEMES = (
    {"bg": ((13, 17, 43), (52, 25, 102), (10, 92, 138)), "glow": ((99, 102, 241), (236, 72, 153), (14, 165, 233)),
     "accent": (250, 204, 21), "word": ((255, 255, 255), (186, 230, 253))},
    {"bg": ((31, 12, 38), (111, 22, 74), (190, 54, 54)), "glow": ((244, 63, 94), (251, 146, 60), (168, 85, 247)),
     "accent": (253, 224, 71), "word": ((255, 255, 255), (254, 215, 170))},
    {"bg": ((6, 30, 32), (10, 74, 66), (17, 120, 100)), "glow": ((16, 185, 129), (45, 212, 191), (132, 204, 22)),
     "accent": (253, 224, 71), "word": ((255, 255, 255), (167, 243, 208))},
    {"bg": ((16, 18, 27), (36, 38, 58), (58, 42, 88)), "glow": ((148, 163, 184), (129, 140, 248), (244, 114, 182)),
     "accent": (250, 204, 21), "word": ((255, 255, 255), (226, 232, 240))},
    {"bg": ((8, 22, 54), (11, 58, 120), (6, 112, 168)), "glow": ((56, 189, 248), (59, 130, 246), (165, 243, 252)),
     "accent": (253, 224, 71), "word": ((255, 255, 255), (186, 230, 253))},
    {"bg": ((40, 16, 8), (112, 45, 18), (190, 96, 30)), "glow": ((251, 146, 60), (250, 204, 21), (244, 63, 94)),
     "accent": (254, 240, 138), "word": ((255, 255, 255), (254, 215, 170))},
    {"bg": ((20, 8, 44), (78, 20, 120), (150, 40, 150)), "glow": ((168, 85, 247), (236, 72, 153), (99, 102, 241)),
     "accent": (253, 224, 71), "word": ((255, 255, 255), (233, 213, 255))},
    {"bg": ((8, 28, 20), (20, 70, 40), (70, 120, 30)), "glow": ((74, 222, 128), (163, 230, 53), (45, 212, 191)),
     "accent": (254, 240, 138), "word": ((255, 255, 255), (217, 249, 157))},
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
    """Smooth multi-stop gradient, built tiny and scaled up (fast, no numpy)."""
    sw, sh = 96, 96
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
    return font.getlength(ch) + spacing + (spacing * 2.2 if ch == " " else 0)


def _text_width(font: ImageFont.FreeTypeFont, text: str, spacing: float) -> float:
    if not text:
        return 0.0
    return sum(_char_advance(font, ch, spacing) for ch in text) - spacing


def _draw_spaced(d: ImageDraw.ImageDraw, xy, text: str, font, spacing: float, fill, anchor: str = "lm") -> None:
    x, y = xy
    if anchor.startswith("m"):
        x -= _text_width(font, text, spacing) / 2
    for ch in text:
        d.text((x, y), ch, font=font, fill=fill, anchor=anchor)
        x += _char_advance(font, ch, spacing)


def _text_layer(text: str, font, spacing: float, c1, c2, glow, blur: int = 20) -> Image.Image:
    asc, desc = font.getmetrics()
    pad = 80
    size = (int(_text_width(font, text, spacing)) + pad * 2, asc + desc + pad * 2)
    mask = Image.new("L", size, 0)
    md = ImageDraw.Draw(mask)
    x = pad
    for ch in text:
        md.text((x, pad + asc), ch, font=font, fill=255, anchor="ls")
        x += _char_advance(font, ch, spacing)
    grad = _gradient(size, [c1, c2])
    core = Image.new("RGBA", size, (0, 0, 0, 0))
    core.paste(grad, (0, 0), mask)
    halo = Image.new("RGBA", size, (0, 0, 0, 0))
    halo.paste(Image.new("RGBA", size, glow + (190,)), (0, 0), mask)
    halo = halo.filter(ImageFilter.GaussianBlur(blur))
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    out.alpha_composite(halo)
    out.alpha_composite(core)
    return out


def _diamond(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill, outline=None) -> None:
    pts = [(cx - r * 0.72, cy - r * 0.42), (cx + r * 0.72, cy - r * 0.42), (cx + r, cy - r * 0.02),
           (cx, cy + r), (cx - r, cy - r * 0.02)]
    d.polygon(pts, fill=fill, outline=outline)
    d.line((cx - r * 0.72, cy - r * 0.42, cx, cy + r), fill=outline or fill, width=max(1, int(r * 0.05)))
    d.line((cx + r * 0.72, cy - r * 0.42, cx, cy + r), fill=outline or fill, width=max(1, int(r * 0.05)))
    d.line((cx - r, cy - r * 0.02, cx + r, cy - r * 0.02), fill=outline or fill, width=max(1, int(r * 0.05)))


def _star(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill) -> None:
    k = r * 0.22
    d.polygon([(cx, cy - r), (cx + k, cy - k), (cx + r, cy), (cx + k, cy + k),
               (cx, cy + r), (cx - k, cy + k), (cx - r, cy), (cx - k, cy - k)], fill=fill)


def _pill(img: Image.Image, xy, text: str, font, spacing: float, fill, text_fill, pad=(30, 16)) -> None:
    d = ImageDraw.Draw(img)
    tw = _text_width(font, text, spacing)
    asc, desc = font.getmetrics()
    th = asc + desc
    x, y = xy
    box = (x, y, x + tw + pad[0] * 2, y + th + pad[1] * 2)
    d.rounded_rectangle(box, radius=(box[3] - box[1]) // 2, fill=fill)
    _draw_spaced(d, (x + pad[0], y + pad[1] + asc), text, font, spacing, text_fill, anchor="ls")


def _background(theme, rng: random.Random) -> Image.Image:
    img = _gradient((W, H), theme["bg"])
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for _ in range(3):
        c = rng.choice(theme["glow"])
        r = rng.randint(240, 520)
        cx, cy = rng.randint(0, W), rng.randint(0, H)
        gd.ellipse((cx - r, cy - r, cx + r, cy + r), fill=c + (rng.randint(45, 80),))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(130)))

    pattern = rng.choice(("lines", "dots", "rings"))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    pd = ImageDraw.Draw(layer)
    if pattern == "lines":
        step = rng.choice((54, 66, 78))
        for i in range(-H, W, step):
            pd.line((i, 0, i + H, H), fill=(255, 255, 255, 12), width=1)
    elif pattern == "dots":
        step = rng.choice((44, 52, 60))
        for y in range(0, H, step):
            for x in range(0, W, step):
                pd.ellipse((x, y, x + 2, y + 2), fill=(255, 255, 255, 26))
    else:
        for _ in range(7):
            r = rng.randint(90, 320)
            cx, cy = rng.randint(0, W), rng.randint(0, H)
            pd.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(255, 255, 255, 18), width=2)
    img.alpha_composite(layer)

    rad = Image.radial_gradient("L").resize((W, H))
    dark = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    dark.putalpha(rad.point(lambda v: int(v * 0.42)))
    img.alpha_composite(dark)

    noise = Image.effect_noise((W, H), 22)
    img.alpha_composite(Image.merge("RGBA", (noise, noise, noise, Image.new("L", (W, H), 15))))
    return img


def _panel(img: Image.Image, box, radius: int, theme, rng: random.Random) -> None:
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((box[0] + 8, box[1] + 26, box[2] + 8, box[3] + 26),
                                             radius=radius, fill=(0, 0, 0, 150))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(46)))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle(box, radius=radius, fill=(255, 255, 255, 18))
    d.rounded_rectangle(box, radius=radius, outline=(255, 255, 255, 52), width=2)
    d.rounded_rectangle((box[0] + 1, box[1] + 1, box[2] - 1, box[3] - 1), radius=radius - 1,
                        outline=theme["accent"] + (55,), width=1)
    img.alpha_composite(layer)


def _decorate(img: Image.Image, theme, rng: random.Random) -> None:
    d = ImageDraw.Draw(img)
    for _ in range(rng.randint(5, 9)):
        c = rng.choice((theme["accent"], (255, 255, 255), rng.choice(theme["glow"])))
        _star(d, rng.randint(70, W - 70), rng.randint(70, H - 70), rng.randint(5, 15), c + (rng.randint(110, 210),))
    for _ in range(rng.randint(2, 4)):
        r = rng.randint(4, 10)
        cx, cy = rng.randint(70, W - 70), rng.randint(70, H - 70)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=rng.choice(theme["glow"]) + (140,))


def render(word: str, round_no: int = 1, reward: int = 100, interval_h: float = 2,
           rng: random.Random | None = None) -> bytes:
    """PNG bytes of a Word Drop card. Every call looks different (theme + layout + decoration)."""
    rng = rng or random.SystemRandom()
    word = "".join(ch for ch in (word or "").upper() if ch.isalpha()) or "WORD"
    theme = rng.choice(THEMES)
    img = _background(theme, rng)
    d = ImageDraw.Draw(img)

    d.rounded_rectangle((38, 38, W - 38, H - 38), radius=54, outline=(255, 255, 255, 40), width=2)
    d.rounded_rectangle((50, 50, W - 50, H - 50), radius=46, outline=theme["accent"] + (60,), width=1)
    _decorate(img, theme, rng)

    small = _font("Inter-SemiBold.otf", 25)
    _pill(img, (76, 88), "WORD DROP", small, 5, (0, 0, 0, 110), (255, 255, 255, 235), (26, 14))
    rnd = f"ROUND {max(1, int(round_no))}"
    tw = _text_width(small, rnd, 3)
    _pill(img, (W - 76 - tw - 52, 88), rnd, small, 3, (0, 0, 0, 100), theme["accent"] + (255,), (26, 14))

    panel = rng.random() < 0.72
    top, bottom = 292, 944
    if panel:
        _panel(img, (78, top, W - 78, bottom), 62, theme, rng)

    label_font = _font("Inter-SemiBold.otf", 27)
    _draw_spaced(d, (W / 2, top + 74), "FIRST CORRECT ANSWER WINS", label_font, 6,
                 theme["accent"] + (240,), anchor="mm")

    size = 208
    spacing = size * 0.055
    while True:
        wf = _font("Poppins-Bold.ttf", size)
        if _text_width(wf, word, spacing) <= (W - 78 * 2 - 110) or size <= 84:
            break
        size -= 6
        spacing = size * 0.055
    wlayer = _text_layer(word, wf, spacing, theme["word"][0], theme["word"][1], theme["accent"])
    img.alpha_composite(wlayer, (int(W / 2 - wlayer.width / 2), int((top + bottom) / 2 - wlayer.height / 2)))

    meta = _font("Inter-SemiBold.otf", 24)
    _draw_spaced(d, (W / 2, bottom - 66), f"{len(word)} LETTERS", meta, 6, (255, 255, 255, 170), anchor="mm")

    # ---------------- reward badge
    num_font = _font("Poppins-Bold.ttf", 168)
    rlayer = _text_layer(f"{int(reward):,}", num_font, 2, (255, 255, 255), theme["accent"], theme["accent"], blur=26)
    rx = int(W / 2 - rlayer.width / 2 + 46)
    ry = int(1052 - rlayer.height / 2)
    img.alpha_composite(rlayer, (rx, ry))
    _diamond(d, W / 2 - 158, 1044, 50, theme["accent"] + (255,), (255, 255, 255, 230))

    tag = _font("Inter-SemiBold.otf", 38)
    _draw_spaced(d, (W / 2, 1166), "DIAMONDS", tag, 12, (255, 255, 255, 240), anchor="mm")
    sub = _font("Poppins-Medium.ttf", 31)
    _draw_spaced(d, (W / 2, 1228), "TYPE THE WORD IN THE CHAT", sub, 3, (255, 255, 255, 190), anchor="mm")
    foot = _font("Inter-Regular.otf", 22)
    _draw_spaced(d, (W / 2, 1284), f"NEW WORD EVERY {interval_h:g} HOURS", foot, 5, (255, 255, 255, 120), anchor="mm")

    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=92, optimize=True)
    return out.getvalue()
