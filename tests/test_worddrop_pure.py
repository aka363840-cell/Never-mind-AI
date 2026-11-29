"""Word Drop: pure pool/answer rules, the memory-only round helper and the picture renderer."""
import io
import random
import time

import pytest

from game import worddrop as W
from game import worddrop_img as IMG


def test_pool_is_large_clean_and_deduplicated():
    assert len(W.WORDS) >= 2500
    assert len(W.WORDS) == len(W.WORD_SET)
    assert all(w.isalpha() and w.islower() and W.MIN_LEN <= len(w) <= W.MAX_LEN for w in W.WORDS)
    assert len(set(W.WORDS)) == len(W.WORDS)


def test_answer_matching_is_forgiving_about_case_spaces_and_punctuation():
    assert W.normalize("Butterfly!") == "butterfly"
    assert W.normalize("b u t t e r f l y") == "butterfly"
    assert W.matches("butterfly", "BUTTERFLY")
    assert W.matches("butterfly", "  butterfly!! ")
    assert not W.matches("butterfly", "butterflies")
    assert not W.matches("", "anything")


def test_pick_word_avoids_history_and_falls_back_when_everything_is_used():
    rng = random.Random(7)
    first = W.pick_word(rng=rng)
    for _ in range(40):
        assert W.pick_word(avoid={first}, rng=rng) != first
    assert W.pick_word(avoid=set(W.WORDS), rng=rng) in W.WORD_SET


def test_next_delay_has_a_small_jitter_around_the_interval():
    base = 2 * 3600
    for seed in range(20):
        delay = W.next_delay_s(2, random.Random(seed))
        assert base * 0.95 <= delay <= base * 1.05


def test_service_keeps_words_unique_per_chat():
    from services import worddrop as S
    S._USED.clear()
    picked = [S._pick(1) for _ in range(60)]
    assert len(set(picked)) == len(picked)
    assert all(w in W.WORD_SET for w in picked)


def test_captions_are_english_and_show_the_prize():
    from services import worddrop as S
    r = S.Round(5, "ocean", 3, 10, time.time(), time.time() + 1200)
    drop = S.caption_drop(r)
    win = S.caption_win(r, 7, "Aman", 1250, 42)
    over = S.caption_expired(r)
    assert "WORD DROP" in drop and str(S.REWARD) in drop and "ocean" not in drop
    assert "OCEAN" in win and "1,250" in win and "42s" in win
    assert "OCEAN" in over and "Time's up" in over


def test_picture_is_a_small_landscape_jpeg_and_changes_with_the_seed():
    pytest.importorskip("PIL")
    one = IMG.render("ocean", rng=random.Random(1))
    two = IMG.render("ocean", rng=random.Random(2))
    assert one.startswith(b"\xff\xd8") and len(one) > 20_000
    assert one != two
    from PIL import Image
    with Image.open(io.BytesIO(one)) as im:
        assert im.size == (IMG.W, IMG.H)
        assert im.size == (960, 540)
        assert im.format == "JPEG"
