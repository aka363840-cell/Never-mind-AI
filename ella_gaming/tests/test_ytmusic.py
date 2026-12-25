import asyncio
import base64

from ella_server import app as appmod, bedroom, music, ytmusic


def test_cookies_env_and_enabled(monkeypatch):
    monkeypatch.delenv("YT_COOKIES", raising=False); monkeypatch.delenv("YT_COOKIES_B64", raising=False)
    assert not ytmusic.enabled()
    monkeypatch.setenv("YT_COOKIES", ".youtube.com\\tTRUE\\t/\\tTRUE\\t0\\tSID\\tabc")
    assert ytmusic.enabled() and "\t" in ytmusic.cookies_text()
    monkeypatch.delenv("YT_COOKIES")
    monkeypatch.setenv("YT_COOKIES_B64", base64.b64encode(b"x\ty").decode())
    assert ytmusic.cookies_text() == "x\ty"
    monkeypatch.setenv("YTMUSIC_OFF", "1")
    assert not ytmusic.enabled()


def test_cookies_pasted_with_spaces_are_repaired(monkeypatch, tmp_path):
    from yt_dlp.cookies import YoutubeDLCookieJar

    monkeypatch.delenv("YT_COOKIES_B64", raising=False)
    monkeypatch.setenv("YT_COOKIES", "# Netscape HTTP Cookie File\n"
                       ".youtube.com TRUE / TRUE 1999999999 SID abc\n"
                       "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t1999999999\tHSID\tdef\n"
                       ".youtube.com TRUE / TRUE 1999999999 PREF f4=1&tz=Asia.Kolkata\n"
                       "broken secret-value")
    monkeypatch.setattr(ytmusic, "CACHE", tmp_path)
    monkeypatch.setattr(ytmusic, "_cookie_file", None)
    path = ytmusic._cookiefile()
    jar = YoutubeDLCookieJar(path)
    jar.load(ignore_discard=True, ignore_expires=True)
    assert {c.name: c.value for c in jar} == {"SID": "abc", "HSID": "def", "PREF": "f4=1&tz=Asia.Kolkata"}
    assert "secret-value" not in open(path).read()


def test_song_shape_and_filters():
    s = ytmusic._song({"id": "dQw4w9WgXcQ", "title": " Kesariya ", "artists": ["Arijit Singh"], "duration": 268,
                       "thumbnails": [{"url": "https://i/a.jpg", "width": 60, "height": 60}, {"url": "https://i/b.jpg", "width": 544, "height": 544}]})
    assert s["y"] == "dQw4w9WgXcQ" and s["id"] == "y:dQw4w9WgXcQ" and s["artist"] == "Arijit Singh" and s["image"] == "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg" and s["via"] == "YT Music"
    assert s["imageFallback"] == "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
    assert ytmusic._song({"id": "bad id", "title": "x"}) is None
    assert ytmusic._song({"id": "dQw4w9WgXcQ", "title": "x", "duration": 20}) is None           # a short
    assert ytmusic._song({"id": "dQw4w9WgXcQ", "title": "x", "channel": "Sony - Topic", "duration": 200})["artist"] == "Sony"


def test_search_page_returns_five_at_a_time(monkeypatch):
    async def fake(q, limit=12):
        return [{"id": f"y:{i}", "title": f"Song {i}"} for i in range(12)]
    monkeypatch.setattr(ytmusic, "search", fake)
    rows = asyncio.run(ytmusic.search_page("x", 2, 5))
    assert [x["title"] for x in rows] == ["Song 5", "Song 6", "Song 7", "Song 8", "Song 9"]


def test_search_expired_cookies_are_reported_not_raised(monkeypatch):
    monkeypatch.setenv("YT_COOKIES", "c"); monkeypatch.delenv("YTMUSIC_OFF", raising=False)
    ytmusic._cache.clear()

    def boom(q, n):
        raise RuntimeError("Sign in to confirm you're not a bot. Use --cookies")
    monkeypatch.setattr(ytmusic, "_search_sync", boom)
    assert asyncio.run(ytmusic.search("kesariya")) == [] and ytmusic._state["expired"] is True
    monkeypatch.setattr(ytmusic, "_search_sync", lambda q, n: [{"id": "y:a", "y": "dQw4w9WgXcQ", "title": "T"}])
    ytmusic._cache.clear()
    assert len(asyncio.run(ytmusic.search("kesariya"))) == 1 and ytmusic._state["expired"] is False


def test_room_accepts_only_valid_yt_songs():
    ok = bedroom.clean_song({"y": "dQw4w9WgXcQ", "title": "T", "artist": "A"}, "me")
    assert ok and ok["url"] == "y:dQw4w9WgXcQ" and ok["y"] == "dQw4w9WgXcQ"
    assert bedroom.clean_song({"y": "../bad", "title": "T", "url": "https://x/a.mp3"}, "me") is None


def test_mixed_ordering_keeps_yt_after_trusted_sources():
    saavn = [{"title": "Kesariya", "artist": "A", "url": "https://x.saavncdn.com/a"}]
    yt = [{"title": "Kesariya", "artist": "A", "y": "dQw4w9WgXcQ", "url": "y:dQw4w9WgXcQ"}]
    out = appmod._quality_order(saavn, [], [], [], "kesariya", yt)
    assert [bool(x.get("y")) for x in out] == [False, True]
