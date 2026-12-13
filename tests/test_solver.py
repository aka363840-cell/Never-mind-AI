"""/solve: the LaTeX clean-up and the model fallback (network faked)."""
import asyncio
import importlib.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("solver_t", os.path.join(ROOT, "services", "solver.py"))
S = importlib.util.module_from_spec(spec); spec.loader.exec_module(S)


def test_latex_becomes_plain_text():
    t = S.clean_math(r"**Step 1** $\int \sin^2(x)\,dx = \frac{x}{2} - \frac{\sin(2x)}{4} + C$ and \sqrt{x^{2}} \cdot \pi, x \leq 3")
    assert "\\" not in t and "$" not in t and "**" not in t
    assert "∫" in t and "sin²(x)" in t and "(x)/(2)" in t and "√(x²)" in t and "· π" in t and "≤" in t


def test_answer_line_and_headings_survive():
    t = S.clean_math("## Solution\nStep 1: x = 2\nAnswer: x = 2")
    assert t.startswith("Solution") and t.endswith("Answer: x = 2")


def test_body_has_long_limits_and_reasoning_for_gpt_oss(monkeypatch):
    monkeypatch.delenv("SOLVE_MAX_TOKENS", raising=False)
    b = S._body("openai/gpt-oss-120b", "2+2")
    assert b["max_tokens"] >= 4000 and b["reasoning_effort"] == "high" and b["messages"][1]["content"] == "2+2"
    assert "reasoning_effort" not in S._body("qwen/qwen3-32b", "x")


def test_not_configured_and_fallback(monkeypatch):
    monkeypatch.delenv("SOLVE_GROQ_API_KEY", raising=False)
    assert not S.configured()
    with pytest.raises(S.SolveError):
        asyncio.run(S.solve("1+1"))
    monkeypatch.setenv("SOLVE_GROQ_API_KEY", "k")
    monkeypatch.setenv("SOLVE_MODELS", "bad-model,good-model")
    calls = []

    async def fake(body, key, timeout):
        calls.append(body["model"])
        if body["model"] == "bad-model":
            return 404, {"error": {"message": "model not found"}}
        return 200, {"choices": [{"message": {"content": "Step 1: 1+1 = 2\nAnswer: 2"}}]}
    monkeypatch.setattr(S, "_post", fake)
    assert asyncio.run(S.solve("1+1")).endswith("Answer: 2") and calls == ["bad-model", "good-model"]


def test_rate_limit_and_bad_key_are_reported(monkeypatch):
    monkeypatch.setenv("SOLVE_GROQ_API_KEY", "k")
    for status in (401, 429):
        async def fake(body, key, timeout, _s=status):
            return _s, {"error": {"message": "x"}}
        monkeypatch.setattr(S, "_post", fake)
        with pytest.raises(S.SolveError):
            asyncio.run(S.solve("1+1"))


def test_tagged_math_goes_to_the_calculator_not_the_ai():
    src = open(os.path.join(ROOT, "handlers", "ai_chat.py"), encoding="utf-8").read()
    body = src[src.index("async def _talk("):][:2600]
    assert "cal_u.looks_like_math(t)" in body and body.index("cal_u.looks_like_math(t)") < body.index("classify(text)")
    from utils import cal as C
    assert C.looks_like_math("10-2") and C.looks_like_math("100-6") and C.looks_like_math("10+2")
    assert C.format_result(C.calculate("100-6")) == "94"


def test_extra_keys_rotate_and_usage_is_counted(monkeypatch, tmp_path):
    monkeypatch.setattr(S, "_path", tmp_path / "solver_keys.json"); S._data = None
    monkeypatch.setenv("SOLVE_GROQ_API_KEY", "")
    assert not S.configured()
    a, b = "gsk_" + "A" * 24, "gsk_" + "B" * 24
    assert S.add_keys([a, b, "nonsense"]) == (2, 0) and S.add_keys([a]) == (0, 1) and S.configured()
    used = []

    async def fake(body, key, timeout):
        used.append(key)
        if key == a:
            return 429, {"error": {"message": "limit"}}
        return 200, {"choices": [{"message": {"content": "Answer: 2"}}], "usage": {"total_tokens": 123}}
    monkeypatch.setattr(S, "_post", fake)
    assert asyncio.run(S.solve("1+1")).endswith("Answer: 2") and asyncio.run(S.solve("1+1")).endswith("Answer: 2")
    assert S._st(b)["tokens"] == 246 and S._st(a)["err"] >= 1 and "2 key(s)" in S.usage_text()
    S._data = None                                       # survives a restart
    assert S.all_keys() == [a, b] and S._st(b)["total_tokens"] == 246
    assert S.remove_key("1") == "…" + a[-4:] and S.all_keys() == [b]
