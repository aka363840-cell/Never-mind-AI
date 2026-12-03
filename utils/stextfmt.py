"""Pure image helpers for /stext: write text on a sticker (Pillow; ffmpeg + rlottie only for animated stickers).

- static WebP/PNG/JPEG: Pillow draws the text and returns a PNG.
- animated TGS (Lottie): rlottie renders the frames, Pillow draws the text, ffmpeg encodes a WebM sticker.
- video WebM: ffmpeg overlays a transparent text picture and re-encodes a WebM sticker.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path

_FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
SIZE = 512
_MAX_BYTES = 480_000
_CRF_STEPS = (24, 28, 32, 36)          # best quality first; step up only when the sticker would be too big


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


def _draw(img, text: str, color: str, pos: str):
    """Write `text` on a copy of `img` (no background box) at top / middle / bottom."""
    from PIL import ImageDraw, ImageFont

    img = img.convert("RGBA")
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
    block_h = line_h * len(lines)
    y = margin if pos == "top" else (h - margin - block_h if pos == "bottom" else (h - block_h) // 2)
    fill = (0, 0, 0, 255) if color == "black" else (255, 255, 255, 255)
    stroke_fill = (255, 255, 255, 255) if color == "black" else (0, 0, 0, 255)
    stroke = max(1, size // 20)
    for i, line in enumerate(lines):
        lw = draw.textlength(line, font=font)
        draw.text(((w - lw) / 2, y + i * line_h), line, font=font,
                  fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
    return img


def render_image(data: bytes, text: str, color: str, pos: str) -> bytes:
    """Static sticker picture -> PNG bytes with the text drawn on it."""
    from PIL import Image

    out = BytesIO()
    _draw(Image.open(BytesIO(data)), text, color, pos).save(out, "PNG")
    return out.getvalue()


def to_webp(png: bytes) -> bytes:
    """Re-encode the rendered PNG as a WebP sticker, staying under Telegram's 512 KB limit when possible."""
    from PIL import Image

    img = Image.open(BytesIO(png)).convert("RGBA")
    out = BytesIO()
    for kw in ({"lossless": True}, {"quality": 95}, {"quality": 90}, {"quality": 80}):
        out = BytesIO()
        img.save(out, "WEBP", **kw)
        if len(out.getvalue()) <= _MAX_BYTES:
            return out.getvalue()
    return out.getvalue()


# ------------------------------------------------------------------ animated
def _ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def _probe_size(ffmpeg: str, path: str) -> tuple[int, int] | None:
    ffprobe = shutil.which("ffprobe") or os.path.join(os.path.dirname(ffmpeg), "ffprobe")
    try:
        r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", path],
                           capture_output=True, text=True, timeout=20)
        w, h = r.stdout.strip().split("x")
        return int(w), int(h)
    except Exception:
        return None


def _encode_frames(ffmpeg: str, tmpdir: str, fps: int, out: str) -> bytes:
    pattern = os.path.join(tmpdir, "f_%04d.png")
    for crf in _CRF_STEPS:
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-framerate", str(fps), "-i", pattern,
                        "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0",
                        "-b:v", "0", "-crf", str(crf), "-t", "3", "-an", out],
                       check=True, timeout=120)
        if os.path.getsize(out) <= _MAX_BYTES:
            break
    return open(out, "rb").read()


def render_tgs(data: bytes, text: str, color: str, pos: str) -> bytes | None:
    """Animated TGS (Lottie) -> WebM sticker bytes, or None when rlottie / ffmpeg is unavailable."""
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        return None
    try:
        from PIL import Image
        from rlottie_python import LottieAnimation
    except Exception:
        return None
    tmpdir = tempfile.mkdtemp()
    try:
        tgs_path = os.path.join(tmpdir, "in.tgs")
        with open(tgs_path, "wb") as f:
            f.write(data)
        anim = LottieAnimation.from_tgs(tgs_path)
        total = anim.lottie_animation_get_totalframe()
        fps = anim.lottie_animation_get_framerate() or 30
        step = max(1, round(fps / 30))                      # render at most ~30 fps
        max_frames = min(total, int(fps * 3) + 1)           # Telegram: max 3 seconds
        n = 0
        for i in range(0, max_frames, step):
            frame = anim.render_pillow_frame(frame_num=i)
            if frame.size != (SIZE, SIZE):
                frame = frame.resize((SIZE, SIZE), Image.LANCZOS)
            _draw(frame, text, color, pos).save(os.path.join(tmpdir, f"f_{n:04d}.png"))
            n += 1
        if n == 0:
            return None
        return _encode_frames(ffmpeg, tmpdir, max(1, round(fps / step)), os.path.join(tmpdir, "out.webm"))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def render_webm(data: bytes, text: str, color: str, pos: str) -> bytes | None:
    """Video WebM sticker -> WebM sticker bytes with the text, or None when ffmpeg is unavailable."""
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        return None
    from PIL import Image

    tmpdir = tempfile.mkdtemp()
    try:
        inp = os.path.join(tmpdir, "in.webm")
        with open(inp, "wb") as f:
            f.write(data)
        w, h = _probe_size(ffmpeg, inp) or (SIZE, SIZE)
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        _draw(overlay, text, color, pos).save(os.path.join(tmpdir, "t.png"))
        out = os.path.join(tmpdir, "out.webm")
        for crf in _CRF_STEPS:
            subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-c:v", "libvpx-vp9", "-i", inp,
                            "-i", os.path.join(tmpdir, "t.png"),
                            "-filter_complex", "[0:v][1:v]overlay=0:0:format=auto",
                            "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0",
                            "-b:v", "0", "-crf", str(crf), "-t", "3", "-an", out],
                           check=True, timeout=120)
            if os.path.getsize(out) <= _MAX_BYTES:
                break
        return open(out, "rb").read()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
