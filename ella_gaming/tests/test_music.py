"""Listen tab: the Saavn answers (old and new field shapes) are normalised; the cache and the home page survive a dead upstream."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ella_server import music, pandujaat  # noqa: E402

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
    from ella_server import unified, ytmusic
    monkeypatch.setenv("ELLA_SONGSPK_ENABLED", "0")
    monkeypatch.setattr(pandujaat, "enabled", lambda: False)
    monkeypatch.setattr(unified, "enabled", lambda: False)
    monkeypatch.setattr(ytmusic, "enabled", lambda: False)

    async def songs(q, limit=20, page=1):
        return [music.song(OLD), music.song(OLD), music.song(NEW)]
    monkeypatch.setattr(music, "songs_for", songs)
    d = asyncio.run(music.home())
    assert len(d["rails"]) == 1 and len(d["rails"][0]["songs"]) == 2        # one mixed rail, duplicate removed
    assert d["playlists"] == [] and d["albums"] == [] and d["categories"] == []


def test_home_dead_upstream(monkeypatch):
    from ella_server import unified, ytmusic
    monkeypatch.setenv("ELLA_SONGSPK_ENABLED", "0")
    monkeypatch.setattr(pandujaat, "enabled", lambda: False)
    monkeypatch.setattr(unified, "enabled", lambda: False)
    monkeypatch.setattr(ytmusic, "enabled", lambda: False)

    async def dead(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(music, "songs_for", dead)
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


def test_pandujaat_track_is_normalised_and_tagged_apple_music():
    block = ('<img class="pj-chart-thumb" src="/uploads/a.webp" alt="x">'
             '<span class="pj-chart-info"><span class="pj-chart-t">Kesariya (From Brahmastra)</span>'
             '<span class="pj-chart-a">Pritam</span></span>')
    row = pandujaat.track("https://pendujatt.com.se/song/kesariya-mp3-song", block)
    assert row and row["p"] == "kesariya-mp3-song" and row["title"] == "Kesariya (From Brahmastra)"
    assert row["artist"] == "Pritam" and row["src"] == "pandujaat" and row["via"] == "Apple Music"
    assert row["image"] == "https://pendujatt.com.se/uploads/a.webp"


def test_pandujaat_picks_320_and_never_returns_a_foreign_host(monkeypatch):
    page = (b'<a href="https://bajaao.pendujatt.com.se/load/128/1/2/a.mp3">128</a>'
            b'<a href="https://bajaao.pendujatt.com.se/load/320/1/2/a.mp3">320</a>'
            b'<a href="https://evil.example/load/320/1/2/a.mp3">bad</a>')
    monkeypatch.setattr(pandujaat, "http_get", lambda *a, **k: (200, {}, page))
    pandujaat._links.clear()
    link = asyncio.run(pandujaat.audio_link("kesariya-mp3-song"))
    assert link == "https://bajaao.pendujatt.com.se/load/320/1/2/a.mp3"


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

    monkeypatch.setattr(music, "deep_songs", fake_songs)
    monkeypatch.setattr(music, "songspk_for", fake_sp)
    monkeypatch.setattr(music, "songspk_enabled", lambda: True)
    async def fake_pandu(q, n):
        return [{"id": "p:1", "p": "1", "title": "Only Pandujaat", "artist": "D", "url": "", "src": "pandujaat", "via": "Apple Music"}]

    monkeypatch.setattr(unified, "enabled", lambda: True)
    monkeypatch.setattr(unified, "mix", fake_mix)
    monkeypatch.setattr(pandujaat, "enabled", lambda: True)
    monkeypatch.setattr(pandujaat, "search_deep", fake_pandu)
    out = asyncio.run(app._mixed("x", 1))
    assert [(x["title"], x.get("via")) for x in out] == [("Same", None), ("Same", "PagalWorld"), ("Only PagalWorld", "PagalWorld"), ("Only Pandujaat", "Apple Music"), ("Same", "YT"), ("Only YT", "YT")]


def test_quality_order_puts_official_songs_before_mixes_and_covers():
    from ella_server import app
    out = app._quality_order(
        [{"title": "Song (Remix)", "artist": "A"}],
        [{"title": "Song", "artist": "B"}],
        [],
        [{"title": "Song Cover", "artist": "C"}],
    )
    assert [x["title"] for x in out] == ["Song", "Song (Remix)", "Song Cover"]


def test_pandujaat_deep_search_pulls_album_only_song(monkeypatch):
    async def no_direct(q, limit=20):
        return []
    async def albums(q, limit=20):
        return [{"id": "a1", "title": "Some Album", "track": "Jadugar Tere Naina", "tracks": 10}]
    async def tracks(slug):
        return {"title": "Some Album", "songs": [{"p": "song-1", "title": "Jadugar Tere Naina", "artist": "Kishore Kumar"}]}
    monkeypatch.setattr(pandujaat, "search", no_direct)
    monkeypatch.setattr(pandujaat, "search_albums", albums)
    monkeypatch.setattr(pandujaat, "album_songs", tracks)
    out = asyncio.run(pandujaat.search_deep("jadugar tere naina", 10))
    assert [x["p"] for x in out] == ["song-1"] and out[0]["album"] == "Some Album"


def test_pandujaat_album_and_track_parsing():
    row = pandujaat.album("https://pendujatt.com.se/album/raazi-shankar-ehsaan-loy",
                          '<img src="/uploads/album/raazi.webp"><span class="pj-chart-t">Dilbaro</span><span class="pj-chart-a">Asees Kaur</span>')
    assert row["id"] == "raazi-shankar-ehsaan-loy" and row["kind"] == "palbum" and row["title"] == "Dilbaro"
    assert row["subtitle"] == "Asees Kaur" and row["image"] == "https://pendujatt.com.se/uploads/album/raazi.webp"
    song = pandujaat.track("https://pendujatt.com.se/song/dilbaro-vibha-saraf-mp3-song",
                           '<span class="pj-chart-t">Dilbaro</span><span class="pj-chart-a">Vibha Saraf</span>')
    assert song["p"] == "dilbaro-vibha-saraf-mp3-song" and song["via"] == "Apple Music"
    assert pandujaat.album("https://pendujatt.com.se/song/x", "") is None


def test_home_curation_and_sharp_covers():
    from ella_server import music
    big = music._big("https://c.saavncdn.com/123/Song-150x150.jpg")
    assert big.endswith("-500x500.jpg") and music._big("https://x.com/a-150x150.jpg").endswith("150x150.jpg")
    rows = [{"title": "Kesariya", "artist": "Arijit", "image": "https://i/1", "pc": 10},
            {"title": "Kesariya (Remix)", "artist": "DJ X", "image": "https://i/2", "pc": 99},
            {"title": "Apna Bana Le", "artist": "Arijit", "image": "https://i/3", "pc": 500},
            {"title": "No Cover", "artist": "A", "image": "", "pc": 900},
            {"title": "Kesariya", "artist": "Arijit", "image": "https://i/4", "pc": 5}]
    out = music.curate(rows)
    assert [x["title"] for x in out] == ["Apna Bana Le", "Kesariya"]
    assert "Kesariya (Remix)" in [x["title"] for x in music.curate(rows, "kesariya remix")]


def test_search_relevance_puts_the_right_official_song_first():
    from ella_server import music
    rows = [{"title": "Dilbaro Shehnai mix", "artist": "Asees Kaur", "pc": 50},
            {"title": "Dilbaro", "artist": "Harshdeep Kaur", "pc": 900000},
            {"title": "Haa Dilbaroo Asi Doun", "artist": "Shiraza Begum"},
            {"title": "Random", "artist": "Dilbar Singh", "p": "x"}]
    sc = [music.relevance(r, "dilbaro") for r in rows]
    assert sc[1] > sc[0] and sc[1] > sc[2] and sc[1] > sc[3]
    assert music.relevance({"title": "Kesariya (Remix)", "artist": "X"}, "kesariya remix") > music.relevance({"title": "Kesariya (Remix)", "artist": "X"}, "kesariya")
