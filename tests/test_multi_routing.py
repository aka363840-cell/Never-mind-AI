import asyncio

from ai.base import ChatTurn
from ai.multi import MultiProvider, is_hard


class P:
    def __init__(self, name, delay=0.0):
        self.name, self.delay, self.calls = name, delay, 0

    async def generate(self, system, turns, *, temperature=0.9, json_mode=False):
        self.calls += 1
        await asyncio.sleep(self.delay)
        return self.name


def test_is_hard():
    assert not is_hard([ChatTurn("user", "hi kaisi ho")])
    assert not is_hard([ChatTurn("user", "[Info for you, do not repeat it: how why code.]\nhello")])
    assert is_hard([ChatTurn("user", "explain black holes")])
    assert is_hard([ChatTurn("user", "x" * 150)])
    assert is_hard([ChatTurn("user", "look", b"img")])
    assert is_hard([ChatTurn("user", "[Info for you: x]\nwrite a poem")])


def test_casual_goes_to_groq_first_and_hard_to_gemini_first(monkeypatch):
    monkeypatch.setenv("AI_CASUAL_FAST", "1")
    async def run():
        g, q = P("gemini"), P("groq")
        m = MultiProvider([g, q], hedge=0.5, budget=5)
        assert await m.generate("s", [ChatTurn("user", "hello")]) == "groq"
        assert await m.generate("s", [ChatTurn("user", "explain how engines work")]) == "gemini"
    asyncio.run(run())
