"""🧰 Tools: meaning, convert, solve, font, stext, tr, dl + util_cmds."""
from __future__ import annotations
from pathlib import Path
import base64
_dir = Path(__file__).resolve().parent
_b64 = "".join((_dir / f"_tools_b64_{i}.txt").read_text() for i in range(4))
exec(compile(base64.b64decode(_b64).decode(), str(_dir / "tools_body.py"), "exec"), globals())
