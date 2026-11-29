"""Every Mini App script must parse as an ES module - a syntax error anywhere leaves the whole app blank."""
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

JS = sorted((Path(__file__).resolve().parent.parent / "web" / "js").glob("*.js"))


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("path", JS, ids=lambda p: p.name)
def test_js_parses_as_module(path):
    with tempfile.TemporaryDirectory() as d:
        copy = Path(d) / (path.stem + ".mjs")
        copy.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        r = subprocess.run(["node", "--check", str(copy)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[:600]
