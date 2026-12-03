"""Download one public Instagram video with yt-dlp (best effort: Instagram often blocks server IPs or asks for a login)."""
from __future__ import annotations

import asyncio
import os
import tempfile

MAX_BYTES = 49 * 1024 * 1024               # Telegram bots can upload up to 50 MB


class InstaError(Exception):
    pass


def _download(url: str, folder: str) -> str:
    try:
        import yt_dlp
    except ImportError:
        raise InstaError("The downloader isn't installed on this server.")
    opts = {"outtmpl": os.path.join(folder, "v.%(ext)s"), "format": "best[ext=mp4][filesize<49M]/best[ext=mp4]/best", "noplaylist": True,
            "quiet": True, "no_warnings": True, "max_filesize": MAX_BYTES, "socket_timeout": 20, "retries": 1}
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            y.download([url])
    except Exception as e:
        raise InstaError(str(e)[:200])
    files = [f for f in os.listdir(folder) if f.startswith("v.")]
    if not files:
        raise InstaError("nothing was downloaded")
    path = os.path.join(folder, files[0])
    if os.path.getsize(path) > MAX_BYTES:
        raise InstaError("the video is bigger than 50 MB")
    return path


async def fetch(url: str, folder: str) -> str:
    return await asyncio.wait_for(asyncio.to_thread(_download, url, folder), 90)


def tmpdir() -> str:
    return tempfile.mkdtemp(prefix="insta_")
