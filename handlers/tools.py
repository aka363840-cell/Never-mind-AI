"""🧰 Tools handlers — restore body from last known-good commit, then attach util_cmds."""
from __future__ import annotations

import re
import urllib.request

_URL = "https://raw.githubusercontent.com/aka363840-cell/Never-mind-AI/73202fff2c44a6adc5726e7025ae019ba38279c4/handlers/tools.py"
_src = urllib.request.urlopen(_URL, timeout=30).read().decode()
_src = re.sub(r"(?m)^from __future__ import annotations\s*\n", "", _src, count=1)
exec(compile(_src, "handlers/tools_restored.py", "exec"), globals())

from handlers.util_cmds import router as _util_cmds_router  # noqa: E402
router.include_router(_util_cmds_router)
