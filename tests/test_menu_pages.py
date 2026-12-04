"""The big menu (start button / help): every button points at something that exists, and the pages are uniform."""
import ast
import os

from utils import helpcatalog as H

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _pages():
    for n in ast.parse(open(os.path.join(ROOT, "keyboards", "menus.py")).read()).body:
        if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "MENU_PAGES":
            return ast.literal_eval(n.value)
    raise AssertionError("MENU_PAGES missing")


NAV_PAGES = {"profile", "balance", "powers", "missions", "combat", "shop", "clan", "pet", "realm", "casino", "fun", "music", "tools", "ai", "about",
             "help", "family", "settings", "arcade", "academy", "modhelp"}


def test_every_menu_button_is_wired():
    titles = [t.lower() for t, _ in H.CATEGORIES]
    for _, rows in _pages():
        for row in rows:
            assert 1 <= len(row) <= 2
            for label, cb in row:
                assert len(cb) <= 64 and label
                if cb.startswith("nav:"):
                    assert cb.split(":")[1] in NAV_PAGES, cb
                elif cb.startswith("help:k:"):
                    assert any(cb.split(":")[2].lower() in t for t in titles), cb
                else:
                    assert cb in ("inv:0", "lb:rich:0", "ella:app:m", "wl:page", "rules:home", "help:home"), cb


def test_menu_has_several_pages_and_start_group_has_one_button():
    assert len(_pages()) >= 4
    src = open(os.path.join(ROOT, "handlers", "views.py")).read()
    body = src[src.index("def welcome_group_kb"):src.index("def welcome_kb")]
    assert body.count("B(text=") == 1
