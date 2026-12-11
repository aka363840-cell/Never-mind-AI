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


def test_dms_go_to_the_inbox_when_the_switch_is_off():
    n = _src("services", "academy_notify.py")
    body = n[n.index("async def deliver_dm("):]
    assert "if not AR.academy_dms_on():" in body[:900] and "academy_inbox.add(" in body[:900]      # every deliver_dm -> inbox
    assert "inbox_nudge()" in n[n.index("async def deliver_group("):][:400]                        # group posts remind about /inbox
    assert "academy_inbox.add(uid, final_text(scr))" in _src("services", "academy_exams.py")      # exam results
    assert "academy_inbox.add(user_id, text)" in _src("services", "academy_social.py")            # duel / crush / club notices
    assert "exam_results_groups(bot, now)" in _src("services", "academy_exams.py")
    assert "academy_inbox.purge(" in _src("services", "academy_reminders.py")
    assert "ACADEMY_DMS" in _src("game", "academy_rules.py")


def test_inbox_is_reachable():
    assert "'inbox'" in _src("utils", "helpcatalog.py") and '"inbox"' in _src("utils", "helpcatalog.py")
    assert "inbox" in _src("middlewares", "dmgate.py") and "payload == \"inbox\"" in _src("handlers", "start.py")


def test_social_group_announcements_remind_about_the_inbox():
    assert "inbox_nudge()" in _src("services", "academy_social.py")
