import asyncio

from services import numdrop as N


def test_guess_flow_and_range():
    N.GAMES.clear()
    g = N.new(1, 7, secret=109)
    assert N.guess(g, 5, 250) == ("high", 9) and g.hi == 249
    assert N.guess(g, 5, 300) == ("out", 9)                    # outside the range, nothing used
    assert N.guess(g, 5, 105) == ("low", 8) and g.lo == 106
    assert N.guess(g, 6, 108) == ("low", 9) and g.lo == 109    # guesses are per player, range is shared
    assert N.guess(g, 5, 109) == ("win", 7)
    N.finish(g)
    assert 1 not in N.GAMES and N.cooldown_left(1) > 0


def test_out_of_guesses_and_prize():
    N.GAMES.clear()
    g = N.new(2, 7, secret=500)
    for _ in range(N.MAX_GUESSES):
        N.guess(g, 1, 100 + _)
    assert N.guess(g, 1, 400)[0] == "nomore"
    assert N.prize(109) == 254 and N.prize(999) == 699
    N.finish(g)


def test_one_game_per_chat():
    N.GAMES.clear()
    N.new(3, 1)
    try:
        N.new(3, 1)
        assert False
    except ValueError:
        pass
    N.GAMES.clear()
