"""ella_server/unified.py: mapping, de-duplication and key validation (no network)."""
import asyncio

from ella_server import unified


class _Resp:
    def __init__(self, data):
        self._d = data

    def json(self):
        return self._d


def test_keys_and_env(monkeypatch):
    monkeypatch.setenv("UNIFIED_API", "=https://a.up.railway.app/, https://b.example.com")
    assert unified.apis() == ["https://a.up.railway.app", "https://b.example.com"] and unified.enabled()
    assert unified.valid("pagalworld:kesariya-mp3") and unified.valid("jiosaavn:KGfDrbWe")
    assert not unified.valid("evil:abc")
    assert not unified.valid("jiosaavn:") and not unified.valid("jiosaavn:a b")
    monkeypatch.delenv("UNIFIED_API")
    monkeypatch.setenv("UNIFIED_SIDECAR", "0")
    assert not unified.enabled()


def test_search_maps_badges_and_drops_previews(monkeypatch):
    monkeypatch.setenv("UNIFIED_API", "https://a.example.com")
    unified._cache.clear()
    rows = [
        {"source": "pagalworld", "sourceId": "p1", "title": "Kesariya", "artist": "Arijit Singh", "duration": 268, "artwork": "https://i/x.jpg"},
        {"source": "gaana", "sourceId": "g1", "title": "Kesariya", "artist": "Arijit Singh, Pritam", "duration": 268},        # same song again: dropped
        {"source": "apple", "sourceId": "a1", "title": "Preview", "artist": "X", "duration": 30, "isPreview": True},
        {"source": "spotify", "sourceId": "s1", "title": "Long mix", "artist": "X", "duration": 5000},
        {"source": "wynk", "sourceId": "w1", "title": "Other", "artist": "Y", "duration": 200},
    ]

    async def fake_get(path, params, timeout):
        assert path == "/search" and params["source"] == "all"
        return _Resp({"songs": rows})
    monkeypatch.setattr(unified, "_get", fake_get)
    out = asyncio.run(unified.search("kesariya"))
    assert [(s["u"], s["via"]) for s in out] == [("pagalworld:p1", "PagalWorld"), ("wynk:w1", "Wynk")]
    assert out[0]["url"] == "u:pagalworld:p1" and out[0]["src"] == "unified" and out[0]["image"] == "https://i/x.jpg"


def test_runs_inside_the_container_when_no_url_is_set(monkeypatch):
    monkeypatch.delenv("UNIFIED_API", raising=False)
    monkeypatch.delenv("UNIFIED_SIDECAR", raising=False)
    assert (unified.APP_DIR / "server.js").exists()
    assert unified.apis() == [unified.SIDECAR] if unified._node() else unified.apis() == []
    monkeypatch.setenv("UNIFIED_SIDECAR", "0")
    assert unified.apis() == []
    monkeypatch.setenv("UNIFIED_API", "https://x.example.com")
    assert unified.apis() == ["https://x.example.com"]                    # an explicit URL always wins


def test_sidecar_really_starts_and_answers(monkeypatch):
    """Starts unified_api/server.js for real and calls /health (the upstream sites are not reachable here, only the server itself is checked)."""
    import pytest
    httpx = pytest.importorskip("httpx")
    if not unified._node():
        pytest.skip("no node")
    monkeypatch.delenv("UNIFIED_API", raising=False)

    async def go():
        await unified._ensure_sidecar()
        async with httpx.AsyncClient(timeout=3) as c:
            return (await c.get(unified.SIDECAR + "/health")).json()
    try:
        d = asyncio.run(go())
    finally:
        unified.stop_sidecar()
    assert d["ok"] and "jiosaavn" in d["sources"]


def test_audio_link_resolves_without_downloading(monkeypatch):
    monkeypatch.setenv("UNIFIED_API", "https://a.example.com")
    unified._links.clear(); unified._bad.clear()
    seen = []

    async def fake_get(path, params, timeout):
        seen.append((path, params["quality"]))
        return _Resp({"audio": {"url": "https://cdn.example.com/a_320.mp3"}})
    monkeypatch.setattr(unified, "_get", fake_get)
    assert asyncio.run(unified.audio_link("pagalworld:p1")) == "https://cdn.example.com/a_320.mp3"
    assert asyncio.run(unified.audio_link("pagalworld:p1")) == "https://cdn.example.com/a_320.mp3" and seen == [("/stream", "320")]   # second call: from memory
    try:
        asyncio.run(unified.audio_link("evil:x"))
        assert False
    except RuntimeError:
        pass


def test_mix_drops_duplicates_and_songs_that_cannot_play(monkeypatch):
    monkeypatch.setenv("UNIFIED_API", "https://a.example.com")
    unified._cache.clear(); unified._links.clear(); unified._bad.clear()
    rows = [
        {"source": "pagalworld", "sourceId": "p1", "title": "New Song", "artist": "Artist", "duration": 200},
        {"source": "gaana", "sourceId": "g1", "title": "Plays Via Match", "artist": "Artist", "duration": 200},
        {"source": "apple", "sourceId": "a1", "title": "Cannot Play", "artist": "Artist", "duration": 200},
        {"source": "wynk", "sourceId": "w1", "title": "Already Here", "artist": "Artist", "duration": 200},
    ]

    async def fake_get(path, params, timeout):
        if path == "/search":
            return _Resp({"songs": rows})
        if params["id"] == "a1":
            raise RuntimeError("NO_FULL_AUDIO")
        return _Resp({"audio": {"url": "https://cdn.example.com/x.mp3"}})
    monkeypatch.setattr(unified, "_get", fake_get)
    saavn = [{"title": "Already Here", "artist": "Artist, Other"}]
    out = asyncio.run(unified.mix("q", saavn))
    assert [x["title"] for x in out] == ["New Song", "Plays Via Match"]            # duplicate dropped, the one with no full audio dropped
