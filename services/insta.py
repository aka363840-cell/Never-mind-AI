"""Download a public post / reel / video from Instagram, YouTube, Facebook, Pinterest, TikTok or X.

Several engines are tried in turn until one works (no site offers a free key-less official API, and big sites block cloud IPs at times):
  1. yt-dlp            - handles most sites. Env: YTDLP_COOKIES (Netscape cookies text) and YTDLP_PROXY (e.g. a residential proxy) make Instagram / YouTube
                         far more reliable from a datacenter IP; curl_cffi (installed) lets it impersonate a browser; YouTube is retried with other player clients
  2. Instagram embed   - the public embed page of a post
  3. cobalt            - only when COBALT_API_URL (and optionally COBALT_API_KEY) are set: your own / an allowed cobalt instance
  4. page meta tags    - og:video / og:image of the public page (works for Pinterest, many Facebook posts)
Best effort: the post must be public."""
from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass

import aiohttp

from utils.insta import instagram_code

log = logging.getLogger(__name__)
MAX_MINUTES = max(1, int(os.environ.get("DL_MAX_MINUTES", "20") or 20))      # longest video that is downloaded (DL_MAX_MINUTES)
MAX_BYTES = 49 * 1024 * 1024               # Telegram bots can upload up to 50 MB
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif_"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".gif"}
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
FB_UA = "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"


class InstaError(Exception):
    pass


class TooLong(InstaError):
    """The video is longer than the cap (DL_MAX_MINUTES): no engine is tried after this."""


class NoAudio(InstaError):
    """Every way yt-dlp has was tried and the video still has no sound. The (silent) result rides along as a last resort."""
    def __init__(self, media: list):
        super().__init__("the video has no audio track")
        self.media = media


@dataclass
class Media:
    path: str
    kind: str          # "video" | "photo"


def tmpdir() -> str:
    return tempfile.mkdtemp(prefix="dl_")


def _kind(path: str) -> str:
    return "photo" if os.path.splitext(path)[1].lower() in (".jpg", ".jpeg", ".png", ".webp") else "video"


# ------------------------------------------------------------------------------------------------ engine 1: yt-dlp
_BOT_CHECK = ("not a bot", "sign in to confirm", "confirm you", "login required", "rate-limit reached", "requires login", "cookies")
# YouTube player clients that currently work from datacenter IPs without a PO token (tried in turn only when the default client is blocked)
YT_CLIENT_SETS = (["android_vr"], ["tv", "web_safari"], ["mweb"])


def _clean_err(e: Exception) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "").strip()


def _friendly(msg: str) -> str:
    """Turn yt-dlp's 'prove you are not a bot' / login walls into one short line that tells the owner what to do."""
    low = msg.lower()
    if "not a bot" in low or "sign in to confirm" in low:
        return "the site asked the server to prove it is not a bot (owner: set YTDLP_COOKIES or YTDLP_PROXY)"
    if any(k in low for k in ("login required", "rate-limit reached", "requires login", "log in")):
        return "the site wants a login (owner: set YTDLP_COOKIES with a throw-away account's cookies)"
    return msg[:160]


HEIGHTS = (1080, 720, 480, 360)           # HD first; a lower step is used only when the file would not fit Telegram's 50 MB bot limit


def _fmt(h: int) -> str:
    """Best picture up to h pixels high, merged with the best audio. H.264 + AAC (plays inline everywhere in Telegram) is tried first, then any mp4, then anything.
    The last two steps use '<=?' so formats with an unknown height still match (Facebook's sd/hd files have none)."""
    return (f"bv*[height<={h}][vcodec^=avc1]+ba[ext=m4a]/bv*[height<={h}][ext=mp4]+ba[ext=m4a]/bv*[height<={h}]+ba/b[height<={h}][ext=mp4]/b[height<={h}]"
            f"/bv*[height<=?{h}]+ba/b[height<=?{h}]" + ("/b" if h == HEIGHTS[-1] else ""))


def _too_long_filter(info, *, incomplete=False):
    d = (info or {}).get("duration")
    if d and d > MAX_MINUTES * 60:
        return f"too long ({int(d // 60)} min)"
    return None


def _opts(folder: str, extractor_args: dict | None = None, height: int = HEIGHTS[0]) -> dict:
    opts = {"outtmpl": os.path.join(folder, "y%(autonumber)s.%(ext)s"), "noplaylist": True, "quiet": True, "no_warnings": True,
            "max_filesize": MAX_BYTES, "socket_timeout": 20, "retries": 1, "extractor_retries": 2, "concurrent_fragment_downloads": 4,
            "format": _fmt(height), "merge_output_format": "mp4", "match_filter": _too_long_filter}
    if extractor_args:
        opts["extractor_args"] = extractor_args
    runtimes = {n: {} for n in ("deno", "node", "bun") if shutil.which(n)}      # YouTube needs a JS runtime (deno comes from requirements.txt)
    if runtimes:
        opts["js_runtimes"] = runtimes
    proxy = os.environ.get("YTDLP_PROXY", "").strip()
    if proxy:
        opts["proxy"] = proxy
    try:                                                              # browser impersonation (curl_cffi) gets Instagram / TikTok past their bot checks
        import curl_cffi  # noqa: F401
        from yt_dlp.networking.impersonate import ImpersonateTarget
        opts["impersonate"] = ImpersonateTarget("chrome")
    except Exception:
        pass
    cookies = os.environ.get("YTDLP_COOKIES", "").strip()
    if cookies:
        cf = os.path.join(folder, "cookies.txt")
        with open(cf, "w") as f:
            f.write(cookies if cookies.startswith("#") else "# Netscape HTTP Cookie File\n" + cookies)
        opts["cookiefile"] = cf
    return opts


def _done(folder: str) -> list[str]:
    """Finished output files only: not .part files and not the separate video/audio streams (y00001.f137.mp4) left behind by an aborted merge."""
    return [f for f in sorted(os.listdir(folder)) if f.startswith("y") and not f.endswith((".part", ".txt", ".json", ".ytdl")) and not re.search(r"\.f\d+\.", f)]


def _wipe(folder: str) -> None:
    for f in os.listdir(folder):
        if f.startswith("y"):
            os.remove(os.path.join(folder, f))


def _has_audio(path: str) -> bool | None:
    """True / False, or None when it can't be told (no ffmpeg, unreadable)."""
    ff = shutil.which("ffmpeg")
    if not ff:
        return None
    try:
        info = subprocess.run([ff, "-hide_banner", "-i", path], capture_output=True, text=True, timeout=20).stderr
    except Exception:
        return None
    if "Video:" not in info:
        return None
    return "Audio:" in info


def _mux(video: str, audio: str, out: str) -> bool:
    ff = shutil.which("ffmpeg")
    if not ff:
        return False
    r = subprocess.run([ff, "-y", "-v", "error", "-i", video, "-i", audio, "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", "-shortest", "-movflags", "+faststart", out],
                       capture_output=True, text=True, timeout=60)
    return r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 0


def _fix_audio(yt_dlp, url: str, folder: str, ea: dict | None, video: str) -> bool:
    """The file yt-dlp picked has no sound (some sites / IPs list the picture and the audio as separate streams and the pick lands on the picture only).
    1) fetch the best audio-only stream and mux it in; 2) else try the formats that carry picture + sound together."""
    try:
        with yt_dlp.YoutubeDL({**_opts(folder, ea), "skip_download": True, "format": None}) as y:
            fmts = (y.extract_info(url, download=False) or {}).get("formats") or []
    except Exception as e:
        log.info("audio fix: no format list (%s)", str(e)[:100])
        return False
    log.info("audio fix: formats %s", [(f.get("format_id"), f.get("vcodec"), f.get("acodec"), f.get("height")) for f in fmts][:14])
    real = lambda c: bool(c) and c != "none"
    # 1) audio-only stream + mux
    if any(real(f.get("acodec")) and not real(f.get("vcodec")) for f in fmts):
        try:
            o = _opts(folder, ea)
            o.update({"format": "ba/bestaudio", "outtmpl": os.path.join(folder, "a%(autonumber)s.%(ext)s"), "merge_output_format": None})
            with yt_dlp.YoutubeDL(o) as y:
                y.download([url])
            aud = [f for f in sorted(os.listdir(folder)) if f.startswith("a") and not f.endswith((".part", ".ytdl"))]
            if aud:
                out = video.rsplit(".", 1)[0] + "_m.mp4"
                if _mux(video, os.path.join(folder, aud[0]), out):
                    os.replace(out, video)
                    log.info("audio fix: muxed the separate audio stream")
                    return True
        except Exception as e:
            log.info("audio fix: audio-only failed (%s)", str(e)[:100])
    # 2) formats that already carry both
    both = sorted((f for f in fmts if real(f.get("vcodec")) and real(f.get("acodec"))), key=lambda f: -(f.get("height") or 0))
    # Instagram's plain progressive mp4 files (formats "0","1","2": codecs unknown to yt-dlp) are picture + sound in one file
    unknown = [f for f in fmts if not real(f.get("vcodec")) and not real(f.get("acodec")) and not f.get("height") and f.get("url")]
    for f in (both + unknown)[:4]:
        try:
            _wipe(folder)
            o = _opts(folder, ea)
            o["format"] = str(f["format_id"])
            with yt_dlp.YoutubeDL(o) as y:
                y.download([url])
            made = _done(folder)
            if made and _has_audio(os.path.join(folder, made[0])):
                return True
        except Exception as e:
            log.info("audio fix: format %s failed (%s)", f.get("format_id"), str(e)[:80])
    return False


def _ytdlp(url: str, folder: str) -> list[Media]:
    try:
        import yt_dlp
    except ImportError:
        raise InstaError("yt-dlp is not installed")
    attempts: list[dict | None] = [None]
    if re.search(r"(?:youtube\.com|youtu\.be)", url, re.I):
        attempts += [{"youtube": {"player_client": c}} for c in YT_CLIENT_SETS]
    last, ok_ea = "", None
    for h in HEIGHTS:                                                 # 1080p first, then lower only when the result is too big for Telegram
        too_big = False
        for ea in attempts:
            try:
                with yt_dlp.YoutubeDL(_opts(folder, ea, h)) as y:
                    y.download([url])
                last, ok_ea = "", ea
                break
            except Exception as e:
                last = _clean_err(e)
                low = last.lower()
                if "larger than" in low or "max-filesize" in low:
                    too_big = True                                    # this height is too big: try the next lower one
                    break
                if not any(k in low for k in _BOT_CHECK + ("requested format", "not available", "403", "forbidden")):
                    break                                             # a real error (private, removed ...): another client will not help
                log.info("yt-dlp attempt %s blocked: %s", ea, last[:100])
        if not last:
            made = _done(folder)
            if not made:
                try:                                                  # nothing came down: was it the length cap?
                    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True, "skip_download": True}) as y:
                        d = (y.extract_info(url, download=False) or {}).get("duration")
                    if d and d > MAX_MINUTES * 60:
                        raise TooLong(f"the video is {int(d // 60)} min long - the limit is {MAX_MINUTES} min")
                except TooLong:
                    raise
                except Exception:
                    pass
            if not made or any(os.path.getsize(os.path.join(folder, f)) > MAX_BYTES for f in made):
                _wipe(folder)                                         # too big for Telegram (yt-dlp skips such a download without raising): go lower
                last, too_big = "larger than max-filesize", True
                if h == HEIGHTS[-1]:
                    break
            else:
                break
        if not too_big:
            break
    if last:
        raise InstaError("yt-dlp: " + ("the video is too big for Telegram's 50 MB limit even at low quality" if "larger than" in last else _friendly(last)))
    out = [Media(os.path.join(folder, f), _kind(f)) for f in _done(folder)]
    if not out:
        raise InstaError("yt-dlp: nothing downloaded")
    for m in out:
        if m.kind == "video" and _has_audio(m.path) is False and not _fix_audio(yt_dlp, url, folder, ok_ea, m.path):
            out = [Media(os.path.join(folder, f), _kind(f)) for f in _done(folder)] or out
            raise NoAudio(out)
    return out[:5]


# ------------------------------------------------------------------------------------------------ http helpers
async def _save(s: aiohttp.ClientSession, url: str, folder: str, stem: str, headers: dict | None = None) -> Media:
    async with s.get(url, headers=headers or {"User-Agent": UA}) as r:
        if r.status != 200:
            raise InstaError(f"file HTTP {r.status}")
        ctype = (r.headers.get("Content-Type") or "").split(";")[0].lower()
        ext = {"video/mp4": ".mp4", "video/webm": ".webm", "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}.get(ctype)
        if ext is None:
            tail = os.path.splitext(url.split("?")[0])[1].lower()
            ext = tail if tail in PHOTO_EXT | VIDEO_EXT else ".mp4"
        path, size = os.path.join(folder, stem + ext), 0
        with open(path, "wb") as f:
            async for chunk in r.content.iter_chunked(256 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise InstaError("bigger than 50 MB")
                f.write(chunk)
    return Media(path, _kind(path))


def _session() -> aiohttp.ClientSession:
    return aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40))


def _unescape(u: str) -> str:
    return html.unescape(u.replace("\\u0026", "&").replace("\\/", "/").replace("\\u002F", "/"))


# ------------------------------------------------------------------------------------------------ engine 2: instagram embed
async def _insta_embed(url: str, folder: str) -> list[Media]:
    code = instagram_code(url)
    if not code:
        raise InstaError("not an Instagram post link")
    async with _session() as s:
        async with s.get(f"https://www.instagram.com/p/{code}/embed/captioned/", headers={"User-Agent": UA}) as r:
            if r.status != 200:
                raise InstaError(f"embed HTTP {r.status}")
            page = await r.text()
        m = re.search(r'"video_url"\s*:\s*"([^"]+)"', page) or re.search(r'<video[^>]+src="([^"]+)"', page)
        if m:
            return [await _save(s, _unescape(m.group(1)), folder, "e1")]
        m = re.search(r'"display_url"\s*:\s*"([^"]+)"', page) or re.search(r'class="EmbeddedMediaImage"[^>]+src="([^"]+)"', page)
        if m:
            return [await _save(s, _unescape(m.group(1)), folder, "e1")]
    raise InstaError("embed page has no media (private post, or Instagram blocked the server)")


# ------------------------------------------------------------------------------------------------ engine 2b: link-preview mirrors
async def _mirror(url: str, folder: str) -> list[Media]:
    """ddinstagram.com / kkinstagram.com serve the reel's video in their preview tags to link-preview bots (the trick Discord/Telegram embeds use)."""
    code = instagram_code(url)
    if not code:
        raise InstaError("not an Instagram post link")
    kind = "reel" if "/reel" in url else "p"
    bot_ua = "TelegramBot (like TwitterBot)"
    errs: list[str] = []
    async with _session() as s:
        for host in ("kkinstagram.com", "ddinstagram.com"):
            try:
                async with s.get(f"https://{host}/{kind}/{code}/", headers={"User-Agent": bot_ua, "Accept-Language": "en"}, allow_redirects=False) as r:
                    if r.status != 200:
                        errs.append(f"{host} HTTP {r.status}")
                        continue
                    page = await r.text(errors="ignore")
                v = _meta(page, "og:video:secure_url", "og:video:url", "og:video", "twitter:player:stream")
                if v:
                    v = v if v.startswith("http") else f"https://{host}{v}"
                    return [await _save(s, v, folder, "m1", {"User-Agent": bot_ua})]
                errs.append(f"{host}: no video in page")
            except (InstaError, aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                errs.append(f"{host}: {(str(e) or type(e).__name__)[:50]}")
    raise InstaError("; ".join(errs) or "no mirror answered")


# ------------------------------------------------------------------------------------------------ engine 2c: Apify actor (optional, APIFY_TOKEN)
APIFY_ACTOR = os.environ.get("APIFY_ACTOR", "convertfleetdotonline~video-downloader").strip()
_URL_KEYS = ("downloadUrl", "download_url", "videoUrl", "video_url", "fileUrl", "file_url", "mediaUrl", "url", "link")


def _apify_pick(item) -> str | None:
    """The download link inside one dataset item (the Actor's output field names are not documented, so look at the likely ones first)."""
    if not isinstance(item, dict):
        return None
    for k, v in item.items():                                     # the Actor's field: best_combined_... (video + audio together)
        if k.startswith("best_combined") and isinstance(v, str) and v.startswith("http"):
            return v
    for k in _URL_KEYS:
        v = item.get(k)
        if isinstance(v, str) and v.startswith("http"):
            return v
    for v in item.values():
        if isinstance(v, str) and v.startswith("http") and re.search(r"\.(mp4|webm|mkv|mov|m4a|mp3|jpg|jpeg|png)(\?|$)|apify|googleusercontent|storage", v, re.I):
            return v
        if isinstance(v, dict):
            got = _apify_pick(v)
            if got:
                return got
    return None


_apify_off: dict[str, float] = {}        # token -> time until which it is skipped (its monthly credit is used up / it is refused)


def _apify_tokens() -> list[str]:
    """APIFY_TOKENS (comma / space / newline separated) and/or the single APIFY_TOKEN."""
    raw = os.environ.get("APIFY_TOKENS", "") + "," + os.environ.get("APIFY_TOKEN", "")
    out: list[str] = []
    for t in re.split(r"[\s,;]+", raw):
        t = t.strip().strip('"').strip("'")
        if t and t not in out:
            out.append(t)
    return out


async def _apify(url: str, folder: str) -> list[Media]:
    tokens = _apify_tokens()
    if not tokens:
        raise InstaError("apify not configured")
    body = {"videoUrls": [url], "proxyConfiguration": {"useApifyProxy": True}, "cookies": os.environ.get("APIFY_COOKIES", "")}
    api = f"https://api.apify.com/v2/acts/{APIFY_ACTOR}/run-sync-get-dataset-items"
    now = time.time()
    live = [t for t in tokens if _apify_off.get(t, 0) <= now] or tokens        # all marked? try them all again
    last = "apify: no token worked"
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=110)) as s:
        for tok in live:
            async with s.post(api, params={"timeout": 100}, json=body, headers={"Authorization": f"Bearer {tok}"}) as r:
                if r.status in (401, 402, 403, 429):                          # bad token / credit used up: next token, skip this one for 3 hours
                    _apify_off[tok] = time.time() + 3 * 3600
                    last = f"apify HTTP {r.status}"
                    log.warning("apify token #%d refused (HTTP %s) - trying the next one", tokens.index(tok) + 1, r.status)
                    continue
                if r.status not in (200, 201):
                    raise InstaError(f"apify HTTP {r.status}")
                items = await r.json(content_type=None)
            for it in items if isinstance(items, list) else []:
                link = _apify_pick(it)
                if link and re.search(r"manifest|\.m3u8", link, re.I):        # YouTube gives a stream manifest, not a file: ffmpeg joins it into one mp4
                    out = os.path.join(folder, "a1.mp4")
                    r2 = await asyncio.to_thread(subprocess.run, ["ffmpeg", "-v", "error", "-y", "-i", link, "-c", "copy", "-fs", str(MAX_BYTES), "-movflags", "+faststart", out],
                                                 capture_output=True, text=True, timeout=100)
                    if r2.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 8192:
                        return [Media(out, "video")]
                    raise InstaError("apify: could not join the stream")
                if link:
                    return [await _save(s, link, folder, "a1")]
            raise InstaError("apify: the run gave no download link")
    raise InstaError(last)


# ------------------------------------------------------------------------------------------------ engine 3: cobalt (optional)
async def _cobalt(url: str, folder: str) -> list[Media]:
    base = os.environ.get("COBALT_API_URL", "").strip()
    if not base:
        raise InstaError("cobalt not configured")
    headers = {"Accept": "application/json", "Content-Type": "application/json", "User-Agent": "EllaBot/1.0"}
    key = os.environ.get("COBALT_API_KEY", "").strip()
    if key:
        headers["Authorization"] = f"Api-Key {key}"
    async with _session() as s:
        async with s.post(base, json={"url": url, "videoQuality": "720"}, headers=headers) as r:
            try:
                data = await r.json(content_type=None)
            except Exception:
                raise InstaError(f"cobalt HTTP {r.status}")
        st = data.get("status")
        if st in ("tunnel", "redirect") and data.get("url"):
            return [await _save(s, data["url"], folder, "c1")]
        if st == "picker":
            items = [i for i in data.get("picker", []) if i.get("url")][:5]
            if items:
                return [await _save(s, i["url"], folder, f"c{n}") for n, i in enumerate(items, 1)]
        raise InstaError("cobalt: " + str((data.get("error") or {}).get("code") or st or "no result")[:80])


# ------------------------------------------------------------------------------------------------ engine 4: page meta tags
def _meta(page: str, *props: str) -> str | None:
    for p in props:
        for pat in (rf'<meta[^>]+(?:property|name)=["\']{re.escape(p)}["\'][^>]+content=["\']([^"\']+)', rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{re.escape(p)}["\']'):
            m = re.search(pat, page, re.I)
            if m:
                return html.unescape(m.group(1))
    return None


async def _og(url: str, folder: str, site: str) -> list[Media]:
    ua = FB_UA if site == "facebook" else UA
    async with _session() as s:
        async with s.get(url, headers={"User-Agent": ua, "Accept-Language": "en"}, allow_redirects=True) as r:
            if r.status != 200:
                raise InstaError(f"page HTTP {r.status}")
            page = await r.text(errors="ignore")
        v = _meta(page, "og:video:secure_url", "og:video:url", "og:video", "twitter:player:stream")
        if v and v.startswith("http") and not v.endswith((".html", ".swf")):
            return [await _save(s, v, folder, "o1")]
        i = _meta(page, "og:image", "twitter:image")
        if i and i.startswith("http"):
            return [await _save(s, i, folder, "o1")]
    raise InstaError("the page has no public video or picture")


# ------------------------------------------------------------------------------------------------ main
# ------------------------------------------------------------------------------------------------ make every video play with sound everywhere
def _normalize(path: str) -> str:
    """Re-pack a downloaded video the way Telegram players like best: H.264 + AAC-LC stereo + faststart. Instagram / Facebook files often carry VP9 or HE-AAC
    (mono / 44.1 kHz), which some phones play without any sound. Video that is already H.264 is copied (fast); VP9 / AV1 is re-encoded. Any failure keeps the original."""
    ff = shutil.which("ffmpeg")
    if not ff or _kind(path) != "video":
        return path
    try:
        info = subprocess.run([ff, "-hide_banner", "-i", path], capture_output=True, text=True, timeout=20).stderr
        v, a = re.search(r"Video: (\w+)", info), re.search(r"Audio: (\w+)", info)
        if not v:
            return path
        if not a:
            log.warning("downloaded video has no audio track: %s", os.path.basename(path))
        out = path.rsplit(".", 1)[0] + "_n.mp4"
        cmd = [ff, "-y", "-v", "error", "-i", path, "-map", "0:v:0", "-map", "0:a:0?"]
        cmd += ["-c:v", "copy"] if v.group(1) == "h264" else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p"]
        cmd += ["-c:a", "aac", "-b:a", "128k", "-ac", "2", "-ar", "44100", "-movflags", "+faststart", out]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=100)
        if r.returncode == 0 and os.path.exists(out) and 0 < os.path.getsize(out) <= MAX_BYTES:
            os.replace(out, path.rsplit(".", 1)[0] + ".mp4") if not path.endswith(".mp4") else os.replace(out, path)
            return path.rsplit(".", 1)[0] + ".mp4"
        log.info("normalize skipped: %s", (r.stderr or "")[-120:])
    except Exception as e:
        log.info("normalize failed: %s", e)
    try:
        os.remove(path.rsplit(".", 1)[0] + "_n.mp4")
    except OSError:
        pass
    return path


async def resolve_share(url: str) -> str:
    """instagram.com/share/XXXX is a short link: Instagram only answers its redirect to the real /reel/ or /p/ page for a link-preview crawler."""
    if "instagram.com/share/" not in url:
        return url
    try:
        async with _session() as s:
            async with s.get(url, headers={"User-Agent": "facebookexternalhit/1.1"}, allow_redirects=False) as r:
                loc = r.headers.get("Location", "")
        if instagram_code(loc):
            return loc.split("?")[0]
    except Exception as e:
        log.info("share link not resolved: %s", e)
    return url


async def fetch_media(url: str, site: str, folder: str) -> list[Media]:
    url = await resolve_share(url)
    engines: list[tuple[str, object]] = [("yt-dlp", lambda: asyncio.to_thread(_ytdlp, url, folder))]
    if _apify_tokens():
        engines.append(("apify", lambda: _apify(url, folder)))
    if site == "instagram":
        engines.append(("embed", lambda: _insta_embed(url, folder)))
        engines.append(("mirror", lambda: _mirror(url, folder)))
    if os.environ.get("COBALT_API_URL"):
        engines.append(("cobalt", lambda: _cobalt(url, folder)))
    engines.append(("page", lambda: _og(url, folder, site)))
    errors, t0, muted = [], time.monotonic(), None
    for name, run in engines:
        left = 200 - (time.monotonic() - t0)
        if left < 5:
            break
        try:
            out = await asyncio.wait_for(run(), min(left, 110 if name in ("yt-dlp", "apify") else 30))
            if out:
                for m in out:
                    if m.kind == "video":
                        m.path = await asyncio.to_thread(_normalize, m.path)
                return out
        except TooLong:
            raise
        except NoAudio as e:                                          # keep it, but let the other engines try for a version with sound
            muted = muted or e.media
            log.warning("engine %s gave a video without sound - trying the next engine", name)
            errors.append(f"{name}: no sound"[:120])
        except (InstaError, asyncio.TimeoutError, aiohttp.ClientError, OSError) as e:
            errors.append(f"{name}: {str(e) or type(e).__name__}"[:120])
        except Exception as e:
            log.exception("download engine %s crashed", name)
            errors.append(f"{name}: {type(e).__name__}")
    if muted:
        for m in muted:
            if m.kind == "video":
                m.path = await asyncio.to_thread(_normalize, m.path)
        return muted
    raise InstaError(" | ".join(errors)[:300] or "no engine worked")


async def fetch(url: str, folder: str) -> str:
    """Old single-file API (kept for compatibility): first downloaded file."""
    from utils.insta import find_link
    f = find_link(url)
    return (await fetch_media(url, f[0] if f else "other", folder))[0].path
