"""Listen tab: the Saavn answers (old and new field shapes) are normalised; the cache and the home page survive a dead upstream."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ella_server import music  # noqa: E402

OLD = {"id": "a1", "name": "Kesariya (From &quot;Brahmastra&quot;)", "primaryArtists": "Arijit Singh", "duration": "268",
       "album": {"name": "Brahmastra"}, "image": [{"quality": "50x50", "link": "http://c/50.jpg"}, {"quality": "500x500", "link": "http://c/500.jpg"}],
       "downloadUrl": [{"quality": q, "link": f"http://a/{q}"} for q in ("12kbps", "48kbps", "96kbps", "160kbps", "320kbps")]}
NEW = {"id": "b2", "title": "X", "artists": {"primary": [{"name": "A"}, {"name": "B"}]}, "duration": 100, "image": "https://c/x.jpg",
       "downloadUrl": [{"quality": "320kbps", "url": "https://b/320"}]}


def test_song_old_and_new_shapes():
    s = music.song(OLD)
    assert s["title"] == 'Kesariya (From "Brahmastra")' and s["artist"] == "Arijit Singh" and s["duration"] == 268
    assert s["image"] == "https://c/500.jpg" and s["url"].endswith("160kbps") and s["hq"].endswith("320kbps") and s["url"].startswith("https://")
    n = music.song(NEW)
    assert n["artist"] == "A, B" and n["url"] == "https://b/320" and n["image"] == "https://c/x.jpg"
    assert music.song({"id": "z"}) is None and music.song("x") is None        # no stream link -> dropped


def test_collection_and_results():
    c = music.collection({"id": "p1", "title": "Top", "type": "playlist", "image": [{"link": "http://i/1.jpg"}]})
    assert c == {"id": "p1", "kind": "playlist", "title": "Top", "subtitle": "", "image": "https://i/1.jpg"}
    assert music.results({"data": {"results": [1, 2]}}) == [1, 2] and music.results({"data": {"songs": [3]}}) == [3] and music.results({}) == []


def test_home_with_stub(monkeypatch):
    async def fake(path, **p):
        if path == "/search/songs":
            return {"data": {"results": [OLD, OLD, NEW]}}
        return {"data": {"results": [{"id": "p1", "title": "T", "image": []}]}}
    monkeypatch.setattr(music, "fetch", fake)
    d = asyncio.run(music.home())
    assert len(d["rails"]) == len(music.HOME_RAILS) and len(d["rails"][0]["songs"]) == 2        # duplicate removed
    assert d["playlists"] and d["albums"] and d["categories"][0]["id"] == "trending"


def test_home_dead_upstream(monkeypatch):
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
