"""Music library: liked songs, playlists, history, backup / restore (ella_server/library.py)."""
from test_backend import BOB, call, login

S1 = {"id": "s1", "title": "One", "artist": "A", "url": "https://aac.saavncdn.com/1.mp3", "image": "https://c.saavncdn.com/1.jpg", "duration": 100}
S2 = {"id": "s2", "title": "Two", "artist": "B", "url": "https://aac.saavncdn.com/2.mp3"}
L = "/api/music/library"


def test_likes_history_playlists(ella):
    t, b = login(ella), login(ella, BOB)
    assert call(ella, "GET", L)[0] == 401
    assert call(ella, "PUT", L + "/likes", {"song": S1}, token=t)[0] == 200
    assert call(ella, "PUT", L + "/likes", {"song": {"id": "x", "url": "http://evil/x.mp3"}}, token=t)[0] == 400   # only https audio
    assert call(ella, "POST", L + "/history", {"song": S2}, token=t)[0] == 200
    o = call(ella, "GET", L, token=t)[1]
    assert [s["id"] for s in o["likes"]] == ["s1"] and [s["id"] for s in o["recent"]] == ["s2"] and o["playlists"] == []
    assert call(ella, "GET", L, token=b)[1]["likes"] == []                                       # per-player isolation
    s, pl, _ = call(ella, "POST", L + "/playlists", {"name": "  Road   trip ", "song": S1}, token=t)
    assert s == 200 and pl["name"] == "Road trip"
    pid = pl["id"]
    assert call(ella, "POST", f"{L}/playlists/{pid}/songs", {"song": S2}, token=t)[1]["added"] is True
    assert call(ella, "POST", f"{L}/playlists/{pid}/songs", {"song": S2}, token=t)[1]["duplicate"] is True
    assert [s["id"] for s in call(ella, "GET", f"{L}/playlists/{pid}", token=t)[1]["songs"]] == ["s1", "s2"]
    assert call(ella, "GET", f"{L}/playlists/{pid}", token=b)[0] == 404                          # not someone else's
    assert call(ella, "PATCH", f"{L}/playlists/{pid}", {"name": "Drive"}, token=b)[0] == 404
    assert call(ella, "PATCH", f"{L}/playlists/{pid}", {"name": "Drive"}, token=t)[1]["name"] == "Drive"
    assert call(ella, "DELETE", f"{L}/playlists/{pid}/songs", {"id": "s1"}, token=t)[0] == 200
    o = call(ella, "GET", L, token=t)[1]
    assert o["playlists"][0]["count"] == 1 and o["playlists"][0]["name"] == "Drive"
    # backup -> wipe -> restore
    bk = call(ella, "GET", L + "/backup", token=t)[1]
    assert bk["app"] == "ella-music" and bk["likes"][0]["id"] == "s1" and bk["playlists"][0]["songs"][0]["id"] == "s2"
    assert call(ella, "POST", L + "/restore", bk, token=b)[1] == {"likes": 1, "playlists": 1}
    ob = call(ella, "GET", L, token=b)[1]
    assert ob["likes"][0]["id"] == "s1" and ob["playlists"][0]["count"] == 1
    assert call(ella, "POST", L + "/restore", {"app": "other"}, token=b)[0] == 400
    assert call(ella, "DELETE", f"{L}/playlists/{pid}", token=t)[0] == 200
    assert call(ella, "DELETE", L + "/likes", {"id": "s1"}, token=t)[0] == 200
    assert call(ella, "GET", L, token=t)[1]["likes"] == []
