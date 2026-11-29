import pytest

pytest.importorskip("aiogram")
import random

from handlers import ai_react as R


class Always:                                   # rng stub: first roll always passes, choice = first
    def random(self): return 0.0
    def choice(self, seq): return seq[0]


def test_triggers():
    assert R.pick("thanks bhai", False, Always()) == "🙏"
    assert R.pick("hahaha so funny", False, Always()) == "🤣"
    assert R.pick("congratulations!!", False, Always()) == "🎉"
    assert R.pick("good morning everyone", False, Always()) == "❤"
    assert R.pick("rip 😭", False, Always()) == "😢"


def test_most_messages_get_nothing():
    rng = random.Random(1)
    plain = ["kya kar rahe ho", "mera phone kharab hai", "ok", "hello"]
    assert all(R.pick(t, False, rng) is None for t in plain)
    hits = sum(R.pick("", True, random.Random(i)) is not None for i in range(1000))
    assert 40 < hits < 180                      # ~10% of photos


def test_rate_limits():
    R._last.clear(); R._hour.clear()
    assert R.allowed(1, 100.0)
    R._mark(1, 100.0)
    assert not R.allowed(1, 110.0)              # 30 s pause
    assert R.allowed(1, 131.0)
    for i in range(R.HOURLY_CAP):
        R._mark(1, 200.0 + i)
    assert not R.allowed(1, 1000.0)             # hourly cap
    assert R.allowed(1, 200.0 + 3601 + R.HOURLY_CAP)
