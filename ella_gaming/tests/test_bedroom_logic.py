import asyncio
from ella_server import bedroom as b


class C:
    def __init__(s): s.out = []; s.dead = False
    def push(s, m): s.out.append(m)


def mk():
    host = {"id": 1, "name": "H", "photo": ""}
    r = b.Room("ABCDEF", host, False)
    c = C()
    r.members[1] = {"id": 1, "name": "H", "photo": "", "conns": [c], "joined": 1}
    r.members[2] = {"id": 2, "name": "G", "photo": "", "conns": [C()], "joined": 2}
    return r, c, host, {"id": 2, "name": "G", "photo": ""}


def song(i):
    return {"id": f"s{i}", "title": f"T{i}", "artist": "A", "url": f"https://x/{i}.mp3", "duration": 200, "image": ""}


def test_chat_react_activity_and_permissions():
    async def run():
        r, hc, h, g = mk()
        for i in range(3):
            b.apply(r, h, {"t": "add", "song": song(i)}, hc)
        assert len(r.queue) == 3
        b.apply(r, g, {"t": "chat", "text": "  hi   there "}, C())
        assert list(r.chat)[-1]["x"] == "hi there"
        b.apply(r, g, {"t": "react", "e": "🔥"}, C())
        b.apply(r, g, {"t": "react", "e": "zz"}, C())
        assert b.apply(r, g, {"t": "pause"}, C()) is True and b.apply(r, g, {"t": "play"}, C()) is True
        assert b.apply(r, g, {"t": "next"}, C()) is True
        assert r.idx == 1
        # host locks control
        b.apply(r, h, {"t": "perm", "control": "host"}, hc)
        gc = C()
        assert b.apply(r, g, {"t": "next"}, gc) is False and gc.out[-1]["code"] == "locked"
        assert b.apply(r, h, {"t": "next"}, hc) is True
        assert b.apply(r, g, {"t": "perm", "control": "all"}, C()) is False and r.control == "host"
        b.apply(r, h, {"t": "perm", "adds": "host"}, hc)
        gc = C()
        assert b.apply(r, g, {"t": "add", "song": song(9)}, gc) is False
        acts = [m["x"] for m in hc.out if m.get("t") == "act"]
        assert any("skipped" in x for x in acts) and any("rules" in x for x in acts)
    asyncio.run(run())


def test_repeat_and_shuffle():
    r, hc, h, g = mk()
    for i in range(4):
        b.apply(r, h, {"t": "add", "song": song(i)}, hc)
    b.apply(r, h, {"t": "jump", "i": 3}, hc)
    b.apply(r, h, {"t": "repeat", "v": "all"}, hc)
    b.apply(r, h, {"t": "ended", "i": 3}, hc)
    assert r.idx == 0
    b.apply(r, h, {"t": "repeat", "v": "one"}, hc)
    b.apply(r, h, {"t": "ended", "i": 0}, hc)
    assert r.idx == 0 and r.playing
    b.apply(r, h, {"t": "shuffle"}, hc)
    assert sorted(x["id"] for x in r.queue) == ["s0", "s1", "s2", "s3"]


def test_group_card_text_shows_listeners_and_song():
    r, hc, h, g = mk()
    assert "Quiet right now" in b.card_text(None)
    b.apply(r, h, {"t": "add", "song": song(1)}, hc)
    t = b.card_text(r)
    assert "2</b> listening" in t and "T1" in t and "H, G" in t and "▶️" in t
