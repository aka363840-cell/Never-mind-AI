from datetime import date
from types import SimpleNamespace

from handlers import fun
from services import arcade


def _user(uid: int, name: str):
    return SimpleNamespace(id=uid, full_name=name, first_name=name)


def test_how_target_is_self_or_the_tagged_person(monkeypatch):
    import asyncio
    me = SimpleNamespace(reply_to_message=None, from_user=_user(7, "Me"))
    assert asyncio.run(fun._how_target_async(me, SimpleNamespace(args="")))[1] == 7

    async def fake_resolve(message, args):
        return 99, []

    monkeypatch.setattr(fun, "resolve_target", fake_resolve)
    assert asyncio.run(fun._how_target_async(me, SimpleNamespace(args="@target")))[1] == 99

    replied = SimpleNamespace(reply_to_message=SimpleNamespace(from_user=_user(55, "Target")), from_user=_user(7, "Me"))
    assert asyncio.run(fun._how_target_async(replied, SimpleNamespace(args="")))[1] == 55


def test_how_percent_is_stable_for_the_day(monkeypatch):
    monkeypatch.setattr(arcade, "today_ist", lambda: date(2026, 12, 6))
    first = fun._daily_num(42, "howgay", 101)
    assert fun._daily_num(42, "howgay", 101) == first      # same user + same day = same answer
    monkeypatch.setattr(arcade, "today_ist", lambda: date(2026, 12, 7))
    second = fun._daily_num(42, "howgay", 101)
    assert 0 <= second < 101
    assert fun._daily_num(42, "howgay", 101) == second     # next day has its own fixed answer


def test_rate_is_stable_per_day(monkeypatch):
    for key in ("text:pizza", "user:7"):
        for day in (date(2026, 12, 6), date(2026, 12, 7), date(2026, 12, 8)):
            monkeypatch.setattr(arcade, "today_ist", lambda day=day: day)
            score = fun._daily_num(key, "rate", 11)
            assert 0 <= score <= 10
            assert fun._daily_num(key, "rate", 11) == score  # fixed for that day


def test_iq_and_lucky_use_the_same_daily_logic(monkeypatch):
    monkeypatch.setattr(arcade, "today_ist", lambda: date(2026, 12, 6))
    assert 70 <= 70 + fun._daily_num(7, "iq", 81) <= 150
    assert 0 <= fun._daily_num(7, "lucky", 101) <= 100
    assert 0 <= fun._daily_num(7, "mood", len(fun.MOODS)) < len(fun.MOODS)
