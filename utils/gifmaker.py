"""Video / animated file -> GIF with ffmpeg (no API, no AI)."""
from __future__ import annotations

import asyncio
import os
import shutil
import tempfile


async def video_to_gif(data: bytes, suffix: str = ".mp4", max_seconds: int = 6,
                       max_bytes: int = 8 * 1024 * 1024) -> bytes | None:
    """Return a looping GIF, or None when ffmpeg is missing / the clip cannot be made small enough."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not data:
        return None
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "in" + suffix), os.path.join(d, "out.gif")
        with open(src, "wb") as f:
            f.write(data)
        for width, fps, colors in ((720, 20, 256), (540, 16, 256), (480, 12, 192), (360, 10, 128), (320, 8, 64)):      # best quality first, smaller only if the file is too big
            vf = (f"fps={fps},"
                  f"scale='if(gt(iw,ih),min({width},iw),-2)':'if(gt(iw,ih),-2,min({width},ih))':flags=lanczos,"
                  f"split[s0][s1];[s0]palettegen=max_colors={colors}:stats_mode=diff[p];[s1][p]paletteuse=dither=sierra2_4a:diff_mode=rectangle")
            cmd = [ffmpeg, "-y", "-v", "error", "-t", str(max_seconds), "-i", src,
                   "-vf", vf, "-loop", "0", dst]
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                await asyncio.wait_for(proc.wait(), 60)
            except Exception:
                return None
            if proc.returncode == 0 and os.path.exists(dst):
                with open(dst, "rb") as f:
                    out = f.read()
                if 0 < len(out) <= max_bytes:
                    return out
        return None
