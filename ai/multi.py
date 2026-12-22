"""Chain of AI providers: if one fails the next answers, and a SLOW one never makes the user wait.

How a reply is produced
1. Providers are tried in priority order (AI_PROVIDERS). Parked (recently failed / out of quota) ones are skipped.
2. The first one starts alone. If it fails, the next starts INSTANTLY. If it is merely slow (no answer after
   `hedge` seconds) the next one is started IN PARALLEL and whichever answers first wins; the loser is cancelled.
3. The user only sees 'busy' when every provider failed or the total `budget` ran out.
Imports nothing from the game (like the rest of the ai package).
"""
from __future__ import annotations

import asyncio
import logging
import os
import time

from ai.base import AIError, AIQuotaExceeded, AIUnavailable, ChatTurn

log = logging.getLogger(__name__)


_HARD_WORDS = ("explain", "samjha", "समझा", "why", "kyun", "kyu ", "how ", "kaise", "difference", "farak", "compare", "vs ", "code", "program",
               "function", "error", "bug", "essay", "likh", "write", "summar", "translate", "anuvad", "solve", "calculate", "step", "detail",
               "advice", "salah", "plan", "idea", "story", "kahani", "poem", "email", "letter", "```", "def ", "class ")


def is_hard(turns: list[ChatTurn]) -> bool:
    """Needs the stronger model: pictures, long messages, code/maths, or an explain/write/compare style request. Plain chat is not hard."""
    last = turns[-1] if turns else None
    if last is None:
        return False
    if getattr(last, "image", None):
        return True
    t = (last.text or "")
    if t.startswith("[Info for you") and "]\n" in t:
        t = t.rsplit("]\n", 1)[1]                      # drop the hidden who/when/reply note the chat handler puts in front: judge only what the person wrote
    t = t.lower()
    if len(t) > 100:
        return True
    return any(w in t for w in _HARD_WORDS) or sum(c.isdigit() for c in t) >= 3


class MultiProvider:
    name = "multi"

    def __init__(self, providers: list, *, hedge: float = 2.5, budget: float = 10.0):
        if not providers:
            raise ValueError("no AI provider configured")
        self._providers = list(providers)
        self._hedge = hedge
        self.budget = budget
        self._rest: dict[int, float] = {}          # id(provider) -> parked until (monotonic)
        self.key_count = sum(getattr(p, "key_count", 1) for p in providers)
        self.last_error = ""
        self.last_winner = ""

    # ------------------------------------------------------------------ lifecycle
    async def close(self) -> None:
        await asyncio.gather(*(p.close() for p in self._providers if hasattr(p, "close")), return_exceptions=True)

    def names(self) -> str:
        return ", ".join(p.name for p in self._providers)

    # ------------------------------------------------------------------ generation
    def _usable(self) -> list:
        now = time.monotonic()
        return [p for p in self._providers if self._rest.get(id(p), 0.0) <= now]

    def _park(self, p, e: Exception) -> None:
        if isinstance(e, AIQuotaExceeded):
            secs = max(10, min(e.retry_after, 600))
        elif getattr(e, "auth", False):
            secs = 600
        else:
            secs = 20
        self._rest[id(p)] = time.monotonic() + secs
        self.last_error = f"{p.name}: {e}"
        log.warning("AI provider %s failed (%s) -> skipped for %ds", p.name, e or type(e).__name__, secs)

    async def generate(self, system: str, turns: list[ChatTurn], *, temperature: float = 0.9, json_mode: bool = False) -> str:
        queue = self._usable()
        if not queue:                                   # everything parked: don't wait for the park time, probe the one that frees first
            soonest = min(self._providers, key=lambda p: self._rest.get(id(p), 0.0))
            self._rest.pop(id(soonest), None)
            queue = [soonest]
        hard = is_hard(turns)
        if not hard and os.getenv("AI_CASUAL_FAST", "0") == "1":                                    # casual chat: the fast provider (groq) answers first; hard questions keep the priority order (gemini first)
            queue.sort(key=lambda p: 0 if getattr(p, "name", "") == "groq" else 1)
        hedge = max(self._hedge, 8.0) if hard else self._hedge     # a hard question gives the strong model time before the backup joins
        t_end = time.monotonic() + self.budget
        pending: dict[asyncio.Task, object] = {}
        errors: list[Exception] = []

        def launch() -> None:
            p = queue.pop(0)
            task = asyncio.create_task(p.generate(system, turns, temperature=temperature, json_mode=json_mode))
            pending[task] = p

        try:
            launch()
            while pending:
                left = t_end - time.monotonic()
                if left <= 0:
                    break
                wait = min(hedge, left) if queue else left
                done, _ = await asyncio.wait(pending, timeout=wait, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    p = pending.pop(task)
                    try:
                        text = task.result()
                    except asyncio.CancelledError:
                        continue
                    except Exception as e:  # noqa: BLE001
                        errors.append(e)
                        self._park(p, e)
                        continue
                    self.last_winner = p.name
                    return text
                if queue:                                # failed fast, or too slow: bring the next provider in now
                    launch()
                elif not pending:
                    break
        finally:
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        quota = next((e for e in errors if isinstance(e, AIQuotaExceeded)), None)
        if quota is not None and all(isinstance(e, AIQuotaExceeded) for e in errors):
            raise quota
        raise next((e for e in errors if isinstance(e, AIError)), None) or AIUnavailable("AI took too long")

    async def generate_stream(self, system: str, turns: list[ChatTurn], *, on_update, temperature: float = 0.9,
                              json_mode: bool = False) -> str:
        queue = self._usable()
        if not queue:
            soonest = min(self._providers, key=lambda p: self._rest.get(id(p), 0.0))
            self._rest.pop(id(soonest), None)
            queue = [soonest]
        if not is_hard(turns) and os.getenv("AI_CASUAL_FAST", "0") == "1":
            queue.sort(key=lambda p: 0 if getattr(p, "name", "") == "groq" else 1)
        t_end = time.monotonic() + self.budget
        hedge = max(self._hedge, 8.0) if is_hard(turns) else self._hedge
        events: asyncio.Queue = asyncio.Queue()
        pending: dict[asyncio.Task, object] = {}
        errors: list[Exception] = []

        async def run_provider(provider) -> None:
            async def update(text: str) -> None:
                await events.put((asyncio.current_task(), "update", text))

            try:
                stream = getattr(provider, "generate_stream", None)
                if stream is None:
                    result = await provider.generate(system, turns, temperature=temperature, json_mode=json_mode)
                    await update(result)
                else:
                    result = await stream(system, turns, on_update=update, temperature=temperature, json_mode=json_mode)
            except Exception as e:  # noqa: BLE001
                await events.put((asyncio.current_task(), "error", e))
            else:
                await events.put((asyncio.current_task(), "done", result))

        def launch() -> None:
            provider = queue.pop(0)
            pending[asyncio.create_task(run_provider(provider))] = provider

        async def cancel_others(keep: asyncio.Task) -> None:
            losers = [task for task in pending if task is not keep]
            for task in losers:
                pending.pop(task, None)
                task.cancel()
            if losers:
                await asyncio.gather(*losers, return_exceptions=True)

        winner: asyncio.Task | None = None
        hedge_at = time.monotonic() + hedge
        try:
            launch()
            while pending:
                now = time.monotonic()
                left = t_end - now
                if left <= 0:
                    break
                wait = left if winner is not None or not queue else min(left, max(0.0, hedge_at - now))
                try:
                    if events.empty():
                        task, kind, value = await asyncio.wait_for(events.get(), timeout=wait)
                    else:
                        task, kind, value = events.get_nowait()
                except asyncio.TimeoutError:
                    if queue and winner is None:
                        launch()
                        hedge_at = time.monotonic() + hedge
                        continue
                    break
                if task not in pending:
                    continue
                provider = pending[task]
                if kind == "update":
                    if winner is None and value:
                        winner = task
                        await cancel_others(winner)
                    if task is winner:
                        await on_update(value)
                elif kind == "done":
                    if winner is None:
                        winner = task
                        await cancel_others(winner)
                    if task is winner:
                        pending.pop(task, None)
                        self.last_winner = provider.name
                        return value
                else:
                    pending.pop(task, None)
                    errors.append(value)
                    self._park(provider, value)
                    if task is winner:
                        winner = None
                        await on_update("")
                        if queue:
                            launch()
                            hedge_at = time.monotonic() + hedge
                    elif winner is None and queue and not pending:
                        launch()
                        hedge_at = time.monotonic() + hedge
        finally:
            remaining = list(pending)
            for task in remaining:
                task.cancel()
            if remaining:
                await asyncio.gather(*remaining, return_exceptions=True)
        quota = next((e for e in errors if isinstance(e, AIQuotaExceeded)), None)
        if quota is not None and errors and all(isinstance(e, AIQuotaExceeded) for e in errors):
            raise quota
        raise next((e for e in errors if isinstance(e, AIError)), None) or AIUnavailable("AI took too long")

    # ------------------------------------------------------------------ owner diagnostics (/aitest, startup log)
    async def self_test(self) -> tuple[bool, str]:
        async def one(p) -> tuple[bool, str]:
            test = getattr(p, "self_test", None)
            if test is None:
                return True, f"{p.name}: no self-test"
            try:
                return await test()
            except Exception as e:  # noqa: BLE001
                return False, f"{p.name}: ❌ {type(e).__name__}: {e}"

        results = await asyncio.gather(*(one(p) for p in self._providers))
        ok = any(r[0] for r in results)
        good = sum(1 for r in results if r[0])
        head = f"{good}/{len(self._providers)} providers working ({self.names()}). If one fails the next answers automatically."
        return ok, head + "\n\n" + "\n\n".join(r[1] for r in results)
