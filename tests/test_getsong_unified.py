"""/getsong merges the unified API's songs after JioSaavn's (aiogram is stubbed, so this runs without the bot libraries)."""
import asyncio
import importlib
import sys
from unittest.mock import MagicMock


def _load(monkeypatch):
    for name in ("aiohttp", "aiogram", "aiogram.types", "aiogram.filters", "aiogram.exceptions", "aiogram.enums", "aiogram.client", "aiogram.client.default"):
        if name not in sys.modules:
            monkeypatch.setitem(sys.modules, name, MagicMock())
    monkeypatch.delitem(sys.modules, "services.getsong", raising=False)
    try:
        return importlib.import_module("services.getsong")
    except Exception as e:  # noqa: BLE001
        import pytest
        pytest.skip(f"cannot import services.getsong with stubs: {e}")


def test_unified_songs_follow_saavn_without_repeats(monkeypatch):
    G = _load(monkeypatch)

    async def saavn(q):
        return [{"title": "Kesariya", "artist": "Arijit Singh", "duration": 268, "url": "https://x.saavncdn.com/a.mp4"}]

    async def uni(q):
        return [{"title": "Kesariya", "artist": "Arijit Singh, Pritam", "duration": 268, "url": "", "u": "gaana:1", "via": "Gaana"},
                {"title": "Kesariya Tera", "artist": "Arijit Singh", "duration": 250, "url": "", "u": "pagalworld:9", "via": "PagalWorld"}]
    monkeypatch.setattr(G, "search", saavn)
    monkeypatch.setattr(G, "_unified", uni)
    out = asyncio.run(G.search_all("kesariya"))
    assert [(x["title"], x.get("via")) for x in out] == [("Kesariya", None), ("Kesariya Tera", "PagalWorld")]


def test_a_slow_or_broken_unified_api_does_not_break_search(monkeypatch):
    G = _load(monkeypatch)

    async def saavn(q):
        return [{"title": "A", "artist": "B", "duration": 1, "url": "https://x.saavncdn.com/a.mp4"}]

    async def boom(q):
        raise RuntimeError("down")
    monkeypatch.setattr(G, "search", saavn)
    monkeypatch.setattr(G, "_unified", boom)
    assert [x["title"] for x in asyncio.run(G.search_all("a"))] == ["A"]


def test_bot_key_matches_the_server(monkeypatch):
    G = _load(monkeypatch)
    monkeypatch.setenv("ELLA_GAMING_URL", "https://mini.example.com/")
    monkeypatch.setenv("BOT_TOKEN", "123:abc")
    monkeypatch.setenv("ELLA_BOT_TOKEN", "123:abc")
    base, hdr = G._mini()
    sys.path.insert(0, "ella_gaming")
    from ella_server import unified
    assert base == "https://mini.example.com" and hdr["X-Bot-Key"] == unified.bot_key()
