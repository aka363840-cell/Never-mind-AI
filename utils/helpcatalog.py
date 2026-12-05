"""Single source of truth for the bot's command descriptions.

Pure Python (no aiogram / database imports) so it is easy to test:
  * MENU      - the short, curated list shown in Telegram's "/" menu (DMs and groups, identical for everybody).
  * entries()  - EVERY public command (flat list, A-Z) - the raw material for /help.
  * CATEGORIES / sections() - /help groups those commands by topic (Economy, Combat, Family ...), one screen per category.
Owner / moderator commands (STAFF) are deliberately left out of both: they still work for the owner,
they are just never advertised to players.
"""
from __future__ import annotations

import html

from game import academy_rules as AR
from game.rules import R

# Commands for the owner / moderators. Never listed in the menu or in /help.
STAFF = frozenset({
    "admin", "stats", "backup", "backupdb", "restoredb", "give", "take", "setbalance", "resetdiamonds", "ban", "unban", "mute",
    "unmute", "userinfo", "logs", "maintenance", "broadcast", "syncusers", "emojiid", "seticon", "delicon", "aitest", "aivoice", "drop",
    "boss", "wordstats", "purgeadopted", "academyadvance", "academyreset", "selftest",
    "abuse", "giveaway", "gw", "gameban", "gameunban", "gamemute", "gameunmute", "botban", "botunban", "botmute", "botunmute",
    "gmute", "ungmute", "gmuted", "gban", "ungban", "gbanned", "ungmuteall", "ungbanall",
})

# The "/" menu: only the commands players use all the time (everything else is in /help).
MENU = (
    "start", "help", "rules", "profile", "bal", "daily", "weekly", "work", "crime", "rob", "pay", "deposit", "withdraw",
    "kill", "revenge", "revive", "duel", "protect", "bounty", "shop", "inventory", "hunt", "dungeon", "pet",
    "clan", "top", "missions", "arcade", "spin", "slots", "marry", "family", "houses", "collect", "cd",
    "fish", "academy", "achievements", "voices", "v",
)
# AI chat only works in groups, so /ask (and /settings) are listed in the group menu only
GROUP_MENU_EXTRA = ("ask", "tap", "crash", "afk", "waifu", "whisper", "tagall", "q", "play", "startplay", "playforce", "queue", "pause", "resume", "skip", "previous", "shuffle", "loop", "stopplay", "seek", "radio", "effects", "lyrics", "autoplay", "settings")

# name -> description ("{name}" / "{emoji}" are replaced with the bot's name / emoji)
DESC_LIST: list[tuple[str, str]] = [
    ('play', '🎵 Play a song or add it to the music queue'),
    ('startplay', '▶️ Start playing a song or YouTube/streaming link'),
    ('playforce', '🔊 Force play a song immediately, overriding the current playback and queue'),
    ('queue', '📜 View the current music queue'),
    ('pause', '⏸️ Pause the currently playing song'),
    ('resume', '▶️ Resume paused music'),
    ('skip', '⏭️ Skip the current song'),
    ('previous', '⏮️ Play the previously played song'),
    ('shuffle', '🔀 Shuffle upcoming songs in the queue'),
    ('loop', '🔁 Toggle repeat mode'),
    ('stopplay', '⏹️ Stop playback and clear the queue'),
    ('seek', '⏩ Seek forward or backward to a specific timestamp'),
    ('radio', '📻 Play a live radio station in the voice chat'),
    ('effects', '🎚 Add a sound effect to the music (bass boost, nightcore, 8D, slowed...)'),
    ('autoplay', '🔁 Auto-play similar songs when the queue ends (on/off)'),
    ('lyrics', '📝 Show the lyrics of the song that is playing'),
    ('meaning', '📖 Dictionary: meaning of a word or expression - /meaning <word>'),
    ('tr', '🌐 Translate: reply to a message with /tr <language> (hindi, odia, en…) or /tr <language> <text>'),
    ('kang', '🖼 Reply to a sticker or picture: add it to your own sticker pack (/kang 😍 sets the emoji; pack changes automatically when full)'),
    ('newpack', '🖼 Start a new sticker pack with the next /kang - /newpack <title>'),
    ('mypacks', '🖼 Your sticker packs (open / add)'),
    ('unkang', '🗑 Reply to one of your stickers: remove it from your pack'),
    ('dl', '📥 Download a public video or photo from Instagram, YouTube, Facebook, Pinterest, TikTok or X - /dl <link>, or just paste the link in a group (5 per person per day)'),
    ('convert', '💱 Currency converter - /convert 1 USD INR'),
    ('filter', '💬 Admins: auto-reply to a keyword - /filter hello Hi! · or reply to a message/sticker/gif/file with /filter <keyword> · %%% separates random replies · "quotes" for phrases'),
    ('filters', '📋 List the active filters of this chat'),
    ('stop', '🛑 Admins: stop a filter - /stop <keyword>'),
    ('stopall', '🧹 Group owner: remove every filter of this chat'),
    ('start', '{emoji} Open the {name} menu'),
    ('sex', '💞 Ask someone for a cosy night in (they accept or reject); sometimes a cute baby appears (just for fun, not part of /family) 👶'),
    ('whisper', '🤫 Private message in a group: type @bot <username/userid> <text> - only that person can read it · or @bot ella <text>: whisper to me, I whisper back'),
    ('tagall', '🔔 Admins: mention everyone I know here - /tagall <text> or @all <text> (reply to a message works too)'),
    ('etagall', '🎭 Admins: same, but with random emojis instead of names - /etagall <text> or @eall <text>'),
    ('welcomemsg', '👋 Admins: turn the welcome message on/off - /welcomemsg on · /welcomemsg off'),
    ('leavemsg', '🚪 Admins: turn the leaving message on/off - /leavemsg on · /leavemsg off'),
    ('cancel', '🛑 Admins: stop a running /tagall'),
    ('members', '👥 Admins: what I know about this group + /members scan to find everyone'),
    ('q', '💬 Quote sticker (QuotLy-style): reply with /q · /q 3 · /q red|#cbafff|random · /q r (reply context) · /q m (media) · /q c (crop) · /q p (PNG) · /q i (photo) · /q s1.5 (scale)'),
    ('qcolor', '🎨 Save your default quote background colour: /qcolor red · /qcolor #cbafff · /qcolor random · /qcolor reset'),
    ('new', '🔎 WordSeek word game: /new (5 letters) · /new4 · /new5 · /new6 - then just type words (🟩🟨🟥), first to find it wins'),
]