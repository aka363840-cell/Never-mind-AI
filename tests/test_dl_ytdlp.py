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
    with pytest.raises(insta.InstaError, match="prove it is not a bot"):
        insta._ytdlp("https://youtu.be/abc", str(tmp_path))
    assert len(calls) == 4                      # default + 3 client sets
    calls = _fake_ytdlp(monkeypatch, lambda o, n: (_ for _ in ()).throw(Exception("login required")))
    with pytest.raises(insta.InstaError, match="login"):
        insta._ytdlp("https://www.instagram.com/p/abc/", str(tmp_path))
    assert len(calls) == 1                      # no client games for other sites


def test_proxy_from_env_without_cookies(monkeypatch, tmp_path):
    monkeypatch.setenv("YTDLP_PROXY", "http://p:1"); monkeypatch.setenv("YTDLP_COOKIES", ".x.com\tTRUE\t/\tTRUE\t0\ta\tb")
    o = insta._opts(str(tmp_path))
    assert o["proxy"] == "http://p:1" and "cookiefile" not in o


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


_FF = __import__("shutil").which("ffmpeg")


def _mk(path, audio):
    import subprocess
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=15:duration=1"]
    if audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-c:a", "aac"]
    subprocess.run(cmd + ["-c:v", "libx264", "-pix_fmt", "yuv420p", path], check=True)


@pytest.mark.skipif(not _FF, reason="needs ffmpeg")
def test_has_audio_and_fix_audio_muxes_separate_stream(monkeypatch, tmp_path):
    folder = str(tmp_path)
    _mk(str(tmp_path / "y00001.mp4"), audio=False)
    assert insta._has_audio(str(tmp_path / "y00001.mp4")) is False
    _mk(str(tmp_path / "src_a.mp4"), audio=True)

    class YDL:
        def __init__(self, o): self.o = o
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def extract_info(self, url, download=False):
            return {"formats": [{"format_id": "v1", "vcodec": "vp9", "acodec": "none", "height": 720}, {"format_id": "a1", "vcodec": "none", "acodec": "mp4a"}]}
        def download(self, urls):
            import shutil
            shutil.copy(str(tmp_path / "src_a.mp4"), self.o["outtmpl"] % {"autonumber": 1, "ext": "m4a"})
    mod = types.ModuleType("yt_dlp"); mod.YoutubeDL = YDL
    assert insta._fix_audio(mod, "https://x", folder, None, str(tmp_path / "y00001.mp4")) is True
    assert insta._has_audio(str(tmp_path / "y00001.mp4")) is True


def test_silent_result_is_kept_only_as_last_resort(monkeypatch, tmp_path):
    import asyncio
    silent = insta.Media(str(tmp_path / "y1.mp4"), "video")
    calls = []

    def ytdlp(url, folder):
        raise insta.NoAudio([silent])

    async def embed(url, folder):
        calls.append("embed")
        raise insta.InstaError("blocked")
    monkeypatch.setattr(insta, "_ytdlp", ytdlp); monkeypatch.setattr(insta, "_insta_embed", embed)
    monkeypatch.setattr(insta, "_normalize", lambda p: p)
    async def og(url, folder, site): raise insta.InstaError("none")
    monkeypatch.setattr(insta, "_og", og)
    out = asyncio.run(insta.fetch_media("https://www.instagram.com/reel/abc/", "instagram", str(tmp_path)))
    assert out == [silent] and calls == ["embed"]                       # the other engines were tried first

    async def embed_ok(url, folder): return [insta.Media("good.mp4", "video")]
    monkeypatch.setattr(insta, "_insta_embed", embed_ok)
    out = asyncio.run(insta.fetch_media("https://www.instagram.com/reel/abc/", "instagram", str(tmp_path)))
    assert out[0].path == "good.mp4"


@pytest.mark.skipif(not _FF, reason="needs ffmpeg")
def test_fix_audio_tries_unknown_codec_progressive_formats(monkeypatch, tmp_path):
    """Instagram from some IPs lists only video-only dash + plain progressive files whose codecs are unknown (the ones that carry the sound)."""
    folder = str(tmp_path)
    _mk(str(tmp_path / "y00001.mp4"), audio=False)
    _mk(str(tmp_path / "src_a.mp4"), audio=True)
    got = []

    class YDL:
        def __init__(self, o): self.o = o
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def extract_info(self, url, download=False):
            return {"formats": [{"format_id": "0", "vcodec": None, "acodec": "none", "height": None, "url": "http://x"},
                                {"format_id": "dash-v", "vcodec": "vp9", "acodec": "none", "height": 720, "url": "http://y"}]}
        def download(self, urls):
            import shutil
            got.append(self.o["format"])
            shutil.copy(str(tmp_path / "src_a.mp4"), self.o["outtmpl"] % {"autonumber": 1, "ext": "mp4"})
    mod = types.ModuleType("yt_dlp"); mod.YoutubeDL = YDL
    assert insta._fix_audio(mod, "https://x", folder, None, str(tmp_path / "y00001.mp4")) is True
    assert got == ["0"]


def test_vk_env_str_survives_a_leading_equals(monkeypatch):
    from services import getsong as vkmusic
    monkeypatch.setenv("VK_DELETE_AFTER", "=300")
    assert vkmusic.env_str("VK_DELETE_AFTER", "60") == "300"
    monkeypatch.setenv("VK_DELETE_AFTER", '"=45"')
    assert float(vkmusic.env_str("VK_DELETE_AFTER", "60")) == 45.0


def test_getsong_repeat_request_uses_file_id(monkeypatch):
    import asyncio
    from types import SimpleNamespace as NS
    from services import getsong as g
    calls = []

    class Bot:
        async def send_chat_action(self, **k): pass
        async def send_audio(self, **k):
            calls.append(k["audio"] if isinstance(k["audio"], str) else "UPLOAD")
            return NS(chat=NS(id=1), message_id=len(calls), audio=NS(file_id="FID"))

    class R:
        status = 200
        class content:
            @staticmethod
            async def iter_chunked(n):
                yield b"x" * 10
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

    class S:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        def get(self, *a, **k): return R()
    monkeypatch.setattr(g, "bot", Bot()); monkeypatch.setattr(g.aiohttp, "ClientSession", S)
    monkeypatch.setattr(g, "_delete_later", lambda *a, **k: None); g._file_ids.clear()
    sg = {"title": "T", "artist": "A", "duration": 5, "url": "http://x/song_320.mp4"}
    asyncio.run(g.send_song(1, sg, None)); asyncio.run(g.send_song(1, sg, None))
    assert calls == ["UPLOAD", "FID"]


def test_getsong_list_is_paged():
    from services import getsong as g
    songs = [{"title": f"S{i}", "artist": "A", "duration": 60, "url": f"u{i}"} for i in range(30)]
    body, kb = g.build_list("q", songs)
    assert "page 1/3" in body and "10. S9" in body and "11." not in body
    rows = [[b.text for b in r] for r in kb.inline_keyboard]
    assert rows[:2] == [["1", "2", "3", "4", "5"], ["6", "7", "8", "9", "10"]] and rows[2] == ["1/3", "Next ▶"]
    key = kb.inline_keyboard[0][0].callback_data.split("|")[1]
    body2, kb2 = g.build_list("q", songs, 1, key)
    assert "11. S10" in body2 and [b.text for b in kb2.inline_keyboard[2]] == ["◀ Prev", "2/3", "Next ▶"]
    assert kb2.inline_keyboard[0][0].callback_data == f"js|{key}|10"
    body3, kb3 = g.build_list("q", songs, 2, key)
    assert [b.text for b in kb3.inline_keyboard[2]] == ["◀ Prev", "3/3"]
    b4, k4 = g.build_list("q", songs[:4])
    assert "page" not in b4 and len(k4.inline_keyboard) == 1


def test_smdownloader_is_the_first_engine_and_no_session_is_used(monkeypatch, tmp_path):
    import asyncio
    from services.insta import Media

    async def smd(url, folder):
        return [Media(str(tmp_path / "sm1.mp4"), "video")]

    async def never(url, folder):
        raise AssertionError("yt-dlp must not run when SMDownloader succeeded")

    (tmp_path / "sm1.mp4").write_bytes(b"v")
    monkeypatch.setattr(insta, "_smdownloader", smd)
    monkeypatch.setattr(insta, "_ytdlp", never)
    out = asyncio.run(insta.fetch_media("https://www.instagram.com/reel/abc/", "instagram", str(tmp_path)))
    assert out and out[0].path.endswith("sm1.mp4")
