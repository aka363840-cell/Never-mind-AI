"""Pure-logic tests for the sweep / word shield additions (no Telegram, no database)."""
import types

import pytest

from moderation import lexicon as L
from moderation import matching as M
from moderation.defaults import DEFAULTS, with_defaults


def test_defaults_are_off_and_merge_old_settings():
    st = with_defaults({"flood": {"on": True}})                    # a group saved before these features existed
    assert st["sweep"]["on"] is False and st["wordshield"]["on"] is False
    assert st["wordshield"]["topics"]["scam"] is True and st["wordshield"]["topics"]["mild"] is False
    assert DEFAULTS["sweep"]["trusted"] == []                       # defaults are never mutated by merges
    st["sweep"]["trusted"].append(1)
    assert DEFAULTS["sweep"]["trusted"] == []


@pytest.mark.parametrize("text", ["tu madarchod hai", "F U C K you", "fuuuuck this", "sh1t happens", "f*ck", "𝓯𝓾𝓬𝓴 off", "teri maa ki", "chuutiyaa",
                                  "c.h.u.t.i.y.a", "bhenchodd", "send nudes pls", "ʙɪᴛᴄʜ", "Ｆｕｃｋ", "motherf*cker", "b!tch", "@ss hole",
                                  "earn 5000 per day from home", "verify your account now"])
def test_shield_catches_bypass_tricks(text):
    assert L.shared().scan(text) is not None, text


@pytest.mark.parametrize("text", ["class assistant", "I love chutney", "hello there how are you", "chod do yaar", "dalal street", "document analysis",
                                  "assume nothing", "Scunthorpe", "the sex of the baby", "mass grass", "cumin rice", "a b c d", "I am a student", "x",
                                  "bobs burgers", "shell script", "bonus points", "Dick is here"])
def test_shield_leaves_normal_text_alone(text):
    assert L.shared().scan(text) is None, text


def test_topics_allowlist_and_custom_words():
    m = L.shared()
    assert m.scan("pagal hai", topics=["abuse_en"]) is None and m.scan("pagal hai", topics=["mild"]) is not None
    assert m.scan("hello fuck", allow={"fuck"}) is None
    assert m.scan("this is zzword", extra=["zzword"]).topic == "custom"
    assert m.scan("buy my cheap watches", extra=["cheap watches"]).how == "custom"
    assert L.clean_word("  Bad   WORD! ") == "bad word" and L.clean_word("a") == ""


def test_old_blocklist_words_got_smarter_but_stay_whole_word():
    fl = [{"id": 1, "kind": "word", "pattern": "spam", "action": "delete"}]
    assert M.match_filters(fl, "buy spam now", []) and M.match_filters(fl, "s p a m", []) and M.match_filters(fl, "sp@m", [])
    assert M.match_filters(fl, "spamming", []) is None
    assert not L.contains_word("god is great", "good") and L.contains_word("goood game", "good")


def test_wordshield_check_penalties_and_strikes():
    from moderation import wordshield as W
    st = with_defaults({})
    st["wordshield"].update(on=True, strikes=3)
    msg = types.SimpleNamespace(text="tu chutiya hai", caption=None, chat=types.SimpleNamespace(id=5), from_user=types.SimpleNamespace(id=9))
    r1 = W.check(msg, st, 100.0)
    assert r1["action"] == "delete" and r1["delete"] is True
    W.check(msg, st, 101.0)
    r3 = W.check(msg, st, 102.0)                                   # third hit within 10 minutes -> escalates
    assert r3["action"] == "mute" and r3["duration"] == st["wordshield"]["duration"]
    st["wordshield"].update(action="ban", delete=False, duration=3600, strikes=0)
    r4 = W.check(msg, st, 103.0)
    assert r4["action"] == "ban" and r4["delete"] is False and r4["duration"] == 3600
    clean = types.SimpleNamespace(text="good morning", caption=None, chat=msg.chat, from_user=msg.from_user)
    assert W.check(clean, st, 104.0) is None


def test_sweep_delays_and_parsing():
    from moderation import sweep as S
    cfg = {"on": True, "edit": 30, "media": 300, "trusted": []}
    assert S.delay_for(cfg, True, False) == (30, "edit")
    assert S.delay_for(cfg, False, True) == (300, "media")
    assert S.delay_for(cfg, False, False) is None
    assert S.delay_for({**cfg, "edit": 0}, True, False) is None
    assert S.delay_for({**cfg, "on": False}, True, True) is None
    assert S.parse_delay("30s") == 30 and S.parse_delay("1m30s") == 90 and S.parse_delay("2h") == 7200 and S.parse_delay("off") == 0
    assert S.parse_delay("1s") == 1
    for bad in ("13h", "abc", "90", "-5m"):
        with pytest.raises(ValueError):
            S.parse_delay(bad)
    msg = types.SimpleNamespace(photo=[1], text=None, caption=None)
    assert S.has_media(msg) and not S.has_media(types.SimpleNamespace(text="hi"))
    assert S.has_media(msg, ["photo"]) and not S.has_media(msg, ["video", "voice"])
    assert S.norm_kind("Docs") == "document" and S.norm_kind("round") == "video_note" and S.norm_kind("zzz") is None


def test_wordshield_scope_new_vs_edit():
    from moderation import wordshield as W
    from moderation.defaults import with_defaults
    st = with_defaults({})
    st["wordshield"].update(on=True, words=["zebraword"], scope="edit")
    msg = types.SimpleNamespace(text="hello zebraword", caption=None, chat=types.SimpleNamespace(id=9), from_user=types.SimpleNamespace(id=5))
    assert W.check(msg, st, 1.0, edited=False) is None
    assert W.check(msg, st, 2.0, edited=True) is not None
    st["wordshield"]["scope"] = "new"
    assert W.check(msg, st, 3.0, edited=True) is None and W.check(msg, st, 4.0, edited=False) is not None


def test_nsfw_guard_is_listed_but_only_says_contact_owner():
    from moderation import base, nsfwguard
    assert "nsfw" in base.COMMANDS and "contact the bot owner" in nsfwguard.UNAVAILABLE
    assert any("nsfw" in h["names"] for h in base.HELP)
