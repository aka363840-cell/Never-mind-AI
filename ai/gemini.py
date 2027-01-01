"""Google Gemini (free tier) via the REST API. Keys come only from GEMINI_API_KEYS / GEMINI_API_KEY (up to 6).

Multi-key rotation: requests are spread round-robin over the keys. When a key hits its quota (429) it is parked
for a while and the request instantly retries on the next key, so the bot only pauses if ALL keys are exhausted.
Keys must belong to DIFFERENT Google projects (quota is per project, not per key).

Robustness rules:
* Models are tried in order; 404/401/403/400/5xx on one model just moves to the next one.
* 429 (quota) on every model => AIQuotaExceeded (the service then pauses AI and tells users to retry later).
* Every non-200 answer is logged with Google's own error text, so failures are never silent.
* If every configured model fails for a NON-quota reason (renamed/retired models), the provider asks Google
  which Flash / Flash-Lite models exist (models.list) and tries those. Pro/image/etc. are always refused.
* Nothing here can switch to a paid API: Pro-class names are rejected and billing is controlled by your Google project.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time

import aiohttp

from ai.base import AIError, AIQuotaExceeded, AIUnavailable, ChatTurn

log = logging.getLogger(__name__)
# Gemini 2.5+/3 models "think" before answering, which makes the big ones slow (they hit the request timeout and get paused) and eats the
# small answer budget. We ask for as little thinking as the model allows; if a model rejects a form we step to the next one (and remember it).
_THINK_MODES: tuple[dict | None, ...] = ({"thinkingBudget": 0}, {"thinkingLevel": "minimal"}, {"thinkingLevel": "low"}, None)


BASE = "https://generativelanguage.googleapis.com/v1beta/models"
# Paid-only / non-chat families are refused outright so the bot can never drift onto paid usage.
_FORBIDDEN = re.compile(r"(pro|ultra|argon|omni|image|banana|veo|imagen|tts|live|embed|robotics|computer|audio|lyria)", re.I)
_BLOCKED_FINISH = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"}
_DELAY = re.compile(r"^(\d+(?:\.\d+)?)s$")
import os as _os
MAX_KEYS = max(1, int(_os.getenv("AI_MAX_KEYS", "30") or 30))      # keys per provider (comma separated in GEMINI_API_KEYS); extra ones used to be ignored silently
BLOCKED_REPLY = "I can't help with that one, sorry! Let's talk about something else 🦋"


def _parts(t: ChatTurn) -> list[dict]:
    """Text part, plus the picture when the turn has one (Gemini can look at it)."""
    parts: list[dict] = [{"text": t.text}]
    if getattr(t, "image", None):
        import base64
        parts.insert(0, {"inline_data": {"mime_type": t.image_mime, "data": base64.b64encode(t.image).decode()}})
    return parts


def validate_models(models: tuple[str, ...]) -> tuple[str, ...]:
    ok = tuple(m for m in models if not _FORBIDDEN.search(m))
    if not ok:
        raise ValueError("GEMINI_MODELS must list at least one free-tier Flash / Flash-Lite model (Pro models are paid).")
    return ok


def _norm(name: str) -> str:
    return name.removeprefix("models/").strip()


def _version(name: str) -> tuple:
    """'gemini-3.6-flash' -> (3, 6); used to prefer newer discovered models."""
    m = re.search(r"gemini-(\d+)(?:\.(\d+))?", name)
    return (int(m.group(1)), int(m.group(2) or 0)) if m else (0, 0)


def _retry_delay(data) -> float | None:
    if not isinstance(data, dict):
        return None
    for d in (data.get("error") or {}).get("details") or []:
        if isinstance(d, dict) and str(d.get("@type", "")).endswith("RetryInfo"):
            m = _DELAY.match(str(d.get("retryDelay", "")))
            if m:
                return float(m.group(1))
    return None


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str | list[str] | tuple[str, ...], models: tuple[str, ...], max_tokens: int = 700,
                 timeout: float = 8.0, discover: bool = False, budget: float = 14.0):
        keys = [api_key] if isinstance(api_key, str) else list(api_key)
        keys = list(dict.fromkeys(k.strip() for k in keys if k and k.strip()))[:MAX_KEYS]
        if not keys:
            raise ValueError("GEMINI_API_KEY is not set")
        self._keys = keys
        self._rest = [0.0] * len(keys)          # monotonic time until which a key is parked (quota hit)
        self._rr = 0
        self._models = [_norm(m) for m in validate_models(models)]
        self._model_rest: dict[str, float] = {}   # model -> parked until (monotonic): missing (404) for hours, too slow for 2 min
        self._quota_rest: dict[tuple[str, str], float] = {}   # (key, model) -> parked until after a 429 on THAT key+model
        self._think: dict[str, int] = {}          # model -> index into _THINK_MODES (what "think less" form this model accepts)
        self._model_why: dict[str, str] = {}      # model -> why it is paused (shown by /aitest)
        self.last_model = ""                       # the model that answered last (shown by /aitest)
        self._max_tokens = max_tokens
        self._req_timeout = timeout             # one HTTP request never waits longer than this
        self._budget = budget                   # the WHOLE reply (all keys/models/retries) never takes longer than this
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None
        self._discover = discover
        self._found: tuple[float | None, list[str]] = (None, [])
        self.last_error = ""
        self.key_count = len(keys)
        self.budget = budget

    # ------------------------------------------------------------------ lifecycle
    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    def _sess(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
        return self._session

    # ------------------------------------------------------------------ public API
    async def generate(self, system: str, turns: list[ChatTurn], *, temperature: float = 0.9, json_mode: bool = False) -> str:
        body = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": t.role, "parts": _parts(t)} for t in turns],
            "generationConfig": {"maxOutputTokens": self._max_tokens, "temperature": temperature,
                                 **({"responseMimeType": "application/json"} if json_mode else {})},
        }
        t_end = time.monotonic() + self._budget
        order = self._order()
        if not order:                                   # every key is parked => don't even call Google
            raise AIQuotaExceeded(max(30, int(min(self._rest) - time.monotonic())))
        state: dict = {"quota": None, "last": None, "tried": []}
        text = await self._sweep(self._route(), order, body, t_end, state)
        if (text is None and state["quota"] is None and self._discover and not getattr(state["last"], "auth", False)
                and t_end - time.monotonic() > 4):
            extra = [m for m in await self._discovered(self._keys[order[0]]) if m not in state["tried"]]
            if extra:
                log.warning("Configured Gemini models failed; trying models found via models.list: %s", extra)
                text = await self._sweep(extra, order, body, t_end, state)
        if text is not None:
            return text
        if state["quota"] is not None:
            raise state["quota"]
        raise state["last"] or AIUnavailable("no key available")

    async def generate_stream(self, system: str, turns: list[ChatTurn], *, on_update, temperature: float = 0.9,
                              json_mode: bool = False) -> str:
        body = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": t.role, "parts": _parts(t)} for t in turns],
            "generationConfig": {"maxOutputTokens": self._max_tokens, "temperature": temperature,
                                 **({"responseMimeType": "application/json"} if json_mode else {})},
        }
        order = self._order()
        if not order:
            raise AIQuotaExceeded(max(30, int(min(self._rest) - time.monotonic())))
        t_end = time.monotonic() + self._budget
        quota: AIQuotaExceeded | None = None
        last: Exception | None = None
        tried: set[str] = set()

        async def try_model(model: str) -> str | None:
            nonlocal quota, last
            tried.add(model)
            for idx in order:
                now = time.monotonic()
                key = self._keys[idx]
                if now >= t_end:
                    break
                if self._rest[idx] > now or self._quota_rest.get((key, model), 0) > now:
                    continue
                try:
                    text = await self._stream_attempt(model, body, key, t_end, on_update)
                except AIQuotaExceeded as e:
                    quota = quota or e
                    last = e
                    self._quota_rest[(key, model)] = time.monotonic() + min(max(e.retry_after, 60), 1800)
                except AIError as e:
                    last = e
                    if getattr(e, "auth", False):
                        self._rest[idx] = time.monotonic() + 600
                    elif getattr(e, "missing", False):
                        self._model_rest[model] = time.monotonic() + 6 * 3600
                        self._model_why[model] = "name not found for these keys"
                        break
                    elif getattr(e, "truncated", False):
                        self._model_rest[model] = time.monotonic() + 120
                except (aiohttp.ClientError, TimeoutError, asyncio.TimeoutError) as e:
                    last = AIUnavailable(f"network error: {type(e).__name__}")
                else:
                    self.last_model = model
                    return text
                await on_update("")
            return None

        for model in self._route():
            if (text := await try_model(model)) is not None:
                return text
        if (quota is None and self._discover and not getattr(last, "auth", False)
                and t_end - time.monotonic() > 4 and order):
            extra = [m for m in await self._discovered(self._keys[order[0]]) if m not in tried]
            for model in extra:
                if (text := await try_model(model)) is not None:
                    return text
        if quota is not None:
            raise quota
        raise last or AIUnavailable("no model available")

    async def _stream_attempt(self, model: str, body: dict, key: str, t_end: float, on_update) -> str:
        for attempt in range(2 + len(_THINK_MODES)):
            wait = max(1.0, min(self._req_timeout, t_end - time.monotonic()))
            try:
                async with self._sess().post(
                    f"{BASE}/{model}:streamGenerateContent", params={"alt": "sse"}, json=self._with_think(model, body),
                    timeout=aiohttp.ClientTimeout(total=wait), headers={"x-goog-api-key": key},
                ) as r:
                    if r.status != 200:
                        try:
                            data = await r.json(content_type=None)
                        except Exception:  # noqa: BLE001
                            data = {}
                        error = self._error(model, r.status, data, r.headers)
                        if r.status == 400 and self._think.get(model, 0) < len(_THINK_MODES) - 1:
                            self._think[model] = self._think.get(model, 0) + 1
                            continue
                        raise error
                    text = ""
                    visible = ""
                    finish = ""
                    async for raw in r.content:
                        line = raw.decode("utf-8", "replace").strip()
                        if not line.startswith("data:"):
                            continue
                        try:
                            data = json.loads(line[5:].strip())
                        except ValueError:
                            continue
                        if (data.get("promptFeedback") or {}).get("blockReason"):
                            await on_update(BLOCKED_REPLY)
                            return BLOCKED_REPLY
                        for candidate in data.get("candidates") or []:
                            finish = str(candidate.get("finishReason") or finish)
                            parts = (candidate.get("content") or {}).get("parts") or []
                            delta = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
                            if delta:
                                text += delta
                                visible = text
                                await on_update(visible)
                    if finish in _BLOCKED_FINISH:
                        await on_update(BLOCKED_REPLY)
                        return BLOCKED_REPLY
                    if text.strip():
                        return text.strip()
                    error = AIUnavailable(f"empty response (finishReason={finish or 'unknown'})")
                    error.truncated = finish == "MAX_TOKENS"
                    raise error
            except (aiohttp.ClientError, TimeoutError, asyncio.TimeoutError):
                raise
        raise AIUnavailable("Gemini stream request failed")

    async def _sweep(self, models: list[str], order: list[int], body: dict, t_end: float, state: dict) -> str | None:
        """BEST model first on EVERY key (the keys take turns), only then the next model on every key, and so on.
        A (key, model) that hit its limit is parked and skipped until its time is over (so the better model comes back by itself)."""
        now = time.monotonic()
        models = [m for m in models if self._model_rest.get(m, 0) <= now] or models
        for model in models:
            for idx in order:
                now = time.monotonic()
                if now >= t_end:
                    state["last"] = state["last"] or AIUnavailable("time budget used up")
                    return None
                key = self._keys[idx]
                if self._rest[idx] > now or self._quota_rest.get((key, model), 0) > now:
                    continue
                state["tried"].append(model)
                text, err = await self._attempt(model, body, key, t_end)
                if text is not None:
                    self.last_model = model
                    return text
                state["last"] = err
                if isinstance(err, AIQuotaExceeded):
                    state["quota"] = state["quota"] or err
                    self._quota_rest[(key, model)] = time.monotonic() + min(max(err.retry_after, 60), 1800)
                    log.warning("Gemini key #%d/%d model %s quota used up -> next key", idx + 1, len(self._keys), model)
                elif getattr(err, "auth", False):          # invalid / blocked key: skip it for 10 min
                    self._rest[idx] = time.monotonic() + 600
                    log.error("Gemini key #%d/%d rejected (invalid/blocked) -> parked 10 min", idx + 1, len(self._keys))
                elif getattr(err, "missing", False):
                    self._model_rest[model] = time.monotonic() + 6 * 3600
                    self._model_why[model] = "name not found for these keys"
                    break                                   # the model does not exist for us: no point on the other keys
                elif self._model_rest.get(model, 0) > time.monotonic():
                    break                                   # parked as too slow
        return None

    def _route(self) -> list[str]:
        from ai.routing import hard_question, order_models
        return order_models(self._models, hard_question.get())

    def _order(self) -> list[int]:
        """Usable keys, round-robin starting after the one used last (spreads load + quota evenly)."""
        n, now = len(self._keys), time.monotonic()
        self._rr = (self._rr + 1) % n
        return [i for i in ((self._rr + k) % n for k in range(n)) if self._rest[i] <= now]

    async def _generate_one(self, body: dict, key: str, t_end: float | None = None) -> str:
        quota: AIQuotaExceeded | None = None
        last: Exception | None = None
        tried: list[str] = []

        async def run(models: list[str]) -> str | None:
            nonlocal quota, last
            now = time.monotonic()
            usable = [m for m in models if self._model_rest.get(m, 0) <= now and self._quota_rest.get((key, m), 0) <= now]
            for model in usable or models:                    # the configured order is kept: the BEST model is tried first every time
                tried.append(model)
                text, err = await self._attempt(model, body, key, t_end)
                if text is not None:
                    self.last_model = model
                    return text                               # (no more "stick to the first model that worked": a lite model never replaces the better ones for good)
                last = err
                if isinstance(err, AIQuotaExceeded):
                    quota = quota or err
                    # this key is out on THIS model only: skip it here for a while (at most 30 min), then try the better model again
                    self._quota_rest[(key, model)] = time.monotonic() + min(max(err.retry_after, 60), 1800)
                elif getattr(err, "missing", False):
                    self._model_rest[model] = time.monotonic() + 6 * 3600     # the model name does not exist for us: stop asking every message
                    self._model_why[model] = "name not found for these keys"
                if getattr(err, "auth", False):          # bad/blocked key: every model will fail the same way
                    return None
            return None

        text = await run(self._route())
        if (text is None and quota is None and self._discover and not getattr(last, "auth", False)
                and (t_end is None or t_end - time.monotonic() > 4)):
            extra = [m for m in await self._discovered(key) if m not in tried]
            if extra:
                log.warning("Configured Gemini models failed; trying models found via models.list: %s", extra)
                text = await run(extra)
        if text is not None:
            return text
        if quota is not None:
            raise quota
        raise last or AIUnavailable("no model available")

    async def self_test(self) -> tuple[bool, str]:
        """Tests EVERY key with one tiny request. Returns (at least one key works, per-key report). Never raises."""
        body = {"system_instruction": {"parts": [{"text": "Reply with the single word OK."}]},
                "contents": [{"role": "user", "parts": [{"text": "ping"}]}],
                "generationConfig": {"maxOutputTokens": self._max_tokens, "temperature": 0.0}}
        lines, ok_n = [], 0
        for i, key in enumerate(self._keys, 1):
            tag = f"Key {i} (…{key[-4:]})"
            try:
                await self._generate_one(body, key)
                ok_n += 1
                lines.append(f"{tag}: ✅ works (model: {self.last_model or self._models[0]})")
            except AIQuotaExceeded as e:
                lines.append(f"{tag}: ⏳ quota used up (retry in ~{e.retry_after}s)")
            except AIError as e:
                lines.append(f"{tag}: ❌ {e}. {self.last_error}".strip())
            except Exception as e:  # noqa: BLE001
                lines.append(f"{tag}: ❌ {type(e).__name__}: {e}")
        head = f"{ok_n}/{len(self._keys)} keys working. Keys rotate automatically when one runs out."
        return ok_n > 0, head + "\n" + "\n".join(lines) + "\n\n" + self.model_status()

    def model_status(self) -> str:
        """Why a better model is not answering: one line per configured model (in the order they are tried)."""
        now = time.monotonic()
        out = ["Models (tried in this order):"]
        for m in self._models:
            if self._model_rest.get(m, 0) > now:
                left = int(self._model_rest[m] - now)
                out.append(f"• {m}: 🚫 paused - {self._model_why.get(m, 'failed')} (back in ~{max(left // 60, 1)} min)")
                continue
            quota = [(k, t - now) for (k, mm), t in self._quota_rest.items() if mm == m and t > now]
            if quota:
                out.append(f"• {m}: ⏳ daily/minute quota used up on {len(quota)}/{len(self._keys)} keys (next retry in ~{max(int(min(q[1] for q in quota)) // 60, 1)} min)")
            else:
                out.append(f"• {m}: ✅ ready")
        return "\n".join(out)

    # ------------------------------------------------------------------ internals
    async def _attempt(self, model: str, body: dict, key: str, t_end: float | None = None) -> tuple[str | None, Exception | None]:
        err: Exception = AIUnavailable("time budget used up")
        for attempt in range(2 + len(_THINK_MODES)):
            if t_end is not None and t_end - time.monotonic() < 1.0:
                return None, err
            try:
                status, data, headers = await self._post(model, body, key, t_end)
            except (aiohttp.ClientError, TimeoutError, asyncio.TimeoutError) as e:
                err = AIUnavailable(f"network error: {type(e).__name__}")
                if isinstance(e, (TimeoutError, asyncio.TimeoutError)) and len(self._models) > 1 and model in self._models:
                    self._model_rest[model] = time.monotonic() + 120       # slow model -> the others go first for 2 minutes
                    self._model_why[model] = "slow (timed out)"
                    return None, err                                       # timed out: never wait twice on the same model
                err.transient = True                                       # type: ignore[attr-defined]
                self.last_error = f"{model}: {err}"
                log.warning("Gemini model=%s %s", model, err)
            else:
                if status == 200:
                    try:
                        return self._extract(data), None
                    except AIUnavailable as e:
                        err = e
                        self.last_error = f"{model}: {e}"
                        log.warning("Gemini model=%s %s", model, e)
                        if getattr(e, "truncated", False) and attempt == 0:      # thinking ate the token budget
                            body = {**body, "generationConfig": {**body["generationConfig"],
                                                                 "maxOutputTokens": min(self._max_tokens * 4, 4096)}}
                            continue
                elif status == 400 and self._think.get(model, 0) < len(_THINK_MODES) - 1:      # any 400 while a "think less" form is on: it may be that form (message is often generic)
                    self._think[model] = self._think.get(model, 0) + 1            # this model does not take that "think less" form: try the next one
                    log.info("Gemini model=%s: thinking option rejected, trying the next form", model)
                    continue
                else:
                    err = self._error(model, status, data, headers)
            if getattr(err, "transient", False) and attempt == 0 and (t_end is None or t_end - time.monotonic() > 3):
                await asyncio.sleep(0.5)
                continue
            return None, err
        return None, err

    def _error(self, model: str, status: int, data, headers) -> Exception:
        e = (data.get("error") if isinstance(data, dict) else None) or {}
        msg = str(e.get("message", ""))[:200]
        self.last_error = f"{model}: HTTP {status} {e.get('status', '')} {msg}".strip()
        log.warning("Gemini model=%s -> HTTP %s %s: %s", model, status, e.get("status", ""), msg)
        if status == 429:
            retry = _retry_delay(data)
            hdr = str(headers.get("Retry-After", "")) if headers else ""
            if retry is None and hdr.replace(".", "").isdigit():
                retry = float(hdr)
            if "perday" in json.dumps(data).lower().replace(" ", "").replace("_", ""):
                retry = max(retry or 0, 900)
            return AIQuotaExceeded(int(retry) if retry else 60)
        err = AIUnavailable(f"HTTP {status}")
        if status == 404:
            err.missing = True                                             # type: ignore[attr-defined]
        if status in (401, 403) or (status == 400 and "api key" in msg.lower()):
            err.auth = True                                                # type: ignore[attr-defined]
        if status >= 500:
            err.transient = True                                           # type: ignore[attr-defined]
        return err

    def _with_think(self, model: str, body: dict) -> dict:
        mode = _THINK_MODES[min(self._think.get(model, 0), len(_THINK_MODES) - 1)]
        if mode is None:
            return body
        return {**body, "generationConfig": {**body["generationConfig"], "thinkingConfig": mode}}

    async def _post(self, model: str, body: dict, key: str, t_end: float | None = None):
        body = self._with_think(model, body)
        wait = self._req_timeout if t_end is None else max(1.0, min(self._req_timeout, t_end - time.monotonic()))
        async with self._sess().post(f"{BASE}/{model}:generateContent", json=body, timeout=aiohttp.ClientTimeout(total=wait),
                                     headers={"x-goog-api-key": key}) as r:
            try:
                data = await r.json(content_type=None)
            except Exception:  # noqa: BLE001
                data = {}
            return r.status, data, r.headers

    async def _list_models(self, key: str) -> list[str]:
        async with self._sess().get(BASE, params={"pageSize": "200"}, headers={"x-goog-api-key": key},
                                    timeout=aiohttp.ClientTimeout(total=5)) as r:
            if r.status != 200:
                log.warning("Gemini models.list -> HTTP %s", r.status)
                return []
            data = await r.json(content_type=None)
        names = []
        for m in (data or {}).get("models", []):
            if "generateContent" in (m.get("supportedGenerationMethods") or []):
                names.append(_norm(m.get("name", "")))
        return names

    async def _discovered(self, key: str) -> list[str]:
        ts, cached = self._found
        if ts is not None and time.monotonic() - ts < 600:
            return cached
        try:
            names = await self._list_models(key)
        except Exception as e:  # noqa: BLE001
            log.warning("Gemini models.list failed: %s", e)
            names = []
        flash = [n for n in names if "flash" in n and not _FORBIDDEN.search(n) and "preview" not in n and "exp" not in n]
        # newest first; plain Flash before Flash-Lite within a version
        flash.sort(key=lambda n: (_version(n), "lite" not in n), reverse=True)
        self._found = (time.monotonic(), flash[:6])
        return self._found[1]

    @staticmethod
    def _extract(data: dict) -> str:
        data = data or {}
        if (data.get("promptFeedback") or {}).get("blockReason"):
            return BLOCKED_REPLY
        try:
            cand = data["candidates"][0]
        except (KeyError, IndexError, TypeError):
            raise AIUnavailable("response had no candidates")
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought")).strip()
        if text:
            return text
        finish = str(cand.get("finishReason") or "")
        if finish in _BLOCKED_FINISH:
            return BLOCKED_REPLY
        err = AIUnavailable(f"empty response (finishReason={finish or 'unknown'})")
        err.truncated = finish == "MAX_TOKENS"                              # type: ignore[attr-defined]
        raise err
