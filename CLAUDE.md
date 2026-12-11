# Project rules (owner's standing instructions)

- **Nobody may miss a feature.** Every new command or feature must be reachable from BOTH `/help` and `/start`:
  - `/help`: add it to `DESC_LIST` (+ `ALIASES`) and a `CATEGORIES` entry in `utils/helpcatalog.py`. `tests/test_help_catalog.py` fails if a public command is missing.
  - `/start`: it must be reachable by buttons - a page/card in the matching hub (Games hub in `handlers/arcade.py`, Group Tools, Fun & Social, ...) and the page's "📖 All … commands" button (`PAGE_HELP` in `handlers/start.py`).
    - *Update 2026-12-04 (owner):* pages show only their own content + ⬅️ Back (no "All … commands" buttons). A feature must be listed in the big menu (`MENU_PAGES` in `keyboards/menus.py`) or in a `/help` category; the menu's last page links every `/help` category. (Group `/start` was removed on 2026-12-11, see below.)
- *Update 2026-12-11 (owner):* the DM `/start` is ONE message: the intro video with the welcome caption and two buttons (Open menu = the same big menu /help shows, and the owner). After /start a ⚡ shows for 1.5 s (then it is deleted and the video card follows); no reaction on the /start message; the first menu page has ◀️ back to the start card. `/start` does nothing in groups (use `/help`); it is not in the group "/" menu. In a DM every command except /start /menu /help /about /rules does nothing (`middlewares/dmgate.py`, owner exempt); buttons still open pages.
- All games live together under **Games** (help category "🕹 Games" and the 🕹 Games hub); only one game can run per chat (`services/wordgames.running/busy`).
- New game commands stay OUT of Telegram's "/" menu (`MENU` in `utils/helpcatalog.py`) unless the owner asks.
- Menus/pages edit the same message in place (no separate new message).
- Keep replies short; don't change things that were not asked; say plainly when something is not tested live.
- *Update 2026-12-11 (owner):* the Academy sends NO automatic private messages (enrol/daily reminders, recaps, report cards, exam results, duel/crush/club notices): everything is announced in the group chats. `ACADEMY_DMS=1` (game/academy_rules.py `academy_dms_on`) brings them back. Replies to a user's own command/button (e.g. the enrolment opened from a group button) are unchanged.
