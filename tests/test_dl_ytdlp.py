"""yt-dlp engine of /dl: YouTube bot-check -> retried with other player clients; friendly one-line errors."""
import sys
import types

import pytest

from services import insta


def _fake_ytdlp(monkeypatch, behaviour):
    calls = []

    class YDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self): return self
        def __exit__(self, *a): return False

        def download(self, urls):
            calls.append(self.opts.get("extractor_args"))
            behaviour(self.opts, len(calls))

    mod = types.ModuleType("yt_dlp"); mod.YoutubeDL = YDL
    monkeypatch.setitem(sys.modules, "yt_dlp", mod)
    return calls


def test_youtube_bot_check_retries_with_other_clients(monkeypatch, tmp_path):
    def behave(opts, n):
        if n < 3:
            raise Exception("ERROR: [youtube] x: Sign in to confirm you’re not a bot")
        (tmp_path / "y00001.mp4").write_bytes(b"v")
    calls = _fake_ytdlp(monkeypatch, behave)
    out = insta._ytdlp("https://youtu.be/abc", str(tmp_path))
    assert out[0].kind == "video" and calls == [None, {"youtube": {"player_client": ["android_vr"]}}, {"youtube": {"player_client": ["tv", "web_safari"]}}]


def test_real_errors_are_not_retried_and_bot_check_is_explained(monkeypatch, tmp_path):
    calls = _fake_ytdlp(monkeypatch, lambda o, n: (_ for _ in ()).throw(Exception("ERROR: Video unavailable")))
    with pytest.raises(insta.InstaError, match="unavailable"):
        insta._ytdlp("https://youtu.be/abc", str(tmp_path))
    assert len(calls) == 1
    calls = _fake_ytdlp(monkeypatch, lambda o, n: (_ for _ in ()).throw(Exception("Sign in to confirm you're not a bot")))
    with pytest.raises(insta.InstaError, match="YTDLP_COOKIES"):
        insta._ytdlp("https://youtu.be/abc", str(tmp_path))
    assert len(calls) == 4                      # default + 3 client sets
    calls = _fake_ytdlp(monkeypatch, lambda o, n: (_ for _ in ()).throw(Exception("login required")))
    with pytest.raises(insta.InstaError, match="login"):
        insta._ytdlp("https://www.instagram.com/p/abc/", str(tmp_path))
    assert len(calls) == 1                      # no client games for other sites


def test_proxy_and_cookies_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("YTDLP_PROXY", "http://p:1"); monkeypatch.setenv("YTDLP_COOKIES", ".x.com\tTRUE\t/\tTRUE\t0\ta\tb")
    o = insta._opts(str(tmp_path))
    assert o["proxy"] == "http://p:1" and open(o["cookiefile"]).read().startswith("# Netscape")


def test_hd_first_then_lower_when_too_big(monkeypatch, tmp_path):
    seen = []

    def behave(opts, n):
        seen.append(opts["format"])
        if len(seen) < 3:
            raise Exception("File is larger than max-filesize (60000000 bytes > 49000000 bytes)")
        (tmp_path / "y00001.mp4").write_bytes(b"v")
    _fake_ytdlp(monkeypatch, behave)
    out = insta._ytdlp("https://youtu.be/abc", str(tmp_path))
    assert out[0].kind == "video"
    assert "height<=1080" in seen[0] and "height<=720" in seen[1] and "height<=480" in seen[2]
    assert insta._opts(str(tmp_path))["merge_output_format"] == "mp4"


def test_merged_file_over_limit_goes_lower(monkeypatch, tmp_path):
    monkeypatch.setattr(insta, "MAX_BYTES", 10)
    seen = []

    def behave(opts, n):
        seen.append(opts["format"])
        (tmp_path / "y00001.mp4").write_bytes(b"x" * (50 if len(seen) == 1 else 5))
    _fake_ytdlp(monkeypatch, behave)
    insta._ytdlp("https://example.com/v", str(tmp_path))
    assert len(seen) == 2 and (tmp_path / "y00001.mp4").stat().st_size == 5


def test_instagram_share_links_are_recognised():
    from utils.insta import find_link
    for u in ("https://www.instagram.com/share/FLJRZ-M0j", "https://www.instagram.com/share/reel/BAbc_12", "https://www.instagram.com/share/p/Zx9?igsh=abc"):
        f = find_link("dl " + u)
        assert f and f[0] == "instagram" and "/share/" in f[1] and "?" not in f[1]


def test_resolve_share_leaves_other_urls(monkeypatch):
    import asyncio
    assert asyncio.run(insta.resolve_share("https://www.instagram.com/reel/abc/")) == "https://www.instagram.com/reel/abc/"


def test_done_ignores_leftover_streams(tmp_path):
    for n in ("y00001.f137.mp4.part", "y00001.f140.m4a", "y00002.f137.mp4", "cookies.txt"):
        (tmp_path / n).write_bytes(b"x")
    assert insta._done(str(tmp_path)) == []                       # an aborted (too big) merge leaves only streams: must not be sent as the result
    (tmp_path / "y00001.mp4").write_bytes(b"x")
    assert insta._done(str(tmp_path)) == ["y00001.mp4"]
    insta._wipe(str(tmp_path))
    assert insta._done(str(tmp_path)) == [] and (tmp_path / "cookies.txt").exists()


def test_format_is_hd_h264_with_audio_and_ends_open():
    f = insta._fmt(1080)
    assert f.startswith("bv*[height<=1080][vcodec^=avc1]+ba") and "[height<=?1080]" in f and not f.endswith("/b")
    assert insta._fmt(insta.HEIGHTS[-1]).endswith("/b")


@pytest.mark.skipif(not __import__("shutil").which("ffmpeg"), reason="needs ffmpeg")
def test_normalize_makes_h264_aac_stereo(tmp_path):
    import subprocess
    src = str(tmp_path / "y00001.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=15:duration=1", "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                    "-c:v", "libvpx-vp9", "-c:a", "aac", "-ac", "1", "-ar", "22050", src], check=True)
    out = insta._normalize(src)
    info = subprocess.run(["ffmpeg", "-hide_banner", "-i", out], capture_output=True, text=True).stderr
    assert "Video: h264" in info and "Audio: aac (LC)" in info and "stereo" in info
