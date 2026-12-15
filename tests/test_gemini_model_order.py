"""Gemini keeps the configured model order (best first) and only skips a model while it is parked; a lite model never takes over for good."""
import asyncio
import os
import sys
import time
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _provider(models=("gemini-9-flash", "gemini-9-flash-lite")):
    saved = sys.modules.get("aiohttp")
    if saved is None:
        st = types.ModuleType("aiohttp")
        st.ClientError = type("ClientError", (Exception,), {})
        st.ClientTimeout = lambda **k: None
        st.ClientSession = object
        sys.modules["aiohttp"] = st
    try:
        from ai.gemini import GeminiProvider
    except ModuleNotFoundError:
        pytest.skip("app dependencies missing")
    return GeminiProvider(["key-one"], models, 300, timeout=5, budget=30)


def _ok(text="hi"):
    return 200, {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}, {}


def _call(p, script):
    seen = []

    async def post(model, body, key, t_end=None):
        seen.append(model)
        return script(model)
    p._post = post
    asyncio.run(p._generate_one({"contents": []}, "key-one"))
    return seen


def test_best_model_first_then_lite_only_while_the_quota_lasts():
    p = _provider()
    quota = {"error": {"status": "RESOURCE_EXHAUSTED", "message": "slow down"}}
    first = _call(p, lambda m: (429, quota, {}) if m == "gemini-9-flash" else _ok())
    assert first == ["gemini-9-flash", "gemini-9-flash-lite"] and p.last_model == "gemini-9-flash-lite"
    again = _call(p, lambda m: _ok())                        # still parked: straight to lite, no wasted call
    assert again == ["gemini-9-flash-lite"]
    p._quota_rest.clear()                                    # quota is back -> the better model answers again (it is NOT forgotten)
    back = _call(p, lambda m: _ok())
    assert back == ["gemini-9-flash"] and p.last_model == "gemini-9-flash" and p._models[0] == "gemini-9-flash"


def test_missing_model_is_parked_for_hours():
    p = _provider()
    gone = {"error": {"status": "NOT_FOUND", "message": "model not found"}}
    assert _call(p, lambda m: (404, gone, {}) if m == "gemini-9-flash" else _ok()) == ["gemini-9-flash", "gemini-9-flash-lite"]
    assert p._model_rest["gemini-9-flash"] > time.monotonic() + 3600
    assert _call(p, lambda m: _ok()) == ["gemini-9-flash-lite"]


def test_when_every_model_is_parked_they_are_still_tried():
    p = _provider()
    p._model_rest = {m: time.monotonic() + 999 for m in p._models}
    assert _call(p, lambda m: _ok()) == ["gemini-9-flash"]


def test_openai_compatible_providers_keep_the_configured_model_order():
    _provider()                                              # makes sure the aiohttp stub is in place
    from ai.base import AIQuotaExceeded
    from ai.openai_compat import OpenAICompatProvider
    p = OpenAICompatProvider("groq", "http://x", ["k1"], ["qwen/a", "openai/b"], 100, 5, 30)
    state = {"qwen_ok": False, "seen": []}

    async def call(model, idx, msgs, temperature, json_mode, t_end):
        state["seen"].append(model)
        if model == "qwen/a" and not state["qwen_ok"]:
            raise AIQuotaExceeded(60)
        return "hi"
    p._call = call
    asyncio.run(p.generate("s", []))
    assert state["seen"] == ["qwen/a", "openai/b"] and p._models == ["qwen/a", "openai/b"]      # not reordered
    p._pair_rest.clear(); state["qwen_ok"] = True; state["seen"].clear()
    asyncio.run(p.generate("s", []))
    assert state["seen"] == ["qwen/a"]                       # the first model answers again once its limit is over


def _gen(p, script):
    seen = []

    async def post(model, body, key, t_end=None):
        seen.append((model, key))
        return script(model, key)
    p._post = post
    text = asyncio.run(p.generate("s", []))
    return text, seen


def _multi(keys=("k1", "k2", "k3"), models=("g-9-flash", "g-9-flash-lite")):
    p = _provider(models)
    p._keys = list(keys); p._rest = [0.0] * len(keys); p.key_count = len(keys); p._discover = False
    return p


def test_best_model_on_every_key_before_the_lite_model():
    p = _multi()
    quota = (429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": "x"}}, {})
    # key k1's best is out, k2 and k3 are free: the answer must still come from the BEST model (on another key), not lite
    _, seen = _gen(p, lambda m, k: quota if (m, k) == ("g-9-flash", "k1") else _ok())
    assert all(m == "g-9-flash" for m, _ in seen), seen
    assert p.last_model == "g-9-flash"


def test_lite_only_when_the_best_is_out_on_all_keys_then_the_best_returns():
    p = _multi()
    quota = (429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": "x"}}, {})
    text, seen = _gen(p, lambda m, k: quota if m == "g-9-flash" else _ok())
    assert p.last_model == "g-9-flash-lite" and [m for m, _ in seen].count("g-9-flash") == 3     # every key tried once on the best
    _, again = _gen(p, lambda m, k: _ok())                  # parked: no wasted calls on the best, straight to lite
    assert [m for m, _ in again] == ["g-9-flash-lite"]
    p._quota_rest.clear()
    _, back = _gen(p, lambda m, k: _ok())
    assert [m for m, _ in back] == ["g-9-flash"] and p.last_model == "g-9-flash"


def test_model_status_explains_why_a_better_model_is_not_used():
    import time
    import importlib
    try:
        gem = importlib.import_module("ai.gemini")
    except Exception:
        import pytest
        pytest.skip("gemini module needs aiohttp")
    g = gem.GeminiProvider.__new__(gem.GeminiProvider)
    now = time.monotonic()
    g._models = ["m-best", "m-quota", "m-ok"]
    g._keys = ["k1", "k2"]
    g._model_rest = {"m-best": now + 3600}
    g._model_why = {"m-best": "name not found for these keys"}
    g._quota_rest = {("k1", "m-quota"): now + 600}
    s = g.model_status()
    assert "m-best: 🚫 paused - name not found" in s and "m-quota: ⏳" in s and "1/2 keys" in s and "m-ok: ✅ ready" in s


def test_thinking_is_kept_low_and_a_rejected_form_steps_to_the_next():
    import asyncio
    import importlib
    try:
        gem = importlib.import_module("ai.gemini")
    except Exception:
        import pytest
        pytest.skip("gemini module needs aiohttp")
    g = gem.GeminiProvider.__new__(gem.GeminiProvider)
    g._think, g._models, g._model_rest, g._model_why, g._quota_rest = {}, ["m1"], {}, {}, {}
    g.last_error = ""
    body = {"generationConfig": {"maxOutputTokens": 50}}
    assert g._with_think("m1", body)["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
    sent = []
    answers = iter([(400, {"error": {"message": "Thinking budget is not supported for this model"}}, {}),
                    (400, {"error": {"message": "thinking_level minimal is invalid"}}, {}),
                    (200, {"ok": 1}, {})])

    async def fake_post(model, b, key, t_end=None):
        sent.append(g._with_think(model, b)["generationConfig"].get("thinkingConfig"))
        return next(answers)
    g._post = fake_post
    g._extract = lambda d: "hello"
    text, err = asyncio.run(g._attempt("m1", body, "k"))
    assert text == "hello" and err is None
    assert sent == [{"thinkingBudget": 0}, {"thinkingLevel": "minimal"}, {"thinkingLevel": "low"}] and g._think["m1"] == 2     # remembered for next time
