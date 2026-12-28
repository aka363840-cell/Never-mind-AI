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


def test_bot_backup_restore_and_import(ella, monkeypatch):
    import hashlib
    import hmac
    from conftest import BOT_TOKEN
    from ella_server import app as server
    t = login(ella)
    key = {"X-Ella-Key": hmac.new(BOT_TOKEN.encode(), b"bedroom-bot", hashlib.sha256).hexdigest()}
    # the bot is signed with the bot token; anything else is refused
    assert call(ella, "GET", L + "/bot/backup?uid=1001")[0] == 403
    assert call(ella, "GET", L + "/bot/backup?uid=1001", headers={"X-Ella-Key": "nope"})[0] == 403
    s, r, _ = call(ella, "POST", L + "/bot/restore?uid=1001", {"app": "ella-music", "likes": [S1], "playlists": [{"name": "Mix", "songs": [S2]}]}, headers=key)
    assert s == 200 and r == {"likes": 1, "playlists": 1}
    bk = call(ella, "GET", L + "/bot/backup?uid=1001", headers=key)[1]
    assert bk["likes"][0]["id"] == "s1" and bk["playlists"][0]["name"] == "Mix"
    assert call(ella, "GET", L, token=t)[1]["likes"][0]["id"] == "s1"                            # the same library the app shows

    async def fake_mixed(q, page=1, limit=50):                                                   # import: every line is searched
        return [{"id": "f-" + q[:3], "title": q, "artist": "X", "url": "https://aac.saavncdn.com/" + q[:3] + ".mp3"}] if q != "zzz" else []
    monkeypatch.setattr(server, "_mixed", fake_mixed)
    s, d, _ = call(ella, "POST", L + "/playlists/import", {"name": "Imp", "lines": ["abc one", "def two", "zzz", "abc one"]}, token=t)
    assert s == 200 and d["added"] == 2 and d["missed"] == 1
    assert call(ella, "POST", L + "/playlists/import", {"lines": ["zzz"]}, token=t)[0] == 404


def test_related_autoplay_mix(ella, monkeypatch):
    """Autoplay: Saavn suggestions first, same film + artist next, unified songs mixed in, PagalWorld only a small share, no edits, no repeats."""
    from ella_server import music, unified
    img = "https://c.saavncdn.com/x.jpg"

    def sv(i, t, a="Arijit"):
        return {"id": f"sv{i}", "title": t, "artist": a, "image": img, "url": "https://aac.saavncdn.com/x.mp3", "duration": 200}

    async def sugg(sid, limit=20):
        return [sv(1, "Similar One"), sv(2, "Similar Two"), sv(3, "Playing Song (Remix)")]

    async def songs_for(q, limit=20, page=1):
        return [sv(4, "Same Film Track", "Other"), sv(1, "Similar One"), sv(5, "Artist Track"), sv(6, "Lofi Slowed Track")]

    async def mix(q, saavn, limit=20):
        return [{**sv(7, "Uni Track"), "via": "Gaana"}, {**sv(8, "Pagal One"), "via": "PagalWorld"}, {**sv(9, "Pagal Two"), "via": "PagalWorld"}]
    monkeypatch.setattr(music, "suggestions", sugg)
    monkeypatch.setattr(music, "songs_for", songs_for)
    monkeypatch.setattr(unified, "mix", mix)
    monkeypatch.setattr(unified, "enabled", lambda: True)
    from ella_server import ytmusic

    async def yt_search(q, limit=12):
        return [{**sv(10, "YT One"), "via": "YT Music"}, {**sv(11, "YT Two"), "via": "YT Music"}]
    monkeypatch.setattr(ytmusic, "search", yt_search)
    monkeypatch.setattr(ytmusic, "enabled", lambda: True)
    t = login(ella)
    s, d, _ = call(ella, "GET", "/api/music/related?title=Playing+Song&artist=Someone&album=Film&id=abc123", token=t)
    titles = [x["title"] for x in d["songs"]]
    assert s == 200 and titles[0] == "Similar One" and "Uni Track" in titles
    assert "Playing Song (Remix)" not in titles and "Lofi Slowed Track" not in titles       # the same song and edits stay out
    assert titles.count("Similar One") == 1 and {"YT One", "YT Two", "Pagal One", "Pagal Two"} <= set(titles)
    assert d["more"] is False                                                               # everything fitted into the first 10


def test_related_twelve_per_press(ella, monkeypatch):
    """10 per page: 4 JioSaavn, 3 unified (PagalWorld inside), 3 YT Music; "More" (page 2) brings the next 10."""
    from ella_server import music, unified, ytmusic
    img = "https://c.saavncdn.com/x.jpg"

    def mk(prefix, n, via=None):
        return [{"id": f"{prefix}{i}", "title": f"{prefix} song {chr(97 + i)}", "artist": "Arijit", "image": img, "url": "https://aac.saavncdn.com/x.mp3", "duration": 200,
                 **({"via": via} if via else {})} for i in range(n)]

    async def sugg(sid, limit=20):
        return mk("Sv", 10)

    async def songs_for(q, limit=20, page=1):
        return []

    async def mix(q, saavn, limit=20):
        return mk("Un", 10, "Gaana") + mk("Pg", 6, "PagalWorld")

    async def yt_search(q, limit=12):
        return mk("Yt", 6, "YT Music")
    monkeypatch.setattr(music, "suggestions", sugg)
    monkeypatch.setattr(music, "songs_for", songs_for)
    monkeypatch.setattr(unified, "mix", mix)
    monkeypatch.setattr(unified, "enabled", lambda: True)
    monkeypatch.setattr(ytmusic, "search", yt_search)
    monkeypatch.setattr(ytmusic, "enabled", lambda: True)
    t = login(ella)
    q = "/api/music/related?title=Now&artist=Someone&id=abc123&page="
    d1 = call(ella, "GET", q + "1", token=t)[1]
    kinds = lambda d: ["Un" if x["id"][:2] in ("Un", "Pg") else x["id"][:2] for x in d["songs"]]
    assert len(d1["songs"]) == 10 and d1["more"] is True
    assert [kinds(d1).count(k) for k in ("Sv", "Un", "Yt")] == [4, 3, 3]
    assert any(x["id"].startswith("Pg") for x in d1["songs"])
    d2 = call(ella, "GET", q + "2", token=t)[1]
    assert len(d2["songs"]) == 10 and not {x["id"] for x in d1["songs"]} & {x["id"] for x in d2["songs"]}
    assert [kinds(d2).count(k) for k in ("Sv", "Un", "Yt")] == [4, 3, 3]
    d3 = call(ella, "GET", q + "3", token=t)[1]
    d4 = call(ella, "GET", q + "4", token=t)[1]
    assert d3["more"] is True and len(d3["songs"]) == 10                                  # a dry source (YT) hands its slots on
    assert d4["more"] is False and 0 < len(d4["songs"]) < 10 and call(ella, "GET", q + "9", token=t)[1]["songs"] == []


def test_related_same_artist_is_capped(ella, monkeypatch):
    """Autoplay = same vibe, not same artist: the playing artist fills at most 4 slots, the rest are other artists."""
    from ella_server import music, unified, ytmusic
    img = "https://c.saavncdn.com/x.jpg"
    row = lambda i, a: {"id": f"r{i}", "title": f"Track {i}", "artist": a, "image": img, "url": "https://aac.saavncdn.com/x.mp3", "duration": 200}

    async def sugg(sid, limit=20):
        return [row(i, "Arijit") for i in range(8)] + [row(20 + i, "Other") for i in range(4)]

    async def none(*a, **k):
        return []
    monkeypatch.setattr(music, "suggestions", sugg)
    monkeypatch.setattr(music, "songs_for", none)
    monkeypatch.setattr(unified, "enabled", lambda: False)
    monkeypatch.setattr(ytmusic, "enabled", lambda: False)
    t = login(ella)
    d = call(ella, "GET", "/api/music/related?title=Now&artist=Arijit&id=abc123", token=t)[1]
    assert sum(1 for x in d["songs"] if x["artist"] == "Arijit") == 4 and sum(1 for x in d["songs"] if x["artist"] == "Other") == 4
