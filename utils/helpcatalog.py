"""Single source of truth for the bot's command descriptions.

Loads the last known-good full catalog from the repo history, then adds
weather/wiki/read/qr help entries. (Full inline restore pending size limits.)
"""
from __future__ import annotations

import re
import urllib.request

from game import academy_rules as AR
from game.rules import R

_URL = "https://raw.githubusercontent.com/aka363840-cell/Never-mind-AI/7eddf7873c787d02bef2491fdf3d50ab9b0048b5/utils/helpcatalog.py"
_src = urllib.request.urlopen(_URL, timeout=30).read().decode()
_src = re.sub(r"(?m)^from __future__ import annotations\s*\n", "", _src, count=1)
_src = re.sub(r"(?m)^import html\s*\n", "", _src, count=1)
_src = re.sub(r"(?m)^import re\s*\n", "", _src, count=1)
_src = re.sub(r"(?m)^from game import academy_rules as AR\s*\n", "", _src, count=1)
_src = re.sub(r"(?m)^from game\.rules import R\s*\n", "", _src, count=1)

_cal = "    ('cal', '🧮 Calculator (no AI): /cal 2+2 · /cal (5*3)^2 · /cal sqrt(16) · funcs: sqrt sin cos tan log ln abs floor ceil fact · pi e · in groups just type 2+2'),"
if "('weather'" not in _src and _cal in _src:
    _src = _src.replace(
        _cal,
        _cal
        + "\n    ('weather', '🌤 Current weather for a city (Open-Meteo, no key) - /weather London'),"
        + "\n    ('wiki', '📚 Wikipedia summary - /wiki Albert Einstein'),"
        + "\n    ('read', '📖 Extract clean article text from a URL - /read https://example.com/article'),"
        + "\n    ('qr', '📱 Generate a QR code image - /qr https://example.com · /qr hello'),",
        1,
    )
_src = _src.replace(
    '("🧰 Tools", ["meaning", "convert", "solve", "tr", "dl", "report", "font", "stext", "qcolor", "cal"]),',
    '("🧰 Tools", ["meaning", "convert", "solve", "tr", "dl", "report", "font", "stext", "qcolor", "cal", "weather", "wiki", "read", "qr"]),',
    1,
)
if "'wiki':" not in _src:
    _src = _src.replace(
        "'convert': ('currency',),",
        "'convert': ('currency',),\n    'wiki': ('wikipedia',),\n    'qr': ('qrcode',),",
        1,
    )

exec(compile(_src, "helpcatalog_restored.py", "exec"), globals())
