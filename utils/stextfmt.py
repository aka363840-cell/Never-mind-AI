"""Pure image helpers for /stext: draw text on a sticker picture (Pillow only, no Telegram)."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path

_FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"


def pick_font() -> Path:
    for name in ("Poppins-Bold.ttf", "Inter-Bold.otf", "DejaVuSans.ttf"):
        p = _FONT_DIR / name
        if p.exists():
            return p
    return _FONT_DIR / "DejaVuSans.ttf"


def _wrap(draw, text: str, font, max_w: float) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if not cur or draw.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def render(data: bytes, text: str, pos: str) -> bytes:
    """Draw `text` on the sticker image `data` (WEBP/JPEG/PNG) at top/middle/bottom. -> PNG bytes."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.open(BytesIO(data)).convert("RGBA")
    w, h = img.size
    draw = ImageDraw.Draw(img)
    margin = max(8, w // 16)
    max_w = w - 2 * margin
    font_path = str(pick_font())
    size = max(14, h // 6)
    font = ImageFont.truetype(font_path, size)
    lines = [text]
    while size >= 12:
        font = ImageFont.truetype(font_path, size)
        lines = _wrap(draw, text, font, max_w)
        if len(lines) <= 3 and all(draw.textlength(line, font=font) <= max_w for line in lines):
            break
        size -= 2
    if len(lines) > 3:
        lines = lines[:3]
        lines[-1] = (lines[-1][:-1] + "…") if lines[-1] else "…"
    line_h = size + max(2, size // 6)
    block_w = max((draw.textlength(line, font=font) for line in lines), default=0)
    block_h = line_h * len(lines)
    y = margin if pos == "top" else (h - margin - block_h if pos == "bottom" else (h - block_h) // 2)
    pad = max(6, size // 4)
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rounded_rectangle([(w - block_w) / 2 - pad, y - pad, (w + block_w) / 2 + pad, y + block_h + pad],
                         radius=pad, fill=(0, 0, 0, 150))
    img = Image.alpha_composite(img, overlay)
    draw = ImageDraw.Draw(img)
    stroke = max(1, size // 14)
    for i, line in enumerate(lines):
        lw = draw.textlength(line, font=font)
        draw.text(((w - lw) / 2, y + i * line_h), line, font=font,
                  fill=(255, 255, 255, 255), stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
    buf = BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def to_webp(png: bytes) -> bytes:
    """Re-encode the rendered PNG as a WebP sticker, staying under Telegram's 512 KB limit when possible."""
    from PIL import Image

    img = Image.open(BytesIO(png)).convert("RGBA")
    out = BytesIO()
    for kw in ({"lossless": True}, {"quality": 90}, {"quality": 80}):
        out = BytesIO()
        img.save(out, "WEBP", **kw)
        if len(out.getvalue()) <= 480_000:
            return out.getvalue()
    return out.getvalue()
