import pytest

pytest.importorskip("sqlalchemy")
from services.arcade import riddle_ok


def test_riddle_answers():
    assert riddle_ok("keyboard", "A keyboard ⌨️")
    assert riddle_ok("It is a Keyboard!", "A keyboard ⌨️")
    assert riddle_ok("human", "A human being 🧍 (a baby crawls, an adult walks, an elder uses a stick)")
    assert riddle_ok("age", "Your age 🎂")
    assert not riddle_ok("mouse", "A keyboard ⌨️")
    assert not riddle_ok("", "A keyboard ⌨️")
    assert not riddle_ok("a", "A keyboard ⌨️")
