"""helpcatalog — restored via bootstrap (loads last good commit + /q help patches)."""
from __future__ import annotations

import html
import urllib.request

from game import academy_rules as AR
from game.rules import R

_URL = "https://raw.githubusercontent.com/aka363840-cell/Never-mind-AI/ba3a230ad7f89a5e64fe255a756893fc022b1ed1/utils/helpcatalog.py"
_src = urllib.request.urlopen(_URL, timeout=25).read().decode()

_old_q = "('q', '💬 Quote sticker: reply with /q · /q 3 (more messages) · /q red|#cbafff|random · /q r (keep the replied-to message)'),"
_new_q = "('q', '💬 Quote sticker (QuotLy-style): reply with /q · /q 3 · /q red|#cbafff|random · /q r (reply context) · /q m (media) · /q c (crop) · /q p (PNG) · /q i (photo) · /q s1.5 (scale)'),"
_src = _src.replace(_old_q, _new_q, 1)
if "('qcolor'" not in _src:
    _src = _src.replace(_new_q, _new_q + "\n    ('qcolor', '🎨 Save your default quote background colour: /qcolor red · /qcolor #cbafff · /qcolor random · /qcolor reset'),", 1)
_src = _src.replace(
    '("🧰 Tools", ["meaning", "convert", "tr", "dl", "report", "font", "stext"]),',
    '("🧰 Tools", ["meaning", "convert", "tr", "dl", "report", "font", "stext", "qcolor"]),',
    1,
)

# Execute patched source in this module's globals so all names land here.
exec(compile(_src, "helpcatalog_restored.py", "exec"), globals())
