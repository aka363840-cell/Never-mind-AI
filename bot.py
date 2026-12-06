"""Telegram game / family / fun bot — entrypoint. Run:  python bot.py
Bootstrap: load last known-good bot.py body and apply /cal registration patches.
"""
from __future__ import annotations

import os
import re
import urllib.request

os.chdir(os.path.dirname(os.path.abspath(__file__)))

_URL = "https://raw.githubusercontent.com/aka363840-cell/Never-mind-AI/e794e063a1b69a6b6a877b88101772ce0565a30e/bot.py"
_src = urllib.request.urlopen(_URL, timeout=30).read().decode()

# Apply /cal registration patches
_src = _src.replace(
    "tools as tools_h, wordseek as wordseek_h",
    "tools as tools_h, cal as cal_h, wordseek as wordseek_h",
    1,
)
_src = _src.replace(
    "dp.message.outer_middleware(tools_h.LinkMiddleware())             # pasted Instagram/YouTube/Facebook/Pinterest/TikTok/X links are downloaded (groups only, 5/day per user)\n",
    "dp.message.outer_middleware(tools_h.LinkMiddleware())             # pasted Instagram/YouTube/Facebook/Pinterest/TikTok/X links are downloaded (groups only, 5/day per user)\n"
    "    dp.message.outer_middleware(cal_h.MathMiddleware())               # pure math lines in groups (2+2) get answered\n",
    1,
)
_src = _src.replace(
    "quote_h.router, tools_h.router, whois_h.router",
    "quote_h.router, tools_h.router, cal_h.router, whois_h.router",
    1,
)

# Strip remote future import + chdir (already applied above)
_src = re.sub(r"(?m)^from __future__ import annotations\s*\n", "", _src, count=1)
_src = re.sub(
    r"(?m)^os\.chdir\(os\.path\.dirname\(os\.path\.abspath\(__file__\)\)\).*\n",
    "",
    _src,
    count=1,
)

exec(compile(_src, "bot_restored.py", "exec"), globals())
