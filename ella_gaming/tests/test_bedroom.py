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


def test_youtube_songs_mix_and_bedroom(ella, monkeypatch):
    from ella_server import bedroom, music, ytaudio
    yt = [{"id": "yt:aaaaaaaaaaa", "yt": "aaaaaaaaaaa", "title": "Yt One", "artist": "Chan", "duration": 100, "image": "", "url": "yt:aaaaaaaaaaa", "hq": "yt:aaaaaaaaaaa"}]
    jio = [{"id": "j1", "title": "Jio One", "artist": "A", "duration": 90, "image": "", "url": "https://x.saavncdn.com/1.mp4", "hq": "https://x.saavncdn.com/1.mp4"}]

    async def fs(q, n=10): return yt
    async def fj(q, n=20, page=1): return jio
    monkeypatch.setattr(ytaudio, "search", fs); monkeypatch.setattr(music, "songs_for", fj)
    ta = login(ella, ADA)
    s, b, _ = call(ella, "GET", "/api/music/search?type=songs&q=hello", token=ta)
    assert s == 200 and [x["id"] for x in b["songs"]] == ["j1", "yt:aaaaaaaaaaa"]
    s = bedroom.clean_song({"yt": "aaaaaaaaaaa", "title": "T", "url": "https://evil.example/x"}, "Ada")
    assert s["url"] == "yt:aaaaaaaaaaa" and s["yt"] == "aaaaaaaaaaa"
    assert bedroom.clean_song({"yt": "../etc", "title": "T"}, "Ada") is None
    ytfail = []

    async def boom(q, n=10): return ytfail
    monkeypatch.setattr(ytaudio, "search", boom)
    assert [x["id"] for x in call(ella, "GET", "/api/music/search?type=songs&q=hello", token=ta)[1]["songs"]] == ["j1"]    # YouTube down: Jio still answers


def test_youtube_audio_file_endpoint(ella, monkeypatch, tmp_path):
    import urllib.request, urllib.error
    from ella_server import ytaudio
    f = tmp_path / "abcdefghijk.mp3"
    f.write_bytes(b"ID3" + bytes(range(256)) * 200)

    async def ok(vid):
        return f

    async def bad(vid):
        raise RuntimeError("no source")
    ta = login(ella, ADA)

    def get(vid, tok, rng=None):
        rq = urllib.request.Request(f"{ella.url}/api/yt/audio/{vid}?t={tok}", headers={"Range": rng} if rng else {})
        try:
            with urllib.request.urlopen(rq, timeout=10) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, b"", e.headers
    monkeypatch.setattr(ytaudio, "audio_file", ok)
    st, data, hd = get("abcdefghijk", ta)
    assert st == 200 and len(data) == f.stat().st_size and hd["content-type"] == "audio/mpeg"
    st, data, hd = get("abcdefghijk", ta, "bytes=10-19")
    assert st == 206 and data == f.read_bytes()[10:20]          # seeking works
    assert get("abcdefghijk", "nope")[0] == 401
    monkeypatch.setattr(ytaudio, "audio_file", bad)
    assert get("abcdefghijk", ta)[0] == 502                      # app then falls back to the embedded player
    assert not ytaudio.VID.match("../etc/passwd")
