"""Pick the real best Instagram stream (ported idea from the reel_ripper add-on, only this part).

Instagram offers several streams per reel and some progressive MP4s come with NO metadata (no size, codec or bitrate). A selector that ranks by
metadata can never choose them, but they are often H.264 at a HIGHER bitrate than the DASH rungs. We probe those few unknown streams with ffprobe
(a few hundred KB each), rank every stream honestly (resolution, then playable codec, then bitrate) and return a yt-dlp format selector.
Pure functions, no network except the ffprobe probe; any failure returns None and the normal quality ladder in services/insta.py is used.
Off with DL_IG_SNIFF=0."""
from __future__ import annotations

import json
import os
import shutil
import subprocess

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def enabled() -> bool:
    return os.environ.get("DL_IG_SNIFF", "1").strip().lower() not in ("0", "false", "no", "off") and bool(shutil.which("ffprobe"))


def sniff(url: str) -> dict:
    cmd = ["ffprobe", "-v", "error", "-rw_timeout", "15000000", "-show_entries", "stream=codec_type,codec_name,width,height:format=duration,bit_rate",
           "-of", "json", "-headers", f"User-Agent: {UA}\r\nAccept-Language: en-US,en;q=0.9\r\n", url]
    try:
        return json.loads(subprocess.run(cmd, capture_output=True, timeout=45).stdout or b"{}")
    except Exception:
        return {}


def enrich(formats: list[dict], limit: int = 4, probe=sniff) -> None:
    """Fill in missing width / height / codec / bitrate of the streams that came without any."""
    seen, todo = set(), []
    for f in formats:
        if f.get("width") and f.get("height") and f.get("vcodec") not in (None, "none"):
            continue
        u = f.get("url")
        if u and u not in seen:
            seen.add(u)
            todo.append(f)
    for f in todo[:limit]:
        data = probe(f["url"])
        streams = data.get("streams") or []
        v = next((s for s in streams if s.get("codec_type") == "video"), None)
        a = next((s for s in streams if s.get("codec_type") == "audio"), None)
        if not v:
            continue
        f["width"] = int(v.get("width") or 0) or f.get("width")
        f["height"] = int(v.get("height") or 0) or f.get("height")
        f["vcodec"] = v.get("codec_name") or f.get("vcodec")
        f["acodec"] = (a or {}).get("codec_name") or f.get("acodec")
        br = (data.get("format") or {}).get("bit_rate")
        if br:
            f["tbr"] = float(br) / 1000


def _score(f: dict) -> tuple:
    w, h = int(f.get("width") or 0), int(f.get("height") or 0)
    vc = (f.get("vcodec") or "").lower()
    rank = 3 if ("avc" in vc or "h264" in vc or not vc) else 2 if ("hev" in vc or "h265" in vc) else 1 if ("vp9" in vc or "vp09" in vc) else 0 if "av01" in vc else 2
    return (1 if h and w else 0, h, w, rank, 1 if (f.get("acodec") or "none") != "none" else 0, float(f.get("tbr") or f.get("vbr") or 0))


def plan(info: dict, max_height: int = 0, probe=sniff) -> tuple[str, str] | None:
    """(yt-dlp format selector, description) for the best stream, or None when nothing sensible was found."""
    fmts = [f for f in (info.get("formats") or []) if isinstance(f, dict) and f.get("url") and f.get("format_id")]
    if not fmts:
        return None
    enrich(fmts, probe=probe)
    vids = [f for f in fmts if (f.get("vcodec") or "none") != "none"]
    auds = [f for f in fmts if (f.get("acodec") or "none") != "none" and (f.get("vcodec") or "none") == "none"]
    if max_height:
        vids = [f for f in vids if not f.get("height") or int(f["height"]) <= max_height] or vids
    if not vids:
        return None
    vids.sort(key=_score, reverse=True)
    best = vids[0]
    desc = f"{best.get('width')}x{best.get('height')} {best.get('vcodec')}"
    if (best.get("acodec") or "none") != "none":
        return str(best["format_id"]), desc                      # picture + sound in one file
    if not auds:
        prog = [f for f in vids if (f.get("acodec") or "none") != "none"]
        return (str(prog[0]["format_id"]), desc) if prog else None   # never hand out a silent file when a sounding one exists
    auds.sort(key=lambda f: float(f.get("abr") or f.get("tbr") or 0), reverse=True)
    return f"{best['format_id']}+{auds[0]['format_id']}", desc + " + audio"
