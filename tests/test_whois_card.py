from types import SimpleNamespace as NS

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("aiogram")


def test_card_shows_id_role_and_profile_but_no_wallet():
    from datetime import datetime
    from handlers.whois import card
    tg = NS(full_name="Aarav K", username="aarav", is_bot=False, is_premium=True)
    member = NS(status="administrator", custom_title="Boss")
    row = NS(first_name="Aarav", username="aarav", level=7, xp=1200, kills=3, deaths=1, wins=5, losses=2, title=None, created_at=datetime(2026, 1, 2))
    t = card(tg, member, row, 42, "none", 9, (7, "Priya", 12))
    for part in ("Aarav K", "<code>42</code>", "@aarav", "Admin", "Boss", "Level 7", "K/D 3/1", "Reputation: 9", "Priya", "Premium"):
        assert part in t
    assert "💎" not in t and "bank" not in t.lower()
    assert "Not a player" in card(tg, None, None, 42, "none", 0, None)
