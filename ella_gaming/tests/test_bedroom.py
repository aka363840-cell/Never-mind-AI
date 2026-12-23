"""Bedroom: live listening rooms (HTTP + WebSocket)."""
from __future__ import annotations

import json
import time

import pytest
from websockets.sync.client import connect

from conftest import make_init_data
from test_backend import ADA, BOB, call, login

SONG = {"id": "s1", "title": "One", "artist": "A", "duration": 200, "url": "https://aac.saavncdn.com/1.mp4", "image": "https://c.saavncdn.com/1.jpg"}
SONG2 = {**SONG, "id": "s2", "title": "Two", "url": "https://aac.saavncdn.com/2.mp4"}


def ws(srv, code, token):
    return connect(f"ws://127.0.0.1:{srv.port}/ws/bedroom/{code}?t={token}", open_timeout=5)


def recv(c, t="state", n=15):
    for _ in range(n):
        m = json.loads(c.recv(timeout=5))
        if m["t"] == t:
            return m
    raise AssertionError("no " + t)


def last_state(c):
    """Drain until quiet; return the newest state."""
    st = recv(c)
    while True:
        try:
            m = json.loads(c.recv(timeout=0.3))
        except TimeoutError:
            return st
        if m["t"] == "state":
            st = m


@pytest.fixture(autouse=True)
def _clean():
    from ella_server import bedroom
    bedroom.ROOMS.clear()
    yield
    bedroom.ROOMS.clear()


@pytest.fixture()
def two(ella):
    ta, tb = login(ella, ADA), login(ella, BOB)
    s, b, _ = call(ella, "POST", "/api/bedroom/rooms", {}, ta)
    assert s == 200 and len(b["code"]) == 6
    return ella, ta, tb, b["code"]


def test_sync_between_two_members(two):
    ella, ta, tb, code = two
    a, b = ws(ella, code, ta), ws(ella, code, tb)
    try:
        recv(a); st = last_state(b)
        assert {m["name"] for m in st["room"]["members"]} == {"Ada", "Bob"}
        b.send(json.dumps({"t": "add", "song": SONG}))
        st = recv(a)
        while not st["room"]["queue"]:
            st = recv(a)
        assert st["room"]["playing"] and st["room"]["idx"] == 0 and st["room"]["queue"][0]["by"] == "Bob"
        a.send(json.dumps({"t": "pause"}))
        st = recv(b)
        while st["room"]["playing"]:
            st = recv(b)
        a.send(json.dumps({"t": "seek", "pos": 42}))
        st = recv(b)
        while abs(st["room"]["pos"] - 42) > 1:
            st = recv(b)
        a.send(json.dumps({"t": "add", "song": SONG2}))
        a.send(json.dumps({"t": "next"}))
        st = recv(b)
        while st["room"]["idx"] != 1:
            st = recv(b)
        assert st["room"]["playing"]
        a.send(json.dumps({"t": "ended", "i": 0}))          # stale report for the previous song: ignored
        a.send(json.dumps({"t": "sync"}))
        assert last_state(a)["room"]["idx"] == 1
    finally:
        a.close(); b.close()


def test_bad_song_rejected(two):
    ella, ta, tb, code = two
    a = ws(ella, code, ta)
    try:
        recv(a)
        a.send(json.dumps({"t": "add", "song": {**SONG, "url": "javascript:alert(1)"}}))
        a.send(json.dumps({"t": "sync"}))
        assert recv(a)["room"]["queue"] == []
    finally:
        a.close()


def test_host_close_removes_room(two):
    ella, ta, tb, code = two
    a, b = ws(ella, code, ta), ws(ella, code, tb)
    try:
        recv(a); recv(b)
        assert code in [r["code"] for r in call(ella, "GET", "/api/bedroom/rooms", token=tb)[1]["rooms"]]
        s, body, _ = call(ella, "POST", f"/api/bedroom/rooms/{code}/close", {}, tb)
        assert s == 403                                       # not the host
        b.send(json.dumps({"t": "close"}))
        a.send(json.dumps({"t": "sync"}))
        assert recv(a, "state") is not None
        s, body, _ = call(ella, "POST", f"/api/bedroom/rooms/{code}/close", {}, ta)
        assert s == 200
        assert recv(b, "closed")
        assert code not in [r["code"] for r in call(ella, "GET", "/api/bedroom/rooms", token=tb)[1]["rooms"]]
        assert call(ella, "GET", f"/api/bedroom/rooms/{code}", token=tb)[0] == 404
    finally:
        a.close(); b.close()


def test_list_shows_only_rooms_with_listeners(two):
    ella, ta, tb, code = two
    assert call(ella, "GET", "/api/bedroom/rooms", token=tb)[1]["rooms"] == []      # created, nobody inside yet
    a = ws(ella, code, ta)
    try:
        recv(a)
        r = call(ella, "GET", "/api/bedroom/rooms", token=tb)[1]["rooms"]
        assert r[0]["online"] == 1 and r[0]["members"][0]["name"] == "Ada" and r[0]["host_name"] == "Ada"
    finally:
        a.close()


def test_host_transfers_when_host_leaves(two):
    ella, ta, tb, code = two
    a, b = ws(ella, code, ta), ws(ella, code, tb)
    recv(a); recv(b)
    a.close()
    st = recv(b)
    while len(st["room"]["members"]) != 1:
        st = recv(b)
    assert st["room"]["host"] == 2002
    b.close()


def test_group_room_and_auth(ella):
    ta = login(ella, ADA)
    s, b, _ = call(ella, "POST", "/api/bedroom/rooms", {"group": "-1005825644744"}, ta)
    assert s == 200 and b["code"] == "G1005825644744"
    assert call(ella, "POST", "/api/bedroom/rooms", {"group": "abc"}, ta)[0] == 400
    assert call(ella, "GET", "/api/bedroom/rooms")[0] == 401
    c = ws(ella, b["code"], "bad")
    assert json.loads(c.recv(timeout=5))["code"] == "unauthorized"
    c = ws(ella, "ZZZZZZ", ta)
    assert json.loads(c.recv(timeout=5))["code"] == "no_room"


def test_own_room_limit(ella):
    ta = login(ella, ADA)
    for _ in range(2):
        assert call(ella, "POST", "/api/bedroom/rooms", {}, ta)[0] == 200
    assert call(ella, "POST", "/api/bedroom/rooms", {}, ta)[0] == 409


def test_extra_catalogue(ella, monkeypatch, tmp_path):
    import urllib.request, urllib.error
    from ella_server import app as appmod, bedroom, extra
    s = extra._to_song({"id": "vXXE9ZhXTuI", "title": "Tere Naina (Official Video) | Shah Rukh Khan", "channel": "Sony", "duration": 284,
                        "thumbnail": "https://i.ytimg.com/vi/x/hq.jpg"})
    assert s["x"] == "vXXE9ZhXTuI" and s["url"] == "x:vXXE9ZhXTuI" and s["title"] == "Tere Naina" and s["artist"] == "Sony"
    assert extra._to_song({"id": "../bad"}) is None and not extra.enabled()
    # bedroom accepts the song, but the audio address is always ours
    ok = bedroom.clean_song({"x": "vXXE9ZhXTuI", "title": "T", "url": "https://evil.example/a.mp3"}, "ada")
    assert ok["url"] == "x:vXXE9ZhXTuI" and ok["x"] == "vXXE9ZhXTuI"
    assert bedroom.clean_song({"x": "bad id", "url": "https://a/b"}, "ada") is None
    # Pandujaat songs are resolved server-side too, and keep their source tag
    ok = bedroom.clean_song({"p": "kesariya-mp3-song", "title": "Kesariya", "url": "", "src": "pandujaat", "via": "Apple Music"}, "ada")
    assert ok["url"] == "p:kesariya-mp3-song" and ok["p"] == "kesariya-mp3-song" and ok["via"] == "Apple Music"
    assert bedroom.clean_song({"p": "../bad", "title": "T", "url": ""}, "ada") is None
    # audio endpoint
    f = tmp_path / "vXXE9ZhXTuI.mp3"
    f.write_bytes(b"ID3" + bytes(range(256)) * 200)
    ta = login(ella, ADA)

    def get(tok, rng=None):
        rq = urllib.request.Request(f"{ella.url}/api/x/audio/vXXE9ZhXTuI?t={tok}", headers={"Range": rng} if rng else {})
        try:
            with urllib.request.urlopen(rq, timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, b""

    async def ok_(vid):
        return f

    async def bad(vid):
        raise RuntimeError("x")
    monkeypatch.setattr(extra, "audio_file", ok_)
    assert get(ta)[0] == 200 and get(ta, "bytes=5-14") == (206, f.read_bytes()[5:15]) and get("nope")[0] == 401
    monkeypatch.setattr(extra, "audio_file", bad)
    assert get(ta)[0] == 502


def test_extra_keys_rotate(monkeypatch):
    from ella_server import extra
    monkeypatch.setenv("EXTRA_API_KEY", " k1 , k2,k3 ")
    extra._used.clear(); extra._dead.clear()
    assert extra.keys() == ["k1", "k2", "k3"] and extra.enabled()
    seen = [extra._pick() for _ in range(6)]
    assert sorted(seen) == ["k1", "k1", "k2", "k2", "k3", "k3"]        # load spread evenly
    extra._dead.update({"k1", "k2"})
    assert extra._pick() == "k3"
    extra._dead.add("k3")
    assert extra._pick() is None
    extra._used.clear(); extra._dead.clear()


def test_more_songs_button_only_calls_extra_on_demand(ella, monkeypatch):
    import json, urllib.request
    from ella_server import extra, music, pandujaat, unified
    monkeypatch.setattr(unified, "enabled", lambda: False)
    monkeypatch.setattr(pandujaat, "enabled", lambda: False)
    calls = {"extra": 0}

    async def fake_extra(q, limit=8):
        calls["extra"] += 1
        return [{"id": "x:vXXE9ZhXTuI", "x": "vXXE9ZhXTuI", "title": "T", "artist": "A", "url": "x:vXXE9ZhXTuI", "hq": "x:vXXE9ZhXTuI", "duration": 1, "image": "", "album": ""}]

    async def fake_jio(q, n, page):
        return [{"id": "j1", "title": "J", "artist": "A", "url": "https://x.saavncdn.com/a.mp4", "hq": "https://x.saavncdn.com/a.mp4", "duration": 1, "image": "", "album": ""}]
    monkeypatch.setattr(extra, "search", fake_extra)
    monkeypatch.setattr(extra, "enabled", lambda: True)
    monkeypatch.setattr(music, "songs_for", fake_jio)
    ta = login(ella, ADA)
    s, b, _ = call(ella, "GET", "/api/music/search?type=songs&q=hello", token=ta)
    assert s == 200 and [x["id"] for x in b["songs"]] == ["j1"] and b["more"] is True and calls["extra"] == 0   # a plain search costs no credit
    s, b, _ = call(ella, "GET", "/api/music/search?type=songs&src=extra&q=hello", token=ta)
    assert s == 200 and b["songs"][0]["x"] == "vXXE9ZhXTuI" and calls["extra"] == 1
    s, b, _ = call(ella, "GET", "/api/music/search?type=songs&page=2&q=hello", token=ta)
    assert b["more"] is False and calls["extra"] == 1


def test_first_list_has_both_apis_and_more_calls_only_the_credit_one(ella, monkeypatch):
    from ella_server import extra, music, pandujaat, unified
    calls = {"u": 0, "x": 0}

    async def fake_u(q, limit=12):
        calls["u"] += 1
        return [{"id": "u:pagalworld:kesariya", "u": "pagalworld:kesariya", "title": "K", "artist": "A", "url": "u:pagalworld:kesariya", "hq": "u:pagalworld:kesariya",
                 "duration": 1, "image": "", "album": "", "via": "PagalWorld", "src": "unified"}]

    async def fake_x(q, limit=8):
        calls["x"] += 1
        return []

    async def fake_jio(q, n, page):
        return [{"id": "j1", "title": "J", "artist": "A", "url": "https://x.saavncdn.com/a.mp4", "hq": "https://x.saavncdn.com/a.mp4", "duration": 1, "image": "", "album": ""}]
    unified._cache.clear()
    monkeypatch.setattr(pandujaat, "enabled", lambda: False)
    monkeypatch.setattr(unified, "search", fake_u)
    monkeypatch.setattr(unified, "enabled", lambda: True)
    monkeypatch.setattr(extra, "search", fake_x)
    monkeypatch.setattr(extra, "enabled", lambda: True)
    monkeypatch.setattr(music, "songs_for", fake_jio)
    ta = login(ella, ADA)
    s, b, _ = call(ella, "GET", "/api/music/search?type=songs&q=hello", token=ta)
    assert [x["id"] for x in b["songs"]] == ["j1", "u:pagalworld:kesariya"] and b["more"] is True and calls == {"u": 1, "x": 0}   # both APIs, no credit used
    s, b, _ = call(ella, "GET", "/api/music/search?type=songs&src=extra&q=hello", token=ta)
    assert calls == {"u": 1, "x": 1}
