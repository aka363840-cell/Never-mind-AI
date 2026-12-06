"""helpcatalog — restored via bootstrap (loads last good commit + small help patches)."""
from __future__ import annotations

import html
import re
import urllib.request

from game import academy_rules as AR
from game.rules import R

_URL = "https://raw.githubusercontent.com/aka363840-cell/Never-mind-AI/ba3a230ad7f89a5e64fe255a756893fc022b1ed1/utils/helpcatalog.py"
_src = urllib.request.urlopen(_URL, timeout=25).read().decode()

# Drop module header imports (already provided above); keep the body.
_src = re.sub(r"(?m)^from __future__ import annotations\s*\n", "", _src, count=1)
_src = re.sub(r"(?m)^import html\s*\n", "", _src, count=1)
_src = re.sub(r"(?m)^from game import academy_rules as AR\s*\n", "", _src, count=1)
_src = re.sub(r"(?m)^from game\.rules import R\s*\n", "", _src, count=1)

# --- /q help ---
_old_q = "('q', '💬 Quote sticker: reply with /q · /q 3 (more messages) · /q red|#cbafff|random · /q r (keep the replied-to message)'),"
_new_q = "('q', '💬 Quote sticker (QuotLy-style): reply with /q · /q 3 · /q red|#cbafff|random · /q r (reply context) · /q m (media) · /q c (crop) · /q p (PNG) · /q i (photo) · /q s1.5 (scale)'),"
_src = _src.replace(_old_q, _new_q, 1)

# --- /qcolor + /cal help ---
_extra = (
    "\n    ('qcolor', '🎨 Save your default quote background colour: /qcolor red · /qcolor #cbafff · /qcolor random · /qcolor reset'),"
    "\n    ('cal', '🧮 Calculator (no AI): /cal 2+2 · /cal (5*3)^2 · /cal sqrt(16) · funcs: sqrt sin cos tan log ln abs floor ceil fact · pi e · in groups just type 2+2'),"
)
if "('qcolor'" not in _src:
    _src = _src.replace(_new_q, _new_q + "".join(_extra), 1)
elif "('cal'" not in _src:
    _src = _src.replace(
        "('qcolor', '🎨 Save your default quote background colour: /qcolor red · /qcolor #cbafff · /qcolor random · /qcolor reset'),",
        "('qcolor', '🎨 Save your default quote background colour: /qcolor red · /qcolor #cbafff · /qcolor random · /qcolor reset'),"
        + _extra[1],
        1,
    )

_src = _src.replace(
    '("🧰 Tools", ["meaning", "convert", "tr", "dl", "report", "font", "stext"]),',
    '("🧰 Tools", ["meaning", "convert", "tr", "dl", "report", "font", "stext", "qcolor", "cal"]),',
    1,
)
_src = _src.replace(
    '("🧰 Tools", ["meaning", "convert", "tr", "dl", "report", "font", "stext", "qcolor"]),',
    '("🧰 Tools", ["meaning", "convert", "tr", "dl", "report", "font", "stext", "qcolor", "cal"]),',
    1,
)

exec(compile(_src, "helpcatalog_restored.py", "exec"), globals())
