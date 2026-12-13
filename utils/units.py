"""Unit conversion for /convert (no network): length, weight, volume, area, speed, data, time, temperature."""
from __future__ import annotations

import re

# category -> {unit: factor to the base unit}; names are lower-case, aliases map onto them
_BASE: dict[str, dict[str, float]] = {
    "length": {"m": 1, "km": 1000, "cm": 0.01, "mm": 0.001, "mi": 1609.344, "yd": 0.9144, "ft": 0.3048, "in": 0.0254, "nmi": 1852},
    "weight": {"kg": 1, "g": 0.001, "mg": 1e-6, "t": 1000, "lb": 0.45359237, "oz": 0.028349523125, "quintal": 100, "tola": 0.01166},
    "volume": {"l": 1, "ml": 0.001, "gal": 3.785411784, "qt": 0.946352946, "pt": 0.473176473, "cup": 0.2365882365, "floz": 0.0295735295625, "tbsp": 0.0147867647813, "tsp": 0.00492892159375, "m3": 1000},
    "area": {"m2": 1, "km2": 1e6, "cm2": 1e-4, "ha": 10000, "acre": 4046.8564224, "ft2": 0.09290304, "in2": 0.00064516, "yd2": 0.83612736, "mi2": 2589988.110336, "bigha": 2529.29},
    "speed": {"m/s": 1, "km/h": 1 / 3.6, "mph": 0.44704, "kn": 0.514444, "ft/s": 0.3048},
    "data": {"b": 1, "kb": 1024, "mb": 1024 ** 2, "gb": 1024 ** 3, "tb": 1024 ** 4, "pb": 1024 ** 5, "bit": 0.125},
    "time": {"s": 1, "ms": 0.001, "min": 60, "h": 3600, "day": 86400, "week": 604800, "month": 2629746, "year": 31556952},
}
_ALIAS = {
    "meter": "m", "meters": "m", "metre": "m", "metres": "m", "kilometer": "km", "kilometers": "km", "kilometre": "km", "kilometres": "km", "kms": "km",
    "centimeter": "cm", "centimeters": "cm", "millimeter": "mm", "millimeters": "mm", "mile": "mi", "miles": "mi", "yard": "yd", "yards": "yd",
    "foot": "ft", "feet": "ft", "inch": "in", "inches": "in", "nauticalmile": "nmi",
    "kilogram": "kg", "kilograms": "kg", "kgs": "kg", "gram": "g", "grams": "g", "gm": "g", "milligram": "mg", "ton": "t", "tons": "t", "tonne": "t", "tonnes": "t",
    "pound": "lb", "pounds": "lb", "lbs": "lb", "ounce": "oz", "ounces": "oz", "quintals": "quintal", "tolas": "tola",
    "liter": "l", "liters": "l", "litre": "l", "litres": "l", "ltr": "l", "milliliter": "ml", "milliliters": "ml", "millilitre": "ml",
    "gallon": "gal", "gallons": "gal", "quart": "qt", "pint": "pt", "cups": "cup", "fl.oz": "floz", "tablespoon": "tbsp", "teaspoon": "tsp", "cc": "ml",
    "sqm": "m2", "sqkm": "km2", "sqft": "ft2", "sqin": "in2", "sqyd": "yd2", "sqmi": "mi2", "hectare": "ha", "hectares": "ha", "acres": "acre", "bighas": "bigha",
    "kph": "km/h", "kmph": "km/h", "kmh": "km/h", "mps": "m/s", "knot": "kn", "knots": "kn", "fps": "ft/s",
    "byte": "b", "bytes": "b", "kib": "kb", "mib": "mb", "gib": "gb", "tib": "tb", "bits": "bit",
    "sec": "s", "secs": "s", "second": "s", "seconds": "s", "msec": "ms", "mins": "min", "minute": "min", "minutes": "min",
    "hr": "h", "hrs": "h", "hour": "h", "hours": "h", "days": "day", "weeks": "week", "months": "month", "years": "year", "yr": "year", "yrs": "year",
}
_TEMP = {"c": "°C", "f": "°F", "k": "K", "celsius": "°C", "fahrenheit": "°F", "kelvin": "K", "°c": "°C", "°f": "°F"}
_LABEL = {"m2": "m²", "km2": "km²", "cm2": "cm²", "ft2": "ft²", "in2": "in²", "yd2": "yd²", "mi2": "mi²", "m3": "m³", "floz": "fl oz", "bit": "bit", "b": "B",
          "kb": "KB", "mb": "MB", "gb": "GB", "tb": "TB", "pb": "PB", "h": "h", "l": "L", "ml": "mL", "t": "t"}
_LOOKUP: dict[str, tuple[str, str]] = {}
for _cat, _units in _BASE.items():
    for _u in _units:
        _LOOKUP[_u] = (_cat, _u)
for _a, _u in _ALIAS.items():
    _LOOKUP[_a] = next(v for k, v in _LOOKUP.items() if k == _u)
_LOOKUP["mi2"] = ("area", "mi2")


def _norm(u: str) -> str:
    u = u.strip().lower().replace("²", "2").replace("³", "3").replace("^2", "2").replace("^3", "3").replace(" ", "")
    return u


def find_unit(u: str) -> tuple[str, str] | None:
    """('length','km') / ('temp','°C') / None for an unknown word."""
    n = _norm(u)
    if n in _TEMP:
        return ("temp", _TEMP[n])
    return _LOOKUP.get(n)


def label(cat: str, unit: str) -> str:
    return unit if cat == "temp" else _LABEL.get(unit, unit)


def _temp(v: float, a: str, b: str) -> float:
    k = v + 273.15 if a == "°C" else (v - 32) * 5 / 9 + 273.15 if a == "°F" else v
    return k - 273.15 if b == "°C" else (k - 273.15) * 9 / 5 + 32 if b == "°F" else k


def convert(amount: float, a: str, b: str) -> tuple[float, str, str] | None:
    """-> (result, label_a, label_b); None when a or b is unknown or they measure different things."""
    ua, ub = find_unit(a), find_unit(b)
    if not ua or not ub or ua[0] != ub[0]:
        return None
    cat = ua[0]
    if cat == "temp":
        return _temp(amount, ua[1], ub[1]), ua[1], ub[1]
    f = _BASE[cat]
    return amount * f[ua[1]] / f[ub[1]], label(cat, ua[1]), label(cat, ub[1])


_PARSE = re.compile(r"^\s*(-?[\d.]+)\s*([^\s\d].*?)\s+(?:to|in|into)?\s*([^\s\d]\S*)\s*$", re.I)


def parse(args: str) -> tuple[float, str, str] | None:
    """'10 km to mi' / '5 kg lb' / '100 f c' / '2.5 miles in km' -> (10.0, 'km', 'mi'); None when it can't be read."""
    t = (args or "").replace(",", "").strip()
    t = re.sub(r"(?i)^(-?[\d.]+)([a-z°/]+)", r"\1 \2", t)
    t = re.sub(r"(?i)\s+(to|in|into)\s+", " ", t)
    p = t.split()
    if len(p) != 3:
        return None
    try:
        v = float(p[0])
    except ValueError:
        return None
    if abs(v) > 1e15:
        return None
    return v, p[1], p[2]


def fmt(x: float) -> str:
    if x != x or x in (float("inf"), float("-inf")):
        return "?"
    if x == 0:
        return "0"
    ax = abs(x)
    if ax >= 1e12 or ax < 1e-4:
        return f"{x:.4g}"
    s = f"{x:,.4f}" if ax < 1000 else f"{x:,.2f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def text(amount: float, a: str, b: str) -> str | None:
    r = convert(amount, a, b)
    if not r:
        return None
    val, la, lb = r
    return f"📏 <b>{fmt(amount)} {la} = {fmt(val)} {lb}</b>"
