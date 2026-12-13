"""/q quote card (Pillow only) and the /kang video helper."""
import asyncio
import os
import io
import shutil

import pytest
from PIL import Image

from utils import quotecard as q
from utils import stickerpack as SP


def _img(w=400, h=300, c=(200, 80, 80)):
    b = io.BytesIO(); Image.new("RGB", (w, h), c).save(b, "JPEG"); return b.getvalue()


def _open(data):
    return Image.open(io.BytesIO(data))


def test_entities_use_utf16_offsets():
    text = "😍 bold x"                       # the emoji is 2 UTF-16 units, so "bold" starts at offset 3
    styles, custom = q._char_styles(text, [("bold", 3, 4)])
    assert styles[2:6] == ["b"] * 4 and styles[0] == "" and not custom


def test_tokens_split_words_emoji_and_newlines():
    tk = q._tokens("hi 😍\nyo", [])
    assert [t[0] for t in tk] == ["w", "s", "e", "n", "w"]


def test_full_card_is_a_512_transparent_sticker_with_every_part():
    items = [
        {"uid": 1, "name": "Ella", "text": "Hello 😍 bold code https://x.y हिंदी", "ents": [("bold", 8, 4), ("code", 13, 4), ("url", 18, 10)],
         "reply": {"name": "Prem", "text": "kya haal hai " * 8}, "media": {"kind": "photo", "img": _img()}},
        {"uid": 1, "name": "Ella", "text": "second"},
        {"uid": 2, "name": "Bob", "text": "", "media": {"kind": "sticker", "img": _img()}},
        {"uid": 3, "name": "Cat", "text": "x" * 3000},
    ]
    out = q.render(items)
    im = _open(out)
    assert im.format == "WEBP" and max(im.size) == 512
    assert im.convert("RGBA").getpixel((0, 0))[3] == 0                      # transparent outside the bubbles
    png = _open(q.render(items, fmt="png", scale=2))
    assert png.format == "PNG" and max(png.size) > 512


def test_bad_inputs_never_crash():
    q.render([{"name": "", "text": "", "media": {"kind": "photo", "img": b"not an image"}, "reply": {"name": "", "text": ""}}])
    q.render([{"name": "A", "text": "ok", "ents": [("bold", 99, 5), ("custom_emoji", 0, 2, b"junk")]}])


def test_color_flags():
    assert q.parse_color("red") and q.parse_color("#cbafff") and q.parse_color("random") and q.parse_color("nonsense") is None


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg")
def test_gif_becomes_a_video_sticker():
    import subprocess, tempfile, os
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:duration=5", "-pix_fmt", "yuv420p", p], check=True)
        out = asyncio.run(SP.to_video_sticker(open(p, "rb").read(), ".mp4"))
    assert out and len(out) <= 256 * 1024 and out[:4] == b"\x1a\x45\xdf\xa3"          # WebM header


def test_fancy_names_keep_their_letters():
    st = q.Stack("Inter-SemiBold.otf", 34, bold=True)
    assert st.clean("ＲＥＮ") == "REN"                                    # full-width -> plain letters
    assert st.clean("ꌗꀤ꒓") != ""                                         # rare scripts fall back to Unifont instead of vanishing
    assert q._tokens("Ren 🦋", [])[-1][0] == "e"
    q.render([{"uid": 1, "name": "𝓢𝓮𝓻𝓮𝓷 ✦ 🦋 अगस्त्य ♡", "text": "hi"}])


def test_deleted_messages_are_detected_from_the_telegram_error():
    import re as _re
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "handlers", "quote.py"), encoding="utf-8").read()
    ns: dict = {}
    start = src.index("_GONE = ("); end = src.index("async def _exists(")
    exec(src[start:end], ns)
    gone = ns["is_gone"]
    assert gone("Telegram server says - Bad Request: message to react not found")
    assert gone("Bad Request: MESSAGE_ID_INVALID")
    assert not gone("Bad Request: REACTION_INVALID") and not gone("Forbidden: bot was kicked") and not gone("")
    assert "_live_after(bot, m.chat.id, src.message_id, m.message_id, n - 1)" in src
