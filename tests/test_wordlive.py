"""WordSeek live words: pure helpers only (no network)."""
import sys
import types
from unittest.mock import MagicMock

sys.modules.setdefault("aiohttp", MagicMock())
from game import wordseek as W  # noqa: E402
from services import wordlive as L  # noqa: E402


def test_freq_and_datamuse_exact_match():
    assert L.freq(["n", "f:12.5"]) == 12.5 and L.freq(None) == 0.0 and L.freq(["f:x"]) == 0.0
    assert L.datamuse_hit("apple", [{"word": "apple"}]) and not L.datamuse_hit("appel", [{"word": "apple"}]) and not L.datamuse_hit("x", [])


def test_pool_only_keeps_common_words_we_already_know():
    data = [{"word": "apple", "tags": ["f:20"]}, {"word": "zzzzz", "tags": ["f:20"]}, {"word": "abide", "tags": ["f:0.2"]}, {"word": "paris", "tags": ["f:9"]}, {"word": "crane", "tags": ["f:3"]}]
    out = L.pool_from(data, 5)
    assert "apple" in out and "crane" in out and "zzzzz" not in out and "abide" not in out


def test_game_uses_live_pool_then_falls_back():
    W.LIVE_ANSWERS.clear()
    assert W.pick_word(5) in W.ANSWERS[5]
    W.LIVE_ANSWERS[5] = ("apple",)
    assert W.pick_word(5) == "apple"
    W.LIVE_ANSWERS.clear()


def test_learned_words_are_accepted():
    assert not W.is_valid("qzxvw")
    W.LEARNED.add("qzxvw")
    assert W.is_valid("qzxvw")
    W.LEARNED.discard("qzxvw")


def test_exists_uses_dictionary_then_datamuse_and_does_not_cache_network_errors():
    import asyncio
    calls = []

    async def run(responses, word):
        it = iter(responses)

        async def fake(url):
            calls.append(url.split("/")[2])
            return next(it)
        L._fetch = fake
        L._cache.clear()
        return await L.exists(word)

    assert asyncio.run(run([(200, [{}]), (200, [])], "valid")) is True                               # dictionary says yes
    assert asyncio.run(run([(404, None), (200, [{"word": "tweet"}])], "tweet")) is True   # datamuse rescue
    assert asyncio.run(run([(404, None), (200, [{"word": "other"}])], "qwert")) is False
    assert L._cache.get("qwert") is False                                                # both answered: a real "no" is remembered
    assert asyncio.run(run([(0, None), (0, None)], "hello")) is False
    assert "hello" not in L._cache                                                       # network down: not remembered
    assert asyncio.run(run([], "ab1")) is False                                          # not a word shape: no request at all


def test_word_chain_accepts_a_learned_word_and_shared_state():
    from game import livewords as LW, wordchain as WC
    assert WC.LEARNED is LW.LEARNED and W.LEARNED is LW.LEARNED
    w = "zzqxyw"
    assert WC.check(w, "z", 3, set()) is not None and "dictionary" in WC.check(w, "z", 3, set())
    LW.LEARNED.add(w)
    assert WC.check(w, "z", 3, set()) is None and WC.is_word(w)
    LW.LEARNED.discard(w)


def test_pools_prefer_live_words_and_fall_back():
    from game import livewords as LW, speedgames as SG, worddrop as WD
    LW.LONG.clear(); W.LIVE_ANSWERS.clear()
    assert SG._crash_words() and WD.pick_word() in WD.WORDS
    LW.LONG[9] = tuple(f"liveword{i}"[:9].ljust(9, "x") + "" for i in range(400))
    assert SG._crash_words()[0].startswith("liveword") and WD.pick_word().startswith("liveword")
    LW.LONG.clear()
    assert WD.pick_word() in WD.WORDS


def test_long_pool_filter():
    data = [{"word": "elephant", "tags": ["f:3"]}, {"word": "zzzzzzzz", "tags": ["f:3"]}, {"word": "birthday", "tags": ["f:0.1"]}]
    assert L.long_from(data, 8, {"elephant", "birthday"}) == ["elephant"]


def test_learn_remembers_and_saves_once():
    import asyncio
    from game import livewords as LW
    saved = []

    async def fake_exists(w):
        return w.lower() == "realword"

    async def fake_save(w):
        saved.append(w)
    L.exists, L._save = fake_exists, fake_save
    LW.LEARNED.discard("realword")
    assert asyncio.run(L.learn("RealWord")) is True and "realword" in LW.LEARNED and saved == ["realword"]
    assert asyncio.run(L.learn("realword")) is True and saved == ["realword"]          # already known: no second save
    assert asyncio.run(L.learn("nope")) is False and "nope" not in LW.LEARNED
    LW.LEARNED.discard("realword")
