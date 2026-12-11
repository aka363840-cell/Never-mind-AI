"""Owner request: no Academy DMs - only the group announcements. Pure checks (switch + the gated code paths in the sources)."""
import os

from game import academy_rules as AR

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(*p):
    return open(os.path.join(ROOT, *p)).read()


def test_switch_is_off_by_default_and_can_be_turned_on(monkeypatch):
    monkeypatch.delenv("ACADEMY_DMS", raising=False)
    assert AR.academy_dms_on() is False
    for v in ("1", "true", "yes", "on"):
        monkeypatch.setenv("ACADEMY_DMS", v)
        assert AR.academy_dms_on() is True
    monkeypatch.setenv("ACADEMY_DMS", "0")
    assert AR.academy_dms_on() is False


def test_every_automatic_academy_dm_is_behind_the_switch():
    r = _src("services", "academy_reminders.py")
    for fn in ("async def _enroll_dms(", "async def enrolled_reminder_tick(", "async def _recap_dms("):
        body = r[r.index(fn):]
        assert "if not AR.academy_dms_on():" in body[:900], fn
    assert "if AR.academy_dms_on() else []" in _src("services", "academy_graduation.py")           # no report-card DMs
    assert "if AR.academy_dms_on():" in _src("services", "academy_exams.py")                       # no exam-result DMs
    assert "out.dm if AR.academy_dms_on() else ()" in _src("services", "academy_social.py")        # no duel / crush / club DMs
    assert "ACADEMY_DMS" in _src("game", "academy_rules.py")
