"""Listen tab: the Saavn answers (old and new field shapes) are normalised; the cache and the home page survive a dead upstream."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ella_server import monochrome, music  # noqa: E402

OLD = {"id": "a1", "name": "Kesariya (From &quot;Brahmastra&quot;)", "primaryArtists": "Arijit Singh", "duration": "268",
       "album": {"name": "Brahmastra"}, "image": [{"quality": "50x50", "link": "http://c/50.jpg"}, {"quality": "500x500", "link": "http://c/500.jpg"}],
       "downloadUrl": [{"quality": q, "link": f"http://a/{q}"} for q in ("12kbps", "48kbps", "96kbps", "160kbps", "320kbps")]}
NEW = {"id": "b2", "title": "X", "artists": {"primary": [{"name": "A"}, {"name": "B"}]}, "duration": 100, "image": "https://c/x.jpg",
       "downloadUrl": [{"quality": "320kbps", "url": "https://b/320"}]}


def test_song_old_and_new_shapes():
    s = music.song(OLD)
    assert s["title"] == 'Kesariya (From "Brahmastra")' and s["artist"] == "Arijit Singh" and s["duration"] == 268
    assert s["image"] == "https://c/500.jpg" and s["url"].endswith("320kbps") and s["hq"].endswith("320kbps") and s["url"].startswith("https://")
    n = music.song(NEW)
    assert n["artist"] == "A, B" and n["url"] == "https://b/320" and n["image"] == "https://c/x.jpg"
    assert music.song({"id": "z"}) is None and music.song("x") is None        # no stream link -> dropped


def test_collection_and_results():
    c = music.collection({"id": "p1", "title": "Top", "type": "playlist", "image": [{"link": "http://i/1.jpg"}]})
    assert c == {"id": "p1", "kind": "playlist", "title": "Top", "subtitle": "", "image": "https://i/1.jpg"}
    assert music.results({"data": {"results": [1, 2]}}) == [1, 2] and music.results({"data": {"songs": [3]}}) == [3] and music.results({}) == []


def test_home_with_stub(monkeypatch):
    monkeypatch.setenv("ELLA_SONGSPK_ENABLED", "0")

    async def fake(path, **p):
        if path == "/search/songs":
            return {"data": {"results": [OLD, OLD, NEW]}}
        return {"data": {"results": [{"id": "p1", "title": "T", "image": []}]}}
    monkeypatch.setattr(music, "fetch", fake)
    d = asyncio.run(music.home())
    assert len(d["rails"]) == len(music.HOME_RAILS) and len(d["rails"][0]["songs"]) == 2        # duplicate removed
    assert d["playlists"] and d["albums"] and d["categories"][0]["id"] == "trending"


def test_home_dead_upstream(monkeypatch):
    monkeypatch.setenv("ELLA_SONGSPK_ENABLED", "0")
    async def dead(path, **p):
        raise RuntimeError("down")
    monkeypatch.setattr(music, "fetch", dead)
    try:
        asyncio.run(music.home())
        raise AssertionError("must raise")
    except RuntimeError:
        pass


def test_fetch_falls_over_to_the_next_api(monkeypatch):
    calls = []

    def fake_get(url, headers=None, timeout=0, max_bytes=0):
        calls.append(url)
        if "dead.example" in url:
            return 402, {}, b"payment required"
        return 200, {}, b'{"data": {"results": []}}'
    monkeypatch.setattr(music, "http_get", fake_get)
    monkeypatch.setattr(music, "APIS", ["https://dead.example", "https://ok.example/api"])
    music._bad.clear(); music._cache.clear()
    assert asyncio.run(music.fetch("/search/songs", query="x")) == {"data": {"results": []}}
    assert calls[0].startswith("https://dead.example") and calls[1].startswith("https://ok.example/api/search/songs")
    calls.clear(); music._cache.clear()
    asyncio.run(music.fetch("/search/songs", query="y"))
    assert len(calls) == 1 and calls[0].startswith("https://ok.example")            # the dead host is skipped for a while


def test_lrc_parse_and_lyrics_lookup(monkeypatch):
    import asyncio
    from ella_server import music
    lines = music._parse_lrc("[00:12.50] Hello\n[01:02.00]World\n[00:05.00][00:30.00]Again\njunk")
    assert [l["t"] for l in lines] == [5.0, 12.5, 30.0, 62.0] and lines[1]["x"] == "Hello"
    body = b'{"syncedLyrics":"[00:01.00] a\\n[00:02.00] b","plainLyrics":"a\\nb","duration":200}'
    monkeypatch.setattr(music, "http_get", lambda *a, **k: (200, {}, body))
    r = asyncio.run(music.lyrics_for("Kesariya (From Brahmastra)", "Arijit Singh, Pritam", 200))
    assert r["synced"] and [l["x"] for l in r["lines"]] == ["a", "b"]
    monkeypatch.setattr(music, "http_get", lambda *a, **k: (404, {}, b""))
    r = asyncio.run(music.lyrics_for("zzz nothing", "nobody", 0))
    assert r == {"synced": False, "lines": []}


def test_songspk_parser_uses_direct_audio_and_clean_names():
    page = """<li class="cplayer-sound-item" data-sound-id="7" data-sound-url="https://cs1.mp3.pm/listen/7/a.mp3">
      <a><i class="cplayer-data-sound-author">Sonu Nigam</i></a>
      <a><b class="cplayer-data-sound-title">Marjawa - SongsPK.info</b></a>
      <em class="cplayer-data-sound-time">02:21</em></li>"""
    rows = music.parse_songspk(page)
    assert rows == [{"id": "sp-7", "title": "Marjawa", "artist": "Sonu Nigam", "album": "", "duration": 141,
                     "image": "", "url": "https://cs1.mp3.pm/listen/7/a.mp3", "hq": "https://cs1.mp3.pm/listen/7/a.mp3",
                     "src": "songspk", "via": "YT"}]
    assert "via" not in music.song(OLD)


def test_monochrome_track_is_normalised_and_needs_no_extra_fields():
    row = monochrome.track({"trackId": "x:abc", "title": "Kesariya", "artistNames": ["Pritam", "Arijit Singh"],
                            "albumTitle": "Brahmastra", "duration": 268165, "artwork": "https://c/x.jpg", "playable": True})
    assert row["id"] == "mc-x:abc" and row["m"] == "x:abc" and row["artist"] == "Pritam, Arijit Singh"
    assert row["duration"] == 268 and row["src"] == "monochrome" and row["via"] == "Apple Music" and row["url"] == ""
    assert monochrome.track({"trackId": "x:abc", "title": "No", "playable": False}) is None


def test_monochrome_search_parses_the_public_catalogue(monkeypatch):
    body = b'{"tracks":[{"trackId":"x:abc","title":"Kesariya","artistNames":["Pritam"],"duration":268165,"playable":true}]}'
    monkeypatch.setattr(monochrome, "SESSION", "test")
    monkeypatch.setattr(monochrome, "http_get", lambda *a, **k: (200, {}, body))
    monochrome._cache.clear()
    rows = asyncio.run(monochrome.search("kesariya", 5))
    assert rows and rows[0]["id"] == "mc-x:abc" and rows[0]["duration"] == 268
    link = asyncio.run(monochrome.audio_link("x:abc"))
    assert link.startswith("https://apiv2.monochrome.st/default/track/x%3Aabc?s=test")
    monkeypatch.setattr(monochrome, "SESSION", "")


def test_quality_order_keeps_320_copies_and_never_hides_other_songs(monkeypatch):
    from ella_server import app, unified

    async def fake_songs(q, n, page):
        return [{"id": "s1", "title": "Same", "artist": "A", "url": "https://saavn/1", "image": ""}]

    async def fake_sp(q, n):
        return [{"id": "sp1", "title": "Same", "artist": "A", "url": "https://sp/1", "via": "YT"},
                {"id": "sp2", "title": "Only YT", "artist": "B", "url": "https://sp/2", "via": "YT"}]

    async def fake_mix(q, rows, limit=20):
        return [{"id": "u:p1", "u": "pagalworld:p1", "title": "Same", "artist": "A", "url": "u:p1", "via": "PagalWorld"},
                {"id": "u:p2", "u": "pagalworld:p2", "title": "Only PagalWorld", "artist": "C", "url": "u:p2", "via": "PagalWorld"}]

    monkeypatch.setattr(music, "songs_for", fake_songs)
    monkeypatch.setattr(music, "songspk_for", fake_sp)
    monkeypatch.setattr(music, "songspk_enabled", lambda: True)
    async def fake_mono(q, n):
        return [{"id": "mc-1", "m": "x:1", "title": "Only Monochrome", "artist": "D", "url": "", "src": "monochrome", "via": "Apple Music"}]

    monkeypatch.setattr(unified, "enabled", lambda: True)
    monkeypatch.setattr(unified, "mix", fake_mix)
    monkeypatch.setattr(monochrome, "enabled", lambda: True)
    monkeypatch.setattr(monochrome, "search", fake_mono)
    out = asyncio.run(app._mixed("x", 1))
    assert [(x["title"], x.get("via")) for x in out] == [("Same", None), ("Only PagalWorld", "PagalWorld"), ("Only Monochrome", "Apple Music"), ("Only YT", "YT")]
