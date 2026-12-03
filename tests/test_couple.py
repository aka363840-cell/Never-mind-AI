import pytest

from utils import couplecard


def test_poster_renders_and_match_is_stable():
    b = couplecard.render("Aarav 😀", "Priya Sharma", None, None, 87, "4 December 2026", seed=5)
    assert b[:2] == b"\xff\xd8"
    assert couplecard.match_pct(1, 2, "2026-12-04") == couplecard.match_pct(2, 1, "2026-12-04")
    assert 61 <= couplecard.match_pct(5, 9, "2026-01-01") <= 100


def test_left_counts_down_24h():
    pytest.importorskip("sqlalchemy")
    from services import couple
    assert couple.left(1000, now=1000) == 24 * 3600
    assert couple.left(1000, now=1000 + 24 * 3600) == 0
    assert couple.left(1000, now=10 ** 9) == 0
