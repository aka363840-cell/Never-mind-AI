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
