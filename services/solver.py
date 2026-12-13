"""/solve - a maths solver that shows EVERY step. Uses dedicated Groq key(s) (SOLVE_GROQ_API_KEY, comma-separated) that nothing else in the bot touches, so the quota of the chat keys is never used up by long solutions.

Why not the normal chat AI: it is tuned for short replies (450 tokens, ~10 s). Hard trigonometry / integrals need a long, slow,
reasoning answer, so this module asks for up to SOLVE_MAX_TOKENS (default 6000) tokens and waits up to SOLVE_TIMEOUT_S (default 150) seconds.
Imports nothing from the game."""
from __future__ import annotations

import logging
import os
import re
import time

log = logging.getLogger(__name__)
URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODELS = "openai/gpt-oss-120b,openai/gpt-oss-20b"

PROMPT = (
    "You are a careful maths teacher. Solve the problem COMPLETELY, showing every step. Never say it is tricky or complicated and never "
    "just describe a method - do the actual work, line by line, until you reach the final result.\n"
    "Rules:\n"
    "1. Number the steps (Step 1, Step 2, ...). Say in a few words what each step does and why it works (the identity or rule used).\n"
    "2. Write maths in PLAIN TEXT with Unicode: x², x³, √(x), π, ∫, Σ, ≤, ≥, ≠, ·, ×, θ, α, β. Fractions as (a)/(b). NO LaTeX, no $ signs, "
    "no backslashes, no markdown tables, no # headings.\n"
    "3. For integrals do not forget + C. For equations give ALL solutions (also general solutions for trigonometric ones, e.g. x = π/6 + 2πn) "
    "and check them. For limits, derivatives, series, matrices, probability or word problems do the same: complete steps.\n"
    "4. Before the last line, check the answer (differentiate the integral, substitute the solution back, or compare with a second method).\n"
    "5. The last line must be: Answer: <the final result>.\n"
    "6. Reply in the language of the question (English if unsure). Keep it clear and compact: no introduction and no closing remarks."
)


class SolveError(Exception):
    """A problem to show to the user as it is."""


# ------------------------------------------------------------------ keys: SOLVE_GROQ_API_KEY, comma-separated
_rr = 0                        # round-robin start, so the load is spread over all keys


def env_keys() -> list[str]:
    # commas, semicolons, spaces and line breaks all separate keys; stray quotes are ignored
    return [k.strip("\"'") for k in re.split(r"[,;\s]+", os.getenv("SOLVE_GROQ_API_KEY", "")) if k.strip("\"'")]


def all_keys() -> list[str]:
    out: list[str] = []
    for k in env_keys():
        if k not in out:
            out.append(k)
    return out


def tail(key: str) -> str:
    return "…" + key[-4:]


async def self_test() -> str:
    """One tiny request per solver key: does it work or not."""
    keys = all_keys()
    if not keys:
        return "🧮 /solve: no solver key set (SOLVE_GROQ_API_KEY)."
    model = models()[-1] if models() else "openai/gpt-oss-20b"
    out = []
    for i, k in enumerate(keys, 1):
        try:
            status, data, _ = await _probe(k, model)
        except Exception as e:  # noqa: BLE001
            out.append(f"solver key {i} ({tail(k)}): ❌ {type(e).__name__}")
            continue
        if status == 200:
            out.append(f"solver key {i} ({tail(k)}): ✅ works (model: {model})")
        else:
            err = data.get("error") if isinstance(data, dict) else None
            out.append(f"solver key {i} ({tail(k)}): ❌ HTTP {status} {str((err or {}).get('message', '') if isinstance(err, dict) else err)[:80]}")
    return "\n".join(out)


def configured() -> bool:
    return bool(all_keys())


def models() -> list[str]:
    return [m.strip() for m in os.getenv("SOLVE_MODELS", DEFAULT_MODELS).split(",") if m.strip()]


_GREEK = {"alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "theta": "θ", "lambda": "λ", "mu": "μ", "pi": "π", "sigma": "σ",
          "phi": "φ", "omega": "ω", "epsilon": "ε", "Delta": "Δ", "Sigma": "Σ", "Omega": "Ω", "infty": "∞"}
_SYM = {"cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "neq": "≠", "ne": "≠",
        "approx": "≈", "to": "→", "rightarrow": "→", "Rightarrow": "⇒", "implies": "⇒", "in": "∈", "int": "∫", "sum": "Σ", "prod": "∏",
        "partial": "∂", "nabla": "∇", "circ": "°", "ldots": "…", "dots": "…", "cdots": "⋯", "left": "", "right": "", "quad": "  ", "qquad": "    ",
        "sin": "sin", "cos": "cos", "tan": "tan", "cot": "cot", "sec": "sec", "csc": "csc", "ln": "ln", "log": "log", "lim": "lim",
        "arcsin": "arcsin", "arccos": "arccos", "arctan": "arctan", "sinh": "sinh", "cosh": "cosh", "tanh": "tanh", "exp": "exp"}
_SUP = str.maketrans("0123456789+-=()n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ")


def clean_math(text: str) -> str:
    """The model sometimes slips LaTeX into the answer: turn the common bits into readable plain text."""
    t = text or ""
    t = re.sub(r"</?think>", "", t)
    t = re.sub(r"\\begin\{[a-z*]+\}|\\end\{[a-z*]+\}", "", t)
    t = re.sub(r"\^\{([0-9+\-=()n]+)\}", lambda m: m.group(1).translate(_SUP), t)
    t = re.sub(r"\^([0-9n])", lambda m: m.group(1).translate(_SUP), t)
    t = re.sub(r"\^\{([^{}]+)\}", r"^(\1)", t)
    for _ in range(3):                                                     # nested \frac / \sqrt
        t = re.sub(r"\\d?frac\{([^{}]*)\}\{([^{}]*)\}", lambda m: f"({m.group(1)})/({m.group(2)})", t)
        t = re.sub(r"\\sqrt\[(\d+)\]\{([^{}]*)\}", lambda m: f"{m.group(1)}√({m.group(2)})", t)
        t = re.sub(r"\\sqrt\{([^{}]*)\}", lambda m: f"√({m.group(1)})", t)
        t = re.sub(r"\\(?:text|mathrm|mathbf|operatorname|boxed)\{([^{}]*)\}", r"\1", t)
    t = re.sub(r"\\([A-Za-z]+)", lambda m: _GREEK.get(m.group(1)) or _SYM.get(m.group(1)) or m.group(1), t)
    t = re.sub(r"_\{([^{}]+)\}", r"_\1", t)
    t = t.replace("\\(", "").replace("\\)", "").replace("\\[", "").replace("\\]", "").replace("\\,", " ").replace("\\!", "").replace("\\;", " ")
    t = t.replace("$$", "").replace("$", "")
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)                       # markdown headings
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)                                    # **bold**
    t = re.sub(r"[ \t]+\n", "\n", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def _body(model: str, question: str) -> dict:
    body = {"model": model, "temperature": 0.2,
            "messages": [{"role": "system", "content": PROMPT}, {"role": "user", "content": question}],
            "max_tokens": int(os.getenv("SOLVE_MAX_TOKENS", "6000") or 6000)}
    if "gpt-oss" in model:
        body["reasoning_effort"] = os.getenv("SOLVE_REASONING", "high")      # think hard before answering
    return body


async def _post(body: dict, key: str, timeout: float) -> tuple[int, dict]:
    import aiohttp
    async with aiohttp.ClientSession() as s:
        async with s.post(URL, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=aiohttp.ClientTimeout(total=timeout)) as r:
            try:
                return r.status, await r.json(content_type=None)
            except Exception:
                return r.status, {}


async def _probe(key: str, model: str) -> tuple[int, dict, dict]:
    import aiohttp
    body = {"model": model, "max_tokens": 8, "messages": [{"role": "user", "content": "Reply with: ok"}]}
    if "gpt-oss" in model:
        body["reasoning_effort"] = "low"
    async with aiohttp.ClientSession() as s:
        async with s.post(URL, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=aiohttp.ClientTimeout(total=30)) as r:
            try:
                data = await r.json(content_type=None)
            except Exception:
                data = {}
            return r.status, data, {}


async def solve(question: str) -> str:
    """-> the solution as plain text (steps + 'Answer: ...'). Raises SolveError with a message that can be shown.
    With several keys the next one is used when a key is refused or out of quota."""
    global _rr
    keys = all_keys()
    if not keys:
        raise SolveError("🧮 /solve is not switched on yet. The owner has to set SOLVE_GROQ_API_KEY.")
    _rr = (_rr + 1) % len(keys)
    keys = keys[_rr:] + keys[:_rr]
    t_end = time.monotonic() + float(os.getenv("SOLVE_TIMEOUT_S", "150") or 150)
    last, refused, busy = "", 0, 0
    for key in keys:
        for model in models():
            left = t_end - time.monotonic()
            if left < 8:
                break
            try:
                status, data = await _post(_body(model, question), key, left)
            except Exception as e:                                          # network / timeout: next model
                last = f"{type(e).__name__}"
                log.warning("solve %s: %s", model, last)
                continue
            if status == 200:
                try:
                    text = (data["choices"][0]["message"].get("content") or "").strip()
                except (KeyError, IndexError, TypeError, AttributeError):
                    text = ""
                text = clean_math(text)
                if text:
                    return text
                last = "empty"
                continue
            err = data.get("error") if isinstance(data, dict) else None
            last = f"HTTP {status} {str((err or {}).get('message', '') if isinstance(err, dict) else err)[:120]}"
            log.warning("solve %s (%s): %s", model, tail(key), last)
            if status in (401, 403):
                refused += 1
                break                                                       # this key is bad: next key
            if status == 429:
                busy += 1
                break                                                       # this key is used up: next key
    if busy:
        raise SolveError("⏳ The solver is busy right now (daily or per-minute limit). Try again in a few minutes.")
    if refused and refused == len(keys):
        raise SolveError("🧮 The solver key was refused. The owner should check SOLVE_GROQ_API_KEY.")
    raise SolveError("⚠️ I couldn't solve that right now. Try again, or write the problem a bit more clearly.")
