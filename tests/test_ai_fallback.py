"""Provider chain: fallback, parallel backup for slow providers, OpenAI-compatible rotation. No network (local fake server)."""
from __future__ import annotations

import asyncio
import json
import time

import pytest
from aiohttp import web

from ai.base import AIQuotaExceeded, AIUnavailable, ChatTurn
from ai import gemini
from ai.gemini import GeminiProvider
from ai.multi import MultiProvider
from ai.openai_compat import OpenAICompatProvider

T = [ChatTurn("user", "hi")]


class Fake:
    def __init__(self, name, result=None, delay=0.0, exc=None):
        self.name, self.result, self.delay, self.exc, self.calls = name, result, delay, exc, 0

    async def generate(self, system, turns, **kw):
        self.calls += 1
        await asyncio.sleep(self.delay)
        if self.exc:
            raise self.exc
        return self.result

    async def generate_stream(self, system, turns, *, on_update, **kw):
        self.calls += 1
        await asyncio.sleep(self.delay)
        if self.exc:
            raise self.exc
        await on_update(self.result)
        return self.result


def run(c):
    return asyncio.run(c)


def test_fast_failure_switches_instantly():
    a, b = Fake("a", exc=AIQuotaExceeded(60)), Fake("b", "from b")
    t = time.monotonic()
    assert run(MultiProvider([a, b], hedge=2.5, budget=5).generate("s", T)) == "from b"
    assert time.monotonic() - t < 0.5


def test_slow_primary_is_raced_by_backup():
    a, b = Fake("a", "from a", delay=3), Fake("b", "from b", delay=0.1)
    t = time.monotonic()
    assert run(MultiProvider([a, b], hedge=0.3, budget=5).generate("s", T)) == "from b"
    assert time.monotonic() - t < 1.0


def test_failed_provider_is_skipped_next_time():
    a, b = Fake("a", exc=AIUnavailable("down")), Fake("b", "ok")

    async def go():
        m = MultiProvider([a, b], hedge=1, budget=5)
        await m.generate("s", T)
        await m.generate("s", T)
        return a.calls

    assert run(go()) == 1


def test_streaming_provider_fallback_clears_partial_text():
    async def go():
        seen = []

        async def update(text):
            seen.append(text)

        class BrokenStream(Fake):
            async def generate_stream(self, system, turns, *, on_update, **kw):
                await on_update("partial")
                raise AIUnavailable("stream stopped")

        primary = BrokenStream("primary")
        backup = Fake("backup", "streamed reply")
        chain = MultiProvider([primary, backup], budget=3)
        answer = await chain.generate_stream("s", T, on_update=update)
        return answer, seen

    answer, seen = run(go())
    assert answer == "streamed reply"
    assert seen == ["partial", "", "streamed reply"]


def test_streaming_races_backup_when_primary_stalls():
    async def go():
        seen = []

        async def update(text):
            seen.append(text)

        primary = Fake("primary", "slow", delay=2)
        backup = Fake("backup", "fast", delay=0.05)
        chain = MultiProvider([primary, backup], hedge=0.1, budget=3)
        answer = await chain.generate_stream("s", T, on_update=update)
        return answer, seen

    answer, seen = run(go())
    assert answer == "fast"
    assert seen == ["fast"]


def test_all_fail_raises():
    m = MultiProvider([Fake("a", exc=AIQuotaExceeded(30)), Fake("b", exc=AIQuotaExceeded(30))], budget=3)
    with pytest.raises(AIQuotaExceeded):
        run(m.generate("s", T))


def test_openai_compat_rotates_keys_and_models():
    seen = []

    async def handler(req):
        auth, body = req.headers["Authorization"], await req.json()
        seen.append((auth, body["model"]))
        if auth.endswith("k1"):
            return web.json_response({"error": {"message": "rate"}}, status=429)
        if body["model"] == "dead":
            return web.json_response({"error": {"message": "model not found"}}, status=404)
        return web.json_response({"choices": [{"message": {"content": "<think>x</think> hello"}}]})

    async def go():
        app = web.Application()
        app.router.add_post("/v1/chat/completions", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        p = OpenAICompatProvider("x", f"http://127.0.0.1:{port}/v1", ["k1", "k2"], ["dead", "good"], timeout=3, budget=6)
        try:
            return await p.generate("s", T)
        finally:
            await p.close()
            await runner.cleanup()

    assert run(go()) == "hello"


def test_openai_compat_streams_incremental_sse():
    async def handler(req):
        body = await req.json()
        assert body["stream"] is True
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(req)
        for content in ("hello", " world"):
            chunk = {"choices": [{"delta": {"content": content}}]}
            await response.write(f"data: {json.dumps(chunk)}\n\n".encode())
        await response.write(b"data: [DONE]\n\n")
        return response

    async def go():
        app = web.Application()
        app.router.add_post("/v1/chat/completions", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        provider = OpenAICompatProvider("x", f"http://127.0.0.1:{port}/v1", ["k"], ["m"], timeout=3, budget=6)
        updates = []

        async def update(text):
            updates.append(text)

        try:
            answer = await provider.generate_stream("s", T, on_update=update)
            return answer, updates
        finally:
            await provider.close()
            await runner.cleanup()

    answer, updates = run(go())
    assert answer == "hello world"
    assert updates == ["hello", "hello world"]


def test_gemini_streams_incremental_sse(monkeypatch):
    async def handler(req):
        body = await req.json()
        assert body["contents"][0]["parts"][0]["text"] == "hi"
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(req)
        for text in ("hello", " world"):
            chunk = {"candidates": [{"content": {"parts": [{"text": text}]}}]}
            await response.write(f"data: {json.dumps(chunk)}\n\n".encode())
        await response.write(b"data: {\"candidates\":[{\"finishReason\":\"STOP\"}]}\n\n")
        return response

    async def go():
        app = web.Application()
        app.router.add_post("/v1beta/models/gemini-flash:streamGenerateContent", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        provider = GeminiProvider("k", ("gemini-flash",), timeout=3, budget=6)
        monkeypatch.setattr(gemini, "BASE", f"http://127.0.0.1:{port}/v1beta/models")
        updates = []

        async def update(text):
            updates.append(text)

        try:
            answer = await provider.generate_stream("s", T, on_update=update)
            return answer, updates
        finally:
            await provider.close()
            await runner.cleanup()

    answer, updates = run(go())
    assert answer == "hello world"
    assert updates == ["hello", "hello world"]
