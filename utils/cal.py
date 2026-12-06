"""Safe math evaluator for /cal — pure AST, no eval(), no AI."""
from __future__ import annotations

import ast
import math
import operator
import re
from typing import Any

_HAS_OP = re.compile(r"[\+\-\*/\^%\(\)]|sqrt|sin|cos|tan|log|ln|abs|floor|ceil|round|fact|pi|e\b", re.I)

_BIN = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _factorial(n: float) -> float:
    if n < 0 or n != int(n) or n > 200:
        raise ValueError("factorial only for integers 0…200")
    return float(math.factorial(int(n)))


_FUNCS: dict[str, Any] = {
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "log": math.log10,
    "log10": math.log10,
    "ln": math.log,
    "log2": math.log2,
    "abs": abs,
    "floor": math.floor,
    "ceil": math.ceil,
    "round": round,
    "fact": _factorial,
    "factorial": _factorial,
    "exp": math.exp,
    "pow": pow,
}
_CONSTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}


def normalize(expr: str) -> str:
    s = (expr or "").strip()
    s = s.replace("×", "*").replace("÷", "/").replace("−", "-").replace("–", "-")
    s = s.replace("^", "**")
    s = re.sub(r"(?i)\bpi\b", "pi", s)
    return s


def _eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        raise ValueError("only numbers allowed")
    if isinstance(node, ast.Num):  # type: ignore[attr-defined]
        return float(node.n)  # type: ignore[attr-defined]
    if isinstance(node, ast.BinOp):
        op = _BIN.get(type(node.op))
        if op is None:
            raise ValueError("unsupported operator")
        left, right = _eval(node.left), _eval(node.right)
        if op is operator.pow and (abs(left) > 1e6 or abs(right) > 1000):
            raise ValueError("power too large")
        if op in (operator.truediv, operator.floordiv, operator.mod) and right == 0:
            raise ZeroDivisionError("division by zero")
        return float(op(left, right))
    if isinstance(node, ast.UnaryOp):
        op = _UNARY.get(type(node.op))
        if op is None:
            raise ValueError("unsupported unary op")
        return float(op(_eval(node.operand)))
    if isinstance(node, ast.Name):
        key = node.id.lower()
        if key in _CONSTS:
            return _CONSTS[key]
        raise ValueError(f"unknown name: {node.id}")
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ValueError("only simple functions")
        fn = _FUNCS.get(node.func.id.lower())
        if fn is None:
            raise ValueError(f"unknown function: {node.func.id}")
        if node.keywords:
            raise ValueError("no keyword args")
        args = [_eval(a) for a in node.args]
        if len(args) > 3:
            raise ValueError("too many arguments")
        return float(fn(*args))
    raise ValueError("unsupported expression")


def calculate(expr: str) -> float:
    s = normalize(expr)
    if not s or len(s) > 200:
        raise ValueError("expression empty or too long")
    if re.search(r"__|import|getattr|class|lambda|exec|eval|open|os\.|sys\.", s, re.I):
        raise ValueError("invalid expression")
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError as e:
        raise ValueError("could not parse expression") from e
    return _eval(tree)


def format_result(value: float) -> str:
    if math.isnan(value) or math.isinf(value):
        raise ValueError("result is not a real number")
    if abs(value) > 1e15:
        return f"{value:.10g}"
    if value == int(value) and abs(value) < 1e12:
        return str(int(value))
    return f"{value:.12g}"


def looks_like_math(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t) > 120 or t.startswith("/"):
        return False
    if not _HAS_OP.search(t):
        return False
    cleaned = normalize(t)
    if re.search(r"[a-zA-Z]", cleaned):
        words = re.findall(r"[a-zA-Z_]+", cleaned)
        allowed = set(_FUNCS) | set(_CONSTS) | {"fact"}
        if any(w.lower() not in allowed for w in words):
            return False
    if not re.search(r"\d", cleaned):
        return False
    try:
        calculate(cleaned)
        return True
    except Exception:
        return False
