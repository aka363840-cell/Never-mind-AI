from aiogram.types import InlineKeyboardButton as B, InlineKeyboardMarkup as M


def kb(rows: list[list[B]]) -> M:
    return M(inline_keyboard=rows)


def back(target: str = "main") -> list[B]:
    return [B(text="⬅️ Menu" if target == "main" else "⬅️ Back", callback_data=f"nav:{target}")]


# The big menu: one page per theme, same look everywhere (2 buttons per row). (label, callback_data).
# After these hub pages come the "📖 Commands" pages (one button per /help category, built in handlers/views.py).
MENU_PAGES: list[tuple[str, list[list[tuple[str, str]]]]] = [
    ("👤 You & Money", [
        [("👤 Profile", "nav:profile"), ("💎 Balance & Bank", "nav:balance")],
        [("🎒 Inventory", "inv:0"), ("🛒 Shop", "nav:shop")],
        [("⚡ Powers", "nav:powers"), ("🎯 Missions", "nav:missions")],
        [("🏆 Rankings", "lb:rich:0")],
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
        [("👥 Group Tools", "nav:tools"), ("🛡 Moderation", "nav:modhelp")],
        [("👋 Welcome & Leave", "wl:page"), ("⚙️ Settings", "nav:settings")],
    ]),
    ("ℹ️ Info", [
        [("📜 Rules", "rules:home"), ("ℹ️ About", "nav:about")],
        [("📖 All commands", "nav:help")],
    ]),
]
PER_PAGE = 8


def build_menu(pages: list[tuple[str, list[list[tuple[str, str]]]]], page: int) -> tuple[str, int, M]:
    """-> (page title, page number used, keyboard with ◀️ n/N ▶️) for any list of (title, rows) pages."""
    n = len(pages)
    page = min(max(0, int(page)), n - 1)
    title, rows = pages[page]
    out = [[B(text=t, callback_data=c) for t, c in r] for r in rows]
    arrows = []
    if page > 0:
        arrows.append(B(text="◀️", callback_data=f"nav:main:{page - 1}"))
    arrows.append(B(text=f"{page + 1}/{n}", callback_data=f"nav:main:{page}"))
    if page + 1 < n:
        arrows.append(B(text="▶️", callback_data=f"nav:main:{page + 1}"))
    out.append(arrows)
    return title, page, kb(out)


def command_pages(titles: list[str]) -> list[tuple[str, list[list[tuple[str, str]]]]]:
    """The "📖 Commands" pages: one button per /help category (callback help:c<index>), PER_PAGE buttons per page."""
    chunks = [list(range(i, min(i + PER_PAGE, len(titles)))) for i in range(0, len(titles), PER_PAGE)]
    pages = []
    for k, idxs in enumerate(chunks, 1):
        btns = [(titles[i], f"help:c{i}") for i in idxs]
        pages.append((f"📖 Commands ({k}/{len(chunks)})", [btns[j:j + 2] for j in range(0, len(btns), 2)]))
    return pages
