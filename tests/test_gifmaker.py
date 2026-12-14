import asyncio
import os
import shutil
import subprocess

import pytest

from utils import gifmaker


def test_empty_input_is_rejected():
    assert asyncio.run(gifmaker.video_to_gif(b"")) is None


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg")
def test_video_becomes_a_gif(tmp_path):
    src = os.path.join(tmp_path, "in.mp4")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=size=320x240:rate=30:duration=2", "-pix_fmt", "yuv420p", src], check=True)
    with open(src, "rb") as f:
        out = asyncio.run(gifmaker.video_to_gif(f.read()))
    assert out and out[:6] in (b"GIF87a", b"GIF89a") and len(out) <= 8 * 1024 * 1024
