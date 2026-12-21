"""services/botrelay.py: which bot answers which site, and what counts as media (no Telegram needed)."""
from types import SimpleNamespace as NS

from services import botrelay as R


def test_bots_per_site(monkeypatch):
    for k in ("RELAY_IG_BOT", "RELAY_ALL_BOT"):
        monkeypatch.delenv(k, raising=False)
    assert R.bots_for("instagram") == ["IGdownlaoderinstabot", "allsaverbot"]
    assert R.bots_for("youtube") == ["allsaverbot"]
    assert R.bots_for("tiktok") == []
    monkeypatch.setenv("RELAY_ALL_BOT", "=@other_bot")
    assert R.bots_for("youtube") == ["other_bot"]


def test_configured_needs_all_three(monkeypatch):
    for k in ("RELAY_SESSION", "TELEGRAM_API_ID", "TELEGRAM_API_HASH", "RELAY_OFF"):
        monkeypatch.delenv(k, raising=False)
    assert not R.configured()
    monkeypatch.setenv("RELAY_SESSION", "abc"); monkeypatch.setenv("TELEGRAM_API_ID", "123"); monkeypatch.setenv("TELEGRAM_API_HASH", "h")
    assert R.configured()
    monkeypatch.setenv("RELAY_OFF", "1")
    assert not R.configured()
    monkeypatch.delenv("RELAY_OFF"); monkeypatch.delenv("RELAY_SESSION"); monkeypatch.setenv("VK_SESSION", "vk")
    assert R.configured() and R.sessions() == ["vk"]
    monkeypatch.setenv("VK_EXTRA_SESSIONS", "vk, two\nthree")
    assert R.sessions() == ["vk", "two", "three"]


def test_classify_ignores_status_text():
    assert R.classify(NS(video=None, gif=None, document=None, photo=None)) == ""
    assert R.classify(NS(video=object(), gif=None, document=None, photo=None)) == "video"
    assert R.classify(NS(video=None, gif=None, document=NS(mime_type="video/mp4"), photo=None)) == "video"
    assert R.classify(NS(video=None, gif=None, document=NS(mime_type="audio/mpeg"), photo=None)) == ""
    assert R.classify(NS(video=None, gif=None, document=None, photo=object())) == "photo"
