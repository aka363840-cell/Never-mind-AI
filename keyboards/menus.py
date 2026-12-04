from aiogram.types import InlineKeyboardButton as B, InlineKeyboardMarkup as M


def kb(rows: list[list[B]]) -> M:
    return M(inline_keyboard=rows)


def back(target: str = "main") -> list[B]:
    return [B(text="⬅️ Menu" if target == "main" else "⬅️ Back", callback_data=f"nav:{target}")]


# The big menu: one page per theme, same look everywhere (2 buttons per row). (label, callback_data); "help:k:<Word>" opens that /help category.
MENU_PAGES: list[tuple[str, list[list[tuple[str, str]]]]] = [
    ("👤 You & Money", [
        [("👤 Profile", "nav:profile"), ("💎 Balance & Bank", "nav:balance")],
        [("🎒 Inventory", "inv:0"), ("🛒 Shop", "nav:shop")],
        [("⚡ Powers", "nav:powers"), ("🎯 Missions", "nav:missions")],
        [("🏆 Rankings", "lb:rich:0"), ("🌟 Season & Rep", "help:k:Progress")],
    ]),
    ("⚔️ Action & Adventure", [
        [("⚔️ Combat & PvP", "nav:combat"), ("🗺 Realm", "nav:realm")],
        [("🐾 Pets & Hunt", "nav:pet"), ("🏰 Clan", "nav:clan")],
        [("🎰 Casino", "nav:casino"), ("🕹 Games", "nav:arcade")],
        [("🎮 Ella Gaming", "ella:app:m"), ("🎓 Academy Life", "nav:academy")],
    ]),
    ("💞 Social & Fun", [
        [("👨‍👩‍👧‍👦 Love & Family", "nav:family"), ("🎉 Fun & Social", "nav:fun")],
        [("🤖 AI Chat", "nav:ai"), ("🎵 Music", "nav:music")],
        [("🧰 Tools", "help:k:Tools"), ("🛍 Market", "help:k:Shop")],
        [("🎂 Birthdays & Wishes", "help:k:Social"), ("🖼 Stickers & Filters", "help:k:Tools")],
    ]),
    ("🛡 Groups & Admins", [
        [("👥 Group Tools", "nav:tools"), ("🛡 Moderation", "nav:modhelp")],
        [("👋 Welcome & Leave", "wl:page"), ("⚙️ Settings", "nav:settings")],
    ]),
    ("📖 Help & Info", [
        [("📖 Every command", "help:home"), ("📜 Rules", "rules:home")],
        [("ℹ️ About", "nav:about")],
    ]),
]


def main_menu(page: int = 0, extra: list[list[B]] | None = None) -> tuple[str, M]:
    """-> (page title, keyboard) of the big menu, with ◀️ ▶️ arrows. `extra` rows are appended to the last page only."""
    n = len(MENU_PAGES)
    page = min(max(0, int(page)), n - 1)
    title, rows = MENU_PAGES[page]
    out = [[B(text=t, callback_data=c) for t, c in r] for r in rows]
    if extra and page == n - 1:
        out += extra
    arrows = []
    if page > 0:
        arrows.append(B(text="◀️", callback_data=f"nav:main:{page - 1}"))
    arrows.append(B(text=f"{page + 1}/{n}", callback_data=f"nav:main:{page}"))
    if page + 1 < n:
        arrows.append(B(text="▶️", callback_data=f"nav:main:{page + 1}"))
    out.append(arrows)
    return title, kb(out)
