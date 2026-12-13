import re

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
    ]),
    ("🛡 Group & Admin", [
        [("👥 Group Tools", "nav:tools"), ("🛡 Moderation", "nav:modhelp")],
        [("👋 Welcome & Leave", "wl:page"), ("⚙️ Settings", "nav:settings")],
    ]),
]
PER_PAGE = 8


def build_menu(pages: list[tuple[str, list[list[tuple[str, str]]]]], page: int, home: bool = False) -> tuple[str, int, M]:
    """-> (page title, page number used, keyboard with ◀️ n/N ▶️) for any list of (title, rows) pages.
    home=True (DM): on the first page ◀️ goes back to the start card (callback nav:start)."""
    n = len(pages)
    page = min(max(0, int(page)), n - 1)
    title, rows = pages[page]
    out = [[B(text=t, callback_data=c) for t, c in r] for r in rows]
    arrows = []
    if page > 0:
        arrows.append(B(text="◀️", callback_data=f"nav:main:{page - 1}"))
    elif home:
        arrows.append(B(text="◀️", callback_data="nav:start"))
    elif n > 1:
        arrows.append(B(text="◀️", callback_data=f"nav:main:{n - 1}"))          # groups: no start card, so ◀️ on the first page wraps to the last
    arrows.append(B(text=f"{page + 1}/{n}", callback_data=f"nav:main:{page}"))
    if page + 1 < n:
        arrows.append(B(text="▶️", callback_data=f"nav:main:{page + 1}"))
    elif n > 1:
        arrows.append(B(text="▶️", callback_data="nav:main:0"))                  # ▶️ on the last page wraps to the first
    out.append(arrows)
    return title, page, kb(out)


def command_pages(titles: list[str]) -> list[tuple[str, list[list[tuple[str, str]]]]]:
    """The "📖 Commands" pages: one button per /help category (callback help:c<index>), PER_PAGE buttons per page."""
    chunks = [list(range(i, min(i + PER_PAGE, len(titles)))) for i in range(0, len(titles), PER_PAGE)]
    pages = []
    for k, idxs in enumerate(chunks, 1):
        btns = [(titles[i], f"help:c{i}") for i in idxs]
        name = lambda i: re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9]+$", "", titles[i])      # category title without its emoji
        pages.append((f"📖 Commands: {name(idxs[0])} – {name(idxs[-1])}", [btns[j:j + 2] for j in range(0, len(btns), 2)]))
    return pages


# One line per menu button (shown as text above the buttons - not extra buttons).
DESC = {
    "nav:profile": "your level, gear, pet, marriage and card", "nav:balance": "wallet, bank, daily/weekly rewards and work", "inv:0": "everything you own",
    "nav:shop": "powers, weapons, armour, shields, cosmetics and the player market", "nav:powers": "temporary boosts you activated", "nav:missions": "daily and weekly goals",
    "lb:rich:0": "richest / strongest players", "nav:combat": "kill, duel, protect, revive, bounties", "nav:realm": "dungeon, expeditions, heists, timers, achievements",
    "nav:pet": "hunt, adopt and raise a pet", "nav:clan": "make or join a clan", "nav:casino": "slots, spin, flip and luck games", "nav:arcade": "every game: word games, UNO, Ludo, Chess, riddles",
    "ella:app": "free HTML5 games app (Mini App)", "nav:academy": "school life: classes, clubs, exams, crushes", "nav:family": "marry, kids, relatives, family tree",
    "nav:fun": "actions with GIFs, horoscope, waifu, whisper and more", "nav:ai": "chat, voice replies and pictures with Ella", "nav:music": "play songs and radio in the voice chat",
    "nav:tools": "tag all, quotes, reports, fonts, whisper, weather, air, sun, time, wiki, read, QR, shortener, TTS, crypto, country, Pokémon, anime, books, recipes, quakes", "nav:modhelp": "every admin command: bans, locks, night mode, log channel, global actions", "wl:page": "welcome / leaving messages on or off",
    "nav:settings": "group settings and chat memory",
}


def describe(rows: list[list[tuple[str, str]]]) -> str:
    """The description lines for the buttons of one menu page (buttons without a known description are skipped)."""
    out = []
    for r in rows:
        for label, cb in r:
            key = "ella:app" if cb.startswith("ella:app") else cb
            if key in DESC:
                out.append(f"{label} — {DESC[key]}")
    return "\n".join(out)
