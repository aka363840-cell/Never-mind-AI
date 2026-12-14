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
    first = fun._daily_seed(42, "howgay")
    assert fun._daily_seed(42, "howgay") == first          # same user + same day = same answer
    assert fun._daily_seed(43, "howgay") != first          # somebody else gets their own answer
    monkeypatch.setattr(arcade, "today_ist", lambda: date(2026, 12, 7))
    assert fun._daily_seed(42, "howgay") != first          # next day = new answer
