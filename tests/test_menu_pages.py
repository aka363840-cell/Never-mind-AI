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


def test_dm_start_card_and_group_start_is_silent():
    v = open(os.path.join(ROOT, "handlers", "views.py")).read()
    body = v[v.index("def welcome("):v.index("async def about()")]
    assert "Welcome, {mention} !!" in body and "Beyond the ordinary." in body and "Open the menu and explore !!" in body
    assert 'text="🎮 Open menu", callback_data="nav:main"' in body and 'text="👑 SexyOwner !!"' in body       # emojis inside the buttons
    assert "Add me to your group\"" not in body and "url=brand.link" not in body          # no add-to-group button any more
    st = open(os.path.join(ROOT, "handlers", "start.py")).read()
    assert '@router.message(Command("start", "menu"), F.chat.type == "private")' in st      # /start does nothing in groups
    assert "START_STICKER" not in st and "m.react" not in st and "ReactionTypeEmoji(" not in st    # no reaction on the start message
    flash = st[st.index("async def _flash"):st.index("async def _send_start")]
    assert 'm.answer("⚡")' in flash and "asyncio.sleep(1.5)" in flash and "sent.delete()" in flash   # ⚡ for 1.5 s, then it vanishes
    assert st.index("await _flash(m)") < st.index("await _send_start(m, bot, db_user)")             # flash first, then the video card
    assert "message_effect_id" in st and 'effect_for(m, "❤️")' in st                                 # ❤️ effect on the video message
    assert "views.main(db_user.first_name)" in st[st.index("async def help_cmd"):st.index("async def help_page")]


def test_start_is_not_in_the_group_slash_menu_but_is_in_the_dm_menu():
    from utils import helpcatalog as H
    assert "start" in {c for c, _ in H.menu("Bot", "*", False)} and "start" not in {c for c, _ in H.menu("Bot", "*", True)}


def test_every_hub_button_has_a_description():
    desc = None
    for n in ast.parse(open(os.path.join(ROOT, "keyboards", "menus.py")).read()).body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DESC":
            desc = ast.literal_eval(n.value)
    for _, rows in _pages():
        for row in rows:
            for _, cb in row:
                assert ("ella:app" if cb.startswith("ella:app") else cb) in desc, cb


def test_menu_first_page_has_a_back_to_the_start_card_in_dm():
    import importlib.util, sys, types
    class Btn:
        def __init__(self, text, callback_data=None, **kw): self.text, self.callback_data = text, callback_data
    class Markup:
        def __init__(self, inline_keyboard): self.inline_keyboard = inline_keyboard
    ai, tp = types.ModuleType("aiogram"), types.ModuleType("aiogram.types")
    tp.InlineKeyboardButton, tp.InlineKeyboardMarkup = Btn, Markup
    saved = {k: sys.modules.get(k) for k in ("aiogram", "aiogram.types")}
    sys.modules.update({"aiogram": ai, "aiogram.types": tp})
    try:                                                    # aiogram is not needed for this check: load keyboards/menus.py with stubs
        spec = importlib.util.spec_from_file_location("menus_t", os.path.join(ROOT, "keyboards", "menus.py"))
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    finally:
        for k, v in saved.items():
            sys.modules.pop(k, None) if v is None else sys.modules.__setitem__(k, v)
    build_menu = mod.build_menu
    pages = [("a", [[("x", "nav:x")]]), ("b", [[("y", "nav:y")]]), ("c", [[("z", "nav:z")]])]
    def arrows(page, home):
        return [(b.text, b.callback_data) for b in build_menu(pages, page, home)[2].inline_keyboard[-1]]
    assert arrows(0, True) == [("◀️", "nav:start"), ("1/3", "nav:main:0"), ("▶️", "nav:main:1")]
    assert arrows(0, False) == [("◀️", "nav:main:2"), ("1/3", "nav:main:0"), ("▶️", "nav:main:1")]   # groups: ◀️ wraps to the last page
    assert arrows(1, True)[0] == ("◀️", "nav:main:0") and arrows(2, True)[-1] == ("▶️", "nav:main:0")
    st = open(os.path.join(ROOT, "handlers", "start.py")).read()
    assert 'part[1] == "start" and private' in st


def test_menu_page_header_is_just_the_title_and_commands_pages_are_named():
    v = open(os.path.join(ROOT, "handlers", "views.py")).read()
    body = v[v.index("async def main("):v.index("def command_guide(")]
    assert r'f"<b>{title}</b>  <i>({pg + 1}/{len(pages)})</i>\n\n"' in body and "Hey <b>" not in body and "brand.line()" not in body
    assert "esc(desc)" in body and "Pick an option below" in body                                  # descriptions stay
    m = open(os.path.join(ROOT, "keyboards", "menus.py")).read()
    assert 'Commands: {name(idxs[0])} – {name(idxs[-1])}' in m
