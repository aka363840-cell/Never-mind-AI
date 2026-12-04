"""The big menu (start button / help): every button points at something that exists, the pages are uniform, and every /help category has its own button."""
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
    for _, rows in _pages():
        for row in rows:
            assert 1 <= len(row) <= 2
            for label, cb in row:
                assert len(cb) <= 64 and label
                if cb.startswith("nav:"):
                    assert cb.split(":")[1] in NAV_PAGES, cb
                else:
                    assert cb in ("inv:0", "lb:rich:0", "ella:app:m", "wl:page"), cb


def test_no_two_buttons_share_a_destination():
    seen = [cb for _, rows in _pages() for row in rows for _, cb in row]
    assert len(seen) == len(set(seen))


def test_command_pages_cover_every_help_category_once():
    import importlib.util
    spec = importlib.util.spec_from_file_location("menus_probe", os.path.join(ROOT, "keyboards", "menus.py"))
    try:
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)                      # needs aiogram; skipped in a bare sandbox
    except ModuleNotFoundError:
        import pytest
        pytest.skip("aiogram missing")
    titles = [t for t, _ in H.CATEGORIES]
    pages = m.command_pages(titles)
    cbs = [c for _, rows in pages for r in rows for _, c in r]
    assert cbs == [f"help:c{i}" for i in range(len(titles))]
    assert all(len(r) <= 2 for _, rows in pages for r in rows)


def test_no_about_or_all_commands_buttons_and_rules_is_last():
    assert not [c for _, rows in _pages() for r in rows for _, c in r if c in ("nav:about", "nav:help", "rules:home", "help:home")]
    v = open(os.path.join(ROOT, "handlers", "views.py")).read()
    body = v[v.index("def menu_pages"):v.index("def first_command_page")]
    assert 'rows + [[("📜 Rules", "rules:home")]]' in body


def test_start_group_has_one_button_and_help_opens_the_menu():
    src = open(os.path.join(ROOT, "handlers", "views.py")).read()
    body = src[src.index("def welcome_group_kb"):src.index("def welcome_kb")]
    assert body.count("B(text=") == 1
    st = open(os.path.join(ROOT, "handlers", "start.py")).read()
    assert "views.main(db_user.first_name)" in st[st.index("async def help_cmd"):st.index("async def help_page")]


def test_every_hub_button_has_a_description():
    desc = None
    for n in ast.parse(open(os.path.join(ROOT, "keyboards", "menus.py")).read()).body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DESC":
            desc = ast.literal_eval(n.value)
    for _, rows in _pages():
        for row in rows:
            for _, cb in row:
                assert ("ella:app" if cb.startswith("ella:app") else cb) in desc, cb
