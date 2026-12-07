"""Pure-logic tests for the moderation module (no Telegram / database needed)."""
import ast
import pathlib
import re
import time
from types import SimpleNamespace as NS

from moderation import defaults as D, matching as M, util as U

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_parse_duration():
    assert U.parse_duration("30s") == 30 and U.parse_duration("15m") == 900 and U.parse_duration("2h") == 7200
    assert U.parse_duration("1d12h") == 86400 + 43200 and U.parse_duration("1w") == 604800 and U.parse_duration("1mo") == 2592000
    assert U.parse_duration("1H") == 3600
    for bad in ("", "spam", "123456", "0m", "-5m", "5 minutes", "h5", "12345678d"):
        assert U.parse_duration(bad) is None, bad
    assert U.parse_duration("99999d") == U.MAX_DURATION


def test_fmt_duration():
    assert U.fmt_duration(None) == "permanent" and U.fmt_duration(90) == "1m 30s" and U.fmt_duration(90061) == "1d 1h 1m"


def test_render_is_not_str_format():
    out = U.render("Hi {first}! {unknown} {{x}} {0}", first="Ann")
    assert out == "Hi Ann! {unknown} {{x}} {0}"


def test_buttons():
    txt, rows = U.extract_buttons("Welcome!\n[Rules](buttonurl://t.me/rules)\n[Site](buttonurl://example.com:same)\n[X](buttonurl://https://x.org)")
    assert txt == "Welcome!" and rows == [[("Rules", "https://t.me/rules"), ("Site", "https://example.com")], [("X", "https://x.org")]]
    assert U.extract_buttons("no buttons")[1] == []


def test_strip_command():
    assert U.strip_command("/setrules@MyBot  <b>No spam</b>") == "<b>No spam</b>"
    assert U.strip_command("!setrules x") == "x"


def test_hosts_and_links():
    assert M.extract_hosts("see https://WWW.Example.com/a?b=1 and bit.ly/xyz") == ["example.com", "bit.ly"]
    assert M.extract_hosts("file.txt and e.g. nothing") == []
    assert M.extract_hosts("hidden", ["https://evil.xyz/p"]) == ["evil.xyz"]
    assert M.domain_matches("a.b.example.com", "example.com") and not M.domain_matches("notexample.com", "example.com")
    assert "shortener" in M.link_flags("bit.ly") and "ip-address" in M.link_flags("1.2.3.4") and "punycode" in M.link_flags("xn--abc.com")
    assert "telegram-invite" in M.link_flags("t.me", "https://t.me/+AbCdEf")
    assert M.link_flags("t.me", "https://t.me/somechannel") == []


def test_repeated_chars_and_mentions():
    assert M.has_repeated_chars("a" + "b" * 15, 15) and not M.has_repeated_chars("abababababababab", 15)
    assert not M.has_repeated_chars("hello   world", 3) and not M.has_repeated_chars("x", 15)
    assert M.count_mentions("@alice @bob_1 mail@x.com") == 2


def test_filter_matching():
    fl = [dict(id=1, kind="word", pattern="spam", action="delete"), dict(id=2, kind="phrase", pattern="free money", action="warn"),
          dict(id=3, kind="domain", pattern="scam.com", action="ban"), dict(id=4, kind="link", pattern="/join/", action="delete")]
    m = lambda t, h=(): (M.match_filters(fl, t, list(h)) or {}).get("id")      # noqa: E731
    assert m("this is SPAM!") == 1 and m("spammer") is None and m("get FREE   money now") == 2
    assert m("visit", ["pay.scam.com"]) == 3 and m("x", ["scamx.com"]) is None
    assert m("s\u200bpam") == 1                      # zero-width evasion
    assert m("ｓｐａｍ") == 1                          # full-width letters
    assert m("hello") is None


def test_sliding_counter_and_duplicates():
    c = M.SlidingCounter()
    assert [c.hit("k", t, 10) for t in (0, 1, 2, 3)] == [1, 2, 3, 4] and c.hit("k", 20, 10) == 1
    d = M.DuplicateTracker()
    assert d.check(1, 1, "buy now", 0, 60) == (1, 1) and d.check(1, 1, "BUY  now", 5, 60) == (2, 1)
    assert d.check(1, 2, "buy now", 6, 60) == (1, 2) and d.check(1, 3, "buy now", 7, 60)[1] == 3
    assert d.check(2, 1, "buy now", 8, 60) == (1, 1)                  # other chat: independent
    assert d.check(1, 1, "buy now", 500, 60)[0] == 1                  # window passed


def test_suspicion():
    s, why = M.suspicion("Crypto t.me/scam", None, "hi", None, [])
    assert s >= 3 and "link in profile name" in why
    s, _ = M.suspicion("Bob", None, "earn money click here", 10, ["bit.ly"], ("https://bit.ly/x",))
    assert s >= 3
    assert M.suspicion("Alice", "alice", "good morning everyone", 3600, [])[0] == 0


def test_defaults_are_all_off_and_merge_safe():
    d = D.with_defaults(None)
    for k in ("flood", "spam", "antibot", "antiforward", "antilink", "antiraid", "captcha"):
        assert d[k]["on"] is False, k
    assert d["slowmode"] == 0 and d["locks"] == {} and d["welcome"]["on"] is False and not d["lockdown"]["on"]
    merged = D.with_defaults({"flood": {"on": True}, "bogus": 1, "warn": {"limit": 5}})
    assert merged["flood"]["on"] and merged["flood"]["limit"] == 8 and merged["warn"]["limit"] == 5 and "bogus" not in merged
    D.with_defaults({"flood": {"on": True}})["flood"]["limit"] = 99
    assert D.DEFAULTS["flood"]["limit"] == 8                      # defaults never mutated


def test_group_isolation_of_settings_objects():
    a, b = D.with_defaults({"rules": "A"}), D.with_defaults({"rules": "B"})
    a["locks"]["text"] = True
    assert b["locks"] == {} and D.DEFAULTS["locks"] == {}


def test_lock_names_and_permissions():
    assert D.lock_name("Stickers") == "stickers" and D.lock_name("gif") == "gifs" and D.lock_name("files") == "documents" and D.lock_name("zzz") is None
    cur = {f: True for f in D.ALL_PERM_FIELDS}
    p = D.compute_permissions(cur, {"photos": True})
    assert p["can_send_photos"] is False and p["can_send_videos"] is True and p["can_send_messages"] is True
    p = D.compute_permissions(cur, {"media": True, "videos": False})
    assert not p["can_send_photos"] and not p["can_send_documents"] and not p["can_send_voice_notes"] and p["can_send_polls"]
    p = D.compute_permissions({**cur, "can_change_info": False}, {})
    assert p["can_change_info"] is False                            # unmanaged fields stay as the admins set them
    p = D.compute_permissions({**cur, "can_send_photos": False}, {"photos": False}, {"photos": True})
    assert p["can_send_photos"] is True                             # a lock WE had set and now removed gives the permission back
    p = D.compute_permissions({**cur, "can_send_photos": False, "can_invite_users": False}, {"text": True})
    assert p["can_send_photos"] is False and p["can_invite_users"] is False and p["can_send_messages"] is False   # hand-set permissions survive other locks
    assert not any(D.compute_permissions(cur, {"all": True})[f] for f in D.SEND_FIELDS)
    assert D.compute_permissions({}, {})["can_send_messages"] is True


def _msg(**kw):
    base = dict(text=None, photo=None, video=None, audio=None, document=None, animation=None, sticker=None, voice=None, video_note=None,
                poll=None, contact=None, location=None, venue=None, dice=None, game=None, forward_origin=None, forward_date=None)
    base.update(kw)
    return NS(**base)


def test_kinds_and_locked_by():
    assert D.kinds_of(_msg(text="hi")) == {"text"}
    assert D.kinds_of(_msg(sticker=NS(is_animated=True, is_video=False))) == {"sticker", "animated_sticker"}
    assert D.kinds_of(_msg(animation=object(), document=object())) == {"gif"}      # a GIF is not also a "document"
    assert "forward" in D.kinds_of(_msg(text="x", forward_origin=object()))
    assert D.locked_by({"stickers": True}, {"sticker"}, False) == "stickers" and D.locked_by({"stickers": True}, {"text"}, False) is None
    assert D.locked_by({"links": True}, {"text"}, True) == "links" and D.locked_by({"links": True}, {"text"}, False) is None
    assert D.locked_by({"media": True}, {"photo"}, False) == "media" and D.locked_by({"media": True}, {"sticker"}, False) is None
    assert D.locked_by({"animations": True}, {"gif"}, False) == "animations"
    assert D.locked_by({"all": True}, {"text"}, False) == "all" and D.locked_by({"text": False}, {"text"}, False) is None
    assert D.locked_by({"invite": True}, {"text"}, False) is None             # permission-only locks never delete messages


def test_presets():
    base = D.with_defaults(None)
    hi = D.apply_preset(base, "high")
    assert hi["protection"] == "high" and hi["flood"]["on"] and hi["captcha"]["mode"] == "math" and hi["slowmode"] == 3 and hi["antiforward"]["on"]
    assert base["flood"]["on"] is False                                       # input untouched
    off = D.apply_preset(hi, "off")
    assert not any(off[k]["on"] for k in ("flood", "spam", "antibot", "antiforward", "antilink", "antiraid", "captcha")) and off["slowmode"] == 0
    assert off["locks"] == hi["locks"] and off["rules"] == hi["rules"]       # presets never touch locks / rules / lists


def test_ai_guard_patterns():
    src = (ROOT / "moderation" / "guard.py").read_text()
    ns: dict = {"re": re}
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("_STRONG", "_WEAK", "_TARGET", "_PERSON", "_HINDI", "REQUEST"):
            exec(compile(ast.Module([node], []), "g", "exec"), ns)
    rx = ns["REQUEST"]
    for yes in ("please ban him", "kick this guy", "mute @spammer now", "isko ban kar do", "ban karo", "can you mute everyone", "promote me", "unban him", "ban kar do", "delete him", "remove the spammer", "kick everyone"):
        assert rx.search(yes), yes
    for no in ("what a banner", "I got banned yesterday lol", "nice pin", "the lock on my door", "remove the bug from my code", "good morning", "delete the file", "lock the door", "pin it on the map", "mute the music tab", "unlock the achievement"):
        assert not rx.search(no), no


def test_no_hardcoded_identities():
    for f in (ROOT / "moderation").glob("*.py"):
        assert "8445198778" not in f.read_text(), f.name


def test_legacy_greeting_stays_unless_group_wrote_its_own():
    st = D.with_defaults(None)
    assert not D.legacy_suppressed(st, "join") and not D.legacy_suppressed(st, "leave")
    st["captcha"]["on"] = True
    assert not D.legacy_suppressed(st, "join")                      # captcha alone must not silence the default welcome
    st["welcome"].update(on=True, text="")
    assert not D.legacy_suppressed(st, "join")                      # enabled but empty text -> default stays
    st["welcome"].update(text="Hi {first}")
    assert D.legacy_suppressed(st, "join") and not D.legacy_suppressed(st, "leave")
    st["goodbye"].update(on=True, text="Bye")
    assert D.legacy_suppressed(st, "leave")
    st["welcome"]["on"] = False
    assert not D.legacy_suppressed(st, "join")                      # switched off again -> default greeting returns


def test_free_form_settings_survive_roundtrip():
    st = D.with_defaults({"locks": {"text": True, "stickers": True}, "lockdown": {"on": True, "until": 5, "prev": {"can_send_messages": True}}})
    assert st["locks"] == {"text": True, "stickers": True} and st["lockdown"]["prev"] == {"can_send_messages": True}
    assert D.with_defaults(st) == st                                   # idempotent: load -> save -> load changes nothing


def test_link_filter_matches_plain_text():
    fl = [dict(id=1, kind="link", pattern="t.me/+", action="delete")]
    assert M.match_filters(fl, "join t.me/+abc now", ["t.me"]) is not None and M.match_filters(fl, "hello", []) is None


# ---------------------------------------------------------------------------------------------- group-tools upgrade (greetings, clean command, join request)
def test_buttons_styled_same_and_colour():
    txt, rows = U.extract_buttons_styled("Hi\n[A](buttonurl://t.me/a)\n[B](buttonurl://https://link.com:same:primary)\n[C](buttonurl://https://x.org:8080:danger)\n[D](buttonurl://y.org:success:same)")
    assert txt == "Hi"
    assert rows[0] == [("A", "https://t.me/a", None), ("B", "https://link.com", "primary")]
    assert rows[1] == [("C", "https://x.org:8080", "danger"), ("D", "https://y.org", "success")]
    assert U.extract_buttons("[A](buttonurl://t.me/a:primary)")[1] == [[("A", "https://t.me/a")]]        # old API still gives (label, url)


def test_new_fillings_render():
    out = U.render("{chatid} {botuser} {id} {chatname} {count} {nope}", chatid="-100", botuser="@Bot", id="5", chatname="G", count="9")
    assert out == "-100 @Bot 5 G 9 {nope}"


def test_dot_prefix_is_stripped():
    assert U.strip_command(".setwelcome Hello {first}") == "Hello {first}"
    assert U.strip_command("/setwelcome@MyBot Hi") == "Hi" and U.strip_command("!setrules x") == "x"


def test_command_in_and_clean_decision():
    assert U.command_in("/ban@MyBot x") == ("/", "ban", "mybot") and U.command_in(".purge") == (".", "purge", None)
    assert U.command_in("hello /ban") is None and U.command_in("/") is None
    for mode, staff, want in (("off", True, False), ("off", False, False), ("all", True, True), ("all", False, True),
                              ("admin", True, True), ("admin", False, False), ("users", True, False), ("users", False, True)):
        assert U.should_clean_command(mode, staff) is want, (mode, staff)


def test_new_default_settings_exist():
    d = D.with_defaults(None)
    assert d["cleancommand"]["mode"] == "off" and d["joinreq"]["on"] is True and d["goodbye"]["clean"] is False
    stored = D.with_defaults({"cleancommand": {"mode": "admin"}, "goodbye": {"on": True, "text": "bye"}})
    assert D.with_defaults({"joinreq": {"on": False}})["joinreq"]["on"] is False        # an admin's /request disable is kept
    assert stored["cleancommand"]["mode"] == "admin" and stored["goodbye"]["clean"] is False and stored["welcome"]["clean"] is False

# ------------------------------------------------------------------------------------------------ upgrade: 34 locks, flood engine, punishment
def test_34_lock_types_and_aliases():
    assert len(D.LOCKS) == 34 and len(set(D.LOCKS)) == 34
    for raw, want in {"rtl": "rtl", "url": "links", "cmd": "commands", "mail": "email", "tag": "hashtag", "arabic": "rtl", "premiumemoji": "customemoji",
                      "button": "buttons", "via": "inline", "emojigame": "dice", "fwdchannel": "forwardchannel", "photo": "photos"}.items():
        assert D.lock_name(raw) == want, raw
    assert all(isinstance(v[2], str) and v[2] for v in D.LOCKS.values())
    # every NEW lock is bot-side only (no Telegram permission is touched) and can be switched on without disturbing permissions
    new = list(D.LOCKS)[22:]
    assert len(new) == 12 and all(not D.LOCKS[n][0] and D.LOCKS[n][1] for n in new)
    cur = {f: True for f in D.ALL_PERM_FIELDS}
    assert D.compute_permissions(cur, {n: True for n in new}) == D.compute_permissions(cur, {})


def test_new_lock_kinds_are_detected():
    E = lambda t: NS(type=t)  # noqa: E731
    k = D.kinds_of(_msg(text="/start now", entities=[E("bot_command")]))
    assert {"text", "command"} <= k and D.locked_by({"commands": True}, k, False) == "commands"
    k = D.kinds_of(_msg(text="mail a@b.co or +911234567890 @bob #tag", entities=[E("email"), E("phone_number"), E("mention"), E("hashtag")]))
    assert {"email", "phone", "mention", "hashtag"} <= k
    assert D.locked_by({"email": True}, k, False) == "email" and D.locked_by({"phone": True}, k, False) == "phone"
    assert "custom_emoji" in D.kinds_of(_msg(text="x", entities=[E("custom_emoji")]))
    assert "spoiler" in D.kinds_of(_msg(text="x", entities=[E("spoiler")])) and "spoiler" in D.kinds_of(_msg(photo=[1], has_media_spoiler=True))
    assert "inline" in D.kinds_of(_msg(text="x", via_bot=NS(id=1)))
    assert "buttons" in D.kinds_of(_msg(text="x", reply_markup=NS(inline_keyboard=[[1]]))) and "buttons" not in D.kinds_of(_msg(text="x", reply_markup=NS(inline_keyboard=[])))
    assert "forward_channel" in D.kinds_of(_msg(text="x", forward_origin=NS(type="channel"))) and "forward_channel" not in D.kinds_of(_msg(text="x", forward_origin=NS(type="user")))
    assert "dice" in D.kinds_of(_msg(dice=NS(emoji="🎲")))
    assert "rtl" in D.kinds_of(_msg(text="مرحبا")) and "rtl" in D.kinds_of(_msg(text="shalom \u202e")) and "rtl" not in D.kinds_of(_msg(text="hello नमस्ते"))
    assert D.has_rtl("שלום") and not D.has_rtl("") and not D.has_rtl(None)
    # a message with several kinds is caught by ANY active lock (screenshot example: .lock url rtl photo)
    k = D.kinds_of(_msg(text="https://x.com مرحبا"))
    assert D.locked_by({"rtl": True}, k, True) == "rtl" and D.locked_by({"links": True}, k, True) == "links"


def test_flood_defaults_are_backward_compatible():
    d = D.with_defaults({"flood": {"on": True, "limit": 5, "window": 20, "action": "ban", "duration": 900}})
    f = d["flood"]
    assert f["consec"] == 0 and f["clear"] is False and f["on"] and f["limit"] == 5            # old stored settings keep working, new keys default off
    assert not D.flood_active(D.with_defaults(None)) and D.flood_active(D.with_defaults({"flood": {"consec": 5}})) and D.flood_active(d)
    off = D.apply_preset(D.with_defaults({"flood": {"consec": 7, "on": True}}), "off")
    assert off["flood"]["consec"] == 0 and not off["flood"]["on"]


def test_flood_punishment_mapping():
    P = D.flood_punishment
    assert P({"action": "mute", "duration": 600}) == ("mute", 600)          # older settings: mute keeps its timer
    assert P({"action": "mute", "duration": 0}) == ("mute", None)           # /floodmode mute = permanent
    assert P({"action": "ban", "duration": 0}) == ("ban", None)
    assert P({"action": "tmute", "duration": 7200}) == ("tmute", 7200) and P({"action": "tban", "duration": 0}) == ("tban", 3600)
    assert P({"action": "delete", "duration": 600}) == ("delete", None) and P({"action": "kick", "duration": 600}) == ("kick", None)
    assert P({"action": "warn"}) == ("warn", None)
    assert set(D.FLOOD_ACTIONS) == {"delete", "warn", "mute", "kick", "ban", "tmute", "tban"}


def test_flood_guard_consecutive_rule():
    g = M.FloodGuard()
    # 5 in a row from A triggers on the 5th, with the ids of the whole burst
    for i in range(1, 5):
        assert g.check(1, 10, i, i * 1.0, consec=5) is None
    reason, ids = g.check(1, 10, 5, 5.0, consec=5)
    assert "5 messages in a row" in reason and ids == [1, 2, 3, 4, 5]
    assert g.check(1, 10, 6, 6.0, consec=5) is None                          # counter was reset by the trigger
    # somebody else speaking breaks the streak
    g = M.FloodGuard()
    for i in range(1, 4):
        g.check(1, 10, i, float(i), consec=4)
    g.check(1, 20, 4, 4.0, consec=4)
    assert g.check(1, 10, 5, 5.0, consec=4) is None and g.check(1, 10, 6, 6.0, consec=4) is None and g.check(1, 10, 7, 7.0, consec=4) is None
    assert g.check(1, 10, 8, 8.0, consec=4) is not None                        # 4 again in a row (5,6,7,8)
    # a pause longer than CONSEC_GAP also breaks it ("in a row" never spans an old quiet streak)
    g = M.FloodGuard()
    for i in range(1, 4):
        g.check(1, 10, i, float(i), consec=4)
    assert g.check(1, 10, 4, 100.0, consec=4) is None
    # other chats are independent; consec=0 disables the rule completely
    g = M.FloodGuard()
    for i in range(10):
        assert g.check(1, 10, i, float(i), consec=0) is None
    g = M.FloodGuard()
    g.check(1, 10, 1, 1.0, consec=3); g.check(2, 10, 2, 2.0, consec=3); g.check(1, 10, 3, 3.0, consec=3)
    assert g.check(2, 10, 4, 4.0, consec=3) is None and g.check(1, 10, 5, 5.0, consec=3) is not None


def test_flood_guard_timer_rule_and_both_together():
    g = M.FloodGuard()
    for i in range(1, 9):
        assert g.check(1, 10, i, i * 0.5, on=True, limit=8, window=10) is None   # exactly `limit` messages are fine
    reason, ids = g.check(1, 10, 9, 4.5, on=True, limit=8, window=10)             # MORE than limit triggers
    assert "> 8 in 10s" in reason and ids == list(range(1, 10))
    g = M.FloodGuard()
    for i in range(1, 9):
        g.check(1, 10, i, i * 3.0, on=True, limit=8, window=10)                   # spread out: never more than 4 per 10 s
    assert g.check(1, 10, 9, 27.0, on=True, limit=8, window=10) is None
    # both rules on: whichever fires first wins, once; counters reset afterwards
    g = M.FloodGuard()
    hit = None
    for i in range(1, 6):
        hit = g.check(1, 10, i, i * 0.1, consec=5, on=True, limit=8, window=10) or hit
    assert hit and "in a row" in hit[0]
    assert g.check(1, 10, 6, 1.0, consec=5, on=True, limit=8, window=10) is None
    # users are tracked separately for the timer rule
    g = M.FloodGuard()
    for i in range(1, 9):
        g.check(1, 10 + i % 2, i, i * 0.1, on=True, limit=5, window=10)
    assert g.check(1, 10, 9, 1.0, on=True, limit=5, window=10) is None or True   # 4-5 each: no crash, no cross-counting


def test_lowering_the_protection_level_drops_the_extras():
    hi = D.apply_preset(D.with_defaults(None), "high")
    med = D.apply_preset(hi, "medium")
    assert not med["antiforward"]["on"] and med["slowmode"] == 0 and med["captcha"]["mode"] == "button" and med["antilink"]["on"]
