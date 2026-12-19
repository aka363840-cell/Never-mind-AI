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
import re

from game import academy_rules as AR
from game.rules import R

# Commands for the owner / moderators. Never listed in the menu or in /help.
STAFF = frozenset({
    "admin", "stats", "backup", "backupdb", "restoredb", "give", "take", "setbalance", "resetdiamonds", "ban", "unban", "mute",
    "unmute", "userinfo", "logs", "maintenance", "broadcast", "pinbroadcast", "pinall", "sendto", "syncusers", "emojiid", "seticon", "delicon", "aitest", "livetest", "aivoice", "drop",
    "boss", "wordstats", "purgeadopted", "academyadvance", "academyreset", "selftest",
    "abuse", "giveaway", "gw", "gameban", "gameunban", "gamemute", "gameunmute", "botban", "botunban", "botmute", "botunmute",
    "gmute", "ungmute", "gmuted", "gban", "ungban", "gbanned", "ungmuteall", "ungbanall",
})

# The "/" menu: only the commands players use all the time (everything else is in /help).
MENU = (
    "start", "help", "rules", "profile", "bal", "daily", "weekly", "work", "crime", "rob", "pay", "deposit", "withdraw",
    "kill", "revenge", "revive", "duel", "protect", "bounty", "shop", "inventory", "hunt", "dungeon", "pet",
    "top", "missions", "arcade", "spin", "slots", "marry", "family", "houses", "collect", "cd",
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
    ('solve', '🧮 Maths solver with every step: /solve integrate sin(x)^2 dx · /solve sin(2x)=cos(x) (or reply to a problem)'),
    ('tr', '🌐 Translate: reply to a message with /tr <language> (hindi, odia, en…) or /tr <language> <text>'),
    ('kang', '🖼 Reply to a sticker or picture: add it to your own sticker pack (/kang 😍 sets the emoji; pack changes automatically when full)'),
    ('sticker', '🖼 Reply to a photo: turn it into a 512×512 sticker - /sticker'),
    ('gif', '🎞 Reply to a short video or GIF: convert it into a looping GIF - /gif'),
    ('clonepack', '🖼 Reply to any sticker: copy its WHOLE pack into a new pack that is yours - /clonepack'),
    ('newpack', '🖼 Start a new sticker pack with the next /kang - /newpack <title>'),
    ('mypacks', '🖼 Your sticker packs (open / add)'),
    ('unkang', '🗑 Reply to one of your stickers: remove it from your pack'),
    ('dl', '📥 Download a public video or photo from Instagram, YouTube, Facebook, Pinterest, TikTok or X - /dl <link>, or just paste the link in a group'),
    ('convert', '💱 Converter for money and units - /convert 1 USD INR · /convert 10 km mi · /convert 100 f c · /convert 5 kg lb'),
    ('pdf', '📄 Reply to a photo (or an album) with /pdf: get it as one PDF'),
    ('resize', '🗜 Reply to a photo with /resize 1280: smaller picture (1280 = longest side in pixels)'),
    ('ip', '🌐 Where an IP or website is hosted - /ip 8.8.8.8'),
    ('domain', '🌍 When a domain was registered / expires - /domain example.com'),
    ('pincode', '📮 India PIN code details - /pincode 110001'),
    ('ifsc', '🏦 Bank branch from an IFSC code - /ifsc SBIN0000691'),
    ('holidays', '🎉 Next public holidays - /holidays or /holidays US'),
    ('color', '🎨 Colour swatch + RGB/HSL from a hex code - /color #ff5733'),
    ('tv', '📺 TV show info - /tv Breaking Bad'),
    ('cocktail', '🍹 Cocktail recipe - /cocktail margarita'),
    ('iss', '🛰 Where the space station is right now'),
    ('synonym', '📚 Similar and opposite words - /synonym happy'),
    ('hash', '🔐 MD5 / SHA-1 / SHA-256 of a text - /hash hello'),
    ('b64', '🔤 Base64 encode or decode - /b64 encode hello'),
    ('urban', '📖 Slang meaning from Urban Dictionary - /urban rizz'),
    ('meme', '😂 A random meme'),
    ('song', '🎵 Song info + 30-second preview - /song kesariya'),
    ('github', '🐙 GitHub user or repo info - /github torvalds/linux'),
    ('name', '🔮 Guess age, gender, country from a first name (for fun)'),
    ('thumb', '🖼 YouTube thumbnail in full size - /thumb <link>'),
    ('ss', '📸 Screenshot of a web page - /ss example.com'),
    ('runcode', '▶️ Run code live - /runcode python print(2+2) · or reply to code with /runcode python'),
    ('search', '🔎 Live web search with links - /search who won the match today'),
    ('imagine', '🎨 Free AI picture from your words - /imagine a cat astronaut on the moon'),
    ('barcode', '▮▯▮ Barcode picture from text or a number - /barcode 12345'),
    ('uv', '🕶 Today\'s UV index and sun advice for a city - /uv Mumbai'),
    ('news', '📰 Latest news with short summaries - /news <topic>'),
    ('onthisday', '📅 Verified historical events for today (Wikimedia) - /onthisday'),
    ('drug', '💊 FDA label: active ingredients, purpose and warnings - /drug <medicine>'),
    ('weather', '🌦 Current weather for a city (temperature + wind) - /weather <city>'),
    ('wiki', '📚 Full Wikipedia article - /wiki <topic>'),
    ('read', '📄 Read a web page as clean text - /read <url> (split into chunks)'),
    ('qr', '🔳 QR code image - /qr <text or link>'),
    ('short', '🔗 Shorten a long URL - /short <url>'),
    ('tts', '🔊 Text to speech audio (English) - /tts <text>'),
    ('air', '🌬 Air quality for a city - /air <city>'),
    ('sun', '🌅 Sunrise and sunset for a city - /sun <city>'),
    ('time', '🕒 Local time in a city - /time <city>'),
    ('crypto', '🪙 Crypto price - /crypto <coin>'),
    ('country', '🌍 Country info - /country <name>'),
    ('pokemon', '⚡ Pokémon info - /pokemon <name>'),
    ('anime', '🎬 Anime info - /anime <title>'),
    ('book', '📚 Book search - /book <title>'),
    ('recipe', '🍽 Recipe search - /recipe <dish>'),
    ('earthquake', '🌍 Latest earthquakes (past 24h)'),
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
    ('q', '💬 Quote sticker (QuotLy-style): reply with /q · /q 3 · /q red|#cbafff|random · /q nr (hide the reply) · /q nm (no picture) · /q c (crop) · /q p (PNG) · /q i (photo) · /q s1.5 (scale)'),
    ('qcolor', '🎨 Save your default quote background colour: /qcolor red · /qcolor #cbafff · /qcolor random · /qcolor reset'),
    ('cal', '🧮 Calculator (no AI): /cal 2+2 · /cal (5*3)^2 · /cal sqrt(16) · funcs: sqrt sin cos tan log ln abs floor ceil fact · pi e · in groups just type 2+2'),
    ('new', '🔎 WordSeek word game: /new (5 letters) · /new4 · /new5 · /new6 - then just type words (🟩🟨🟥), first to find it wins'),
    ('endgame', '🛑 End the running game (own name so other bots\' /end is not affected; also /endseek /endwordly /endhack /endjumble /endchain /endcharades /endtap /endcrash): WordSeek (group admins) · Wordly (starter or admins) · Hack (host only) · Jumble (starter or admins) · Word Chain (lobby starter or admins) · Charades (host or admins) · Fastest Tap / Crash Count (host or admins)'),
    ('wordchain', '⛓ Word Chain (groups): classic mode - say a word starting with the last letter of the previous word, slow or stuck = eliminated, last one standing wins. Words get longer and the clock shorter! /wc opens the lobby'),
    ('starthard', '🔥 Word Chain HARD mode: starts at 5+ letters, a new level every round and a much shorter clock'),
    ('startchosenfirstletter', '🔤 Word Chain: every word of the game must start with ONE letter - random, or pick it yourself: /startcfl k'),
    ('startbannedletters', '🚫 Word Chain: a few letters are banned - no word may contain them'),
    ('startrequiredletter', '📌 Word Chain: every turn has a required letter that the word must contain'),
    ('startelimination', '💀 Word Chain ELIMINATION: everybody plays each round, a word scores its length, the lowest score of the round is out'),
    ('wcstatus', '📋 Word Chain: whose turn it is, who is still alive, the last words'),
    ('wcmodes', '🎛 Word Chain: every game mode and the command that starts it'),
    ('wchelp', '❓ Word Chain: how to play + every Word Chain command'),
    ('wcstats', '📊 Your Word Chain stats (games, wins, words, longest word): /wcstats [global|group] [today|week|month|all] - reply to see someone else\'s'),
    ('wclb', '🏆 Word Chain leaderboard: /wclb [global|group] [today|week|month|all]'),
    ('join', '➕ Join the open Word Chain lobby (or tap the Join button)'),
    ('flee', '🚪 Leave the Word Chain lobby - or give up the running game'),
    ('forcejoin', '➕ Word Chain: add the person you reply to into the lobby (lobby starter or group admins)'),
    ('charades', '🎭 Charades (groups): /charades or /describe - the host gets a secret word in DM and describes it with emojis, clues or text; everyone else guesses by typing. After each round a button lets anyone become the next host'),
    ('uno', '🃏 UNO (2-6 players): open a table, invite friends by link or code, house rules (7-0, jump-in, UNO call, score matches), add computer players - in a group /uno posts a live join card'),
    ('ludo', '🎲 Ludo (2-4 players): open a table, invite friends, team mode, dice roll, add computer players - in a group /ludo posts a live join card'),
    ('chess', '♟ Chess (2 players): full rules, clocks (1-10 min), draw offers, takebacks, move list, play the computer - in a group /chess posts a live join card'),
    ('forcestart', '▶️ Start the Word Chain game now (lobby starter or group admins, min 2 players)'),
    ('extend', '⏱ Word Chain: give the lobby more time - /extend [seconds] (lobby starter or group admins, 5 minutes in total at most)'),
    ('forceskip', '⏭ Word Chain: knock out the player whose turn it is (game starter or group admins)'),
    ('wlb', '🏆 WordSeek leaderboard: /wlb [global|group] [today|week|month|all]'),
    ('myscore', '📊 Your WordSeek score (reply to see someone else\'s)'),
    ('wordhelp', '❓ WordSeek rules and commands'),
    ('jumble', '🐙 Word jumble: a multiplayer word unscramble game with rounds, difficulties, themes, rewards and optional bets! /jumble or /jum, then pick the settings and unscramble the words in the chat'),
    ('jlb', '🏆 Jumble leaderboard: /jlb [global|group] [today|week|month|all] · /jlb solo (best solo games from private chat)'),
    ('jstats', '📊 Your Jumble stats and daily streak (reply to see someone else\'s)'),
    ('jskip', '⏭ Vote to skip the current Jumble word'),
    ('wordly', '🔠 Word scramble: use the given 8 letters to make as many words as you can! /wordly or /wl, then type words in the chat'),
    ('hack3', '🔐 Password hacking, 3-digit code: each guess gives hacks (right position) and glitches (wrong position). Turn-based with betting: /hack3 <amount> (in a private chat: free practice, no amount needed)'),
    ('hack4', '🔐 Password hacking, 4-digit code: /hack4 <amount>'),
    ('hack5', '🔐 Password hacking, 5-digit code: /hack5 <amount>'),
    ('hack6', '🔐 Password hacking, 6-digit code: /hack6 <amount>'),
    ('joinhack', '🔐 Join an open Hack lobby (same bet as the host)'),
    ('hackdaily', '📅 Daily Hack: ONE secret code, the same for everybody each day - play it in a private chat with me, 10 tries, earn 💎 (+streak). /hackdaily stop pauses'),
    ('hstats', '📊 Your Hack rank (Script Kiddie → Elite Hacker), wins, win rate, fastest crack and daily streak (reply to see someone else\'s)'),
    ('hlb', '🏆 Hack leaderboard: /hlb (all-time wins) · /hlb daily (today\'s fastest daily codes)'),
    ('afk', '😴 Go away: /afk [reason] - I tell people who tag you, and welcome you back when you write'),
    ('waifu', '🌸 Your Waifu of the Day: a random member of this group, the same one for 24h in every group (not family)'),
    ('help', '📖 Command guide'),
    ('report', '🚩 Report a message to the admins (reply with /report [reason] or @admin)'),
    ('font', '🔤 48 fancy text styles for your text (bold, script, fraktur, bubbles, upside down, underline...) - /font your text, or reply to a message'),
    ('stext', '🎨 Write text on a sticker (reply: /stext <text> [black|white] [top|middle|bottom])'),
    ('rules', '📜 Rules: kill, rob, protection, money… with the exact numbers'),
    ('about', 'ℹ️ About this bot'),
    ('info', '🔎 Who is this? Reply / tag / @username / id (nothing = you): id, name, username, role in the chat and bot profile'),
    ('profile', '👤 Your profile & stats'),
    ('card', '🪪 Your profile card (image, shareable)'),
    ('bal', '💎 Wallet & bank'),
    ('daily', '🎁 Claim daily reward'),
    ('weekly', '📅 Claim weekly reward'),
    ('work', '💼 Work for diamonds'),
    ('crime', '🕶 Risky crime for diamonds'),
    ('rob', '🥷 Rob a player: /rob <amount> (reply/@user)'),
    ('pay', '💸 Send diamonds (@user amount)'),
    ('deposit', f'🏦 Bank diamonds (max {R.bank_max_pct:.0%} of your total)'),
    ('withdraw', '🏧 Take diamonds from the bank'),
    ('kill', f'⚔️ Kill a player & take {R.kill_reward_pct:.0%} of their wallet'),
    ('revenge', '😈 Hit back at your attacker'),
    ('revive', '✨ Pay diamonds to come back to life'),
    ('duel', '🤺 Duel for diamonds (@user wager)'),
    ('protect', '🛡 Buy protection (e.g. /protect 2h)'),
    ('bounty', '🎯 Put a bounty / see most wanted'),
    ('shop', '🛒 Open the shop'),
    ('powers', '⚡ Powers'),
    ('activate', '🔥 Activate your equipped power'),
    ('inventory', '🎒 Your inventory'),
    ('buy', '🛍 Buy an item'),
    ('sell', '💱 Sell an item'),
    ('market', '🏪 Player market (see listings)'),
    ('mlist', '🏷 List an item on the market'),
    ('mbuy', '🛍 Buy a market listing'),
    ('mcancel', '↩️ Take back your listing'),
    ('equip', '🧿 Equip a power'),
    ('upgrade', '⬆️ Upgrade a power'),
    ('use', '🧪 Use an item'),
    ('hunt', '🏹 Hunt for loot, eggs & XP'),
    ('pet', '🐾 Your pet (adopt/feed/name)'),
    ('spin', '🎡 Free lucky wheel'),
    ('slots', '🎰 Play slots (bet)'),
    ('flip', '🪙 Heads or tails (bet diamonds)'),
    ('top', '🏆 Leaderboards'),
    ('growdick', '🍆 Once every 24 h your dick randomly grows or shrinks (cm)'),
    ('pvp', '⚔️ Dick fight in a group: /pvp <cm> - anyone (or the person you reply to) can accept, a random winner takes the cm'),
    ('dicktop', '🍆 Dick leaderboard: this group first, button for overall - names are clickable'),
    ('missions', '📜 Missions & achievements'),
    ('birthday', '🎂 Set your birthday (gift + wishes every year)'),
    ('birthdays', '🎂 Everyone\'s birthdays (button: this group only)'),
    ('wish', '🎁 Wish someone a happy birthday (reply)'),
    ('season', '🏆 Weekly & monthly Top Earners prizes'),
    ('ask', '{emoji} Ask {name} anything (groups only)'),
    ('voices', '🎙 Choose my voice - buttons appear, only you can press them'),
    ('vtext', '📝 Reply to a voice message with /vtext: I write out what was said (10 per hour, groups only)'),
    ('v', '🎙 /v <message> (or reply to a message with /v): I answer with a voice message - pick the voice with /voices (10 voice messages per hour)'),
    ('hug', '🤗 Hug someone (reply/@user)'),
    ('slap', '👋 Slap someone with a fish'),
    ('fish', '🎣 Go fishing for diamonds'),
    ('mine', '⛏ Mine for diamonds'),
    ('trivia', '🧠 Answer a quiz, win diamonds'),
    ('marry', '💍 Propose to someone (reply)'),
    ('marriage', '💞 Your marriage'),
    ('couple', '💞 Couple of the day of this group (a new pair every 24 h) - with a poster'),
    ('divorce', '💔 End your marriage'),
    ('engage', '💍 Get engaged (reply/@user) · /engage break'),
    ('wedding', '💒 Plan your wedding: venue, card & gift'),
    ('anniversary', '🎂 Days together, milestones & yearly bonus'),
    ('sendgift', '🎁 Gift shop: flowers, chocolate, teddy, cake (partner/family)'),
    ('loveletter', '💌 Send a styled love letter (max 300 chars)'),
    ('honeymoon', '🏝 6-hour honeymoon trip after your wedding'),
    ('couplequest', '💞 Two shared daily tasks for you and your partner'),
    ('lovestreak', '🔥 Daily check-in streak with rewards at 7/30/100 days'),
    ('date', '💑 Go on a date (grow love)'),
    ('gift', '🎁 Gift your partner'),
    ('baby', '👶 Have a baby'),
    ('adopt', '🧸 Adopt someone (reply)'),
    ('family', '👨\u200d👩\u200d👧\u200d👦 Your family tree'),
    ('familytree', '🌳 Family tree picture (family only)'),
    ('addfamily', '🌳 Add a relative (reply + role)'),
    ('roles', '📜 All family roles'),
    ('unfamily', '💔 Remove a relative'),
    ('gender', '⚧ Set your gender (family labels)'),
    ('father', '👨 Make them your Father (reply)'),
    ('mother', '👩 Make them your Mother (reply)'),
    ('brother', '🧑 Make them your Brother (reply)'),
    ('sister', '👧 Make them your Sister (reply)'),
    ('familybonus', '💰 Daily family bonus'),
    ('houses', '🏠 Buy or sell property (earns daily rent)'),
    ('collect', '💰 Collect your house rent (every 24h)'),
    ('kiss', '😘 Kiss someone'),
    ('actions', '🎭 All fun actions'),
    ('compliment', '💖 Compliment someone'),
    ('choose', '🎯 Let me choose (a | b | c)'),
    ('ship', '💘 Love calculator'),
    ('roll', '🎲 Roll dice (e.g. 2d6)'),
    ('8ball', '🎱 Ask the magic 8-ball'),
    ('truth', '🫢 Random truth question'),
    ('dare', '😈 Random dare'),
    ('joke', '😂 Tell me a joke'),
    ('dungeon', '🗝 Dive into the 5-floor dungeon'),
    ('expedition', '🧭 Send your pet exploring'),
    ('heist', '🎭 Pull a group heist (groups)'),
    ('cd', '⏱ All your cooldowns at a glance'),
    ('arcade', '🕹 Arcade & social hub (all new games)'),
    ('app', '🎮 Open Ella Gaming - free ad-free HTML5 games in a Mini App (separate from the bot)'),
    ('scratch', '🎟 Scratch card (win up to 3,000)'),
    ('ttt', '⭕ Tic-tac-toe with a friend'),
    ('achievements', '🏅 Badges & progress'),
    ('clear', '🧹 Make {name} forget our chat'),
    ('rps', '✊ Rock-paper-scissors vs me - reply to someone (or /rps @name, /rps open) to duel a player, both pick in secret'),
    ('hangman', '🔤 Play hangman'),
    ('numdrop', '🎯 Number Drop: I pick a secret number (100-999), everyone guesses with /g <number>, first to find it wins 💎'),
    ('g', '🎯 Guess in the running Number Drop, e.g. /g 250'),
    ('tap', '⚡ Fastest Tap: /tap <amount> opens a group lobby (min. 2 players), best of 3 - tap the green button first. /tap free = practice'),
    ('jointap', '⚡ Join the open Fastest Tap lobby in this group'),
    ('taptop', '🏆 Fastest Tap leaderboard (match wins)'),
    ('crash', '💥 Crash Count: /crash <amount> opens a group lobby (min. 2 players), best of 3 - first to type the right number wins. /crash free = practice'),
    ('joincrash', '💥 Join the open Crash Count lobby in this group'),
    ('crashtop', '🏆 Crash Count leaderboard (match wins)'),
    ('wyr', '🤔 Would you rather…?'),
    ('riddle', '🧩 Solve a riddle'),
    ('fact', '💡 Random fun fact'),
    ('horoscope', '🔮 Your horoscope'),
    ('fortune', '🥠 Fortune cookie'),
    ('rep', '🌟 Reputation: reply with + · +1 · thanks to upvote, - · -1 · noob to downvote · /rep shows yours or a tagged user\'s'),
    ('toprep', '🏅 Top 10 reputation'),
    ('interest', '📈 Collect daily bank interest'),
    ('roast', '🔥 Playfully roast someone'),
    ('iq', "🧠 Today's IQ"),
    ('lucky', "🍀 Today's luck"),
    ('rate', '⭐ Rate anything out of 10 (random each day)'),
    ('howgay', '🌈 Fun "how ..." percentage commands'),
    ('gifts', '🎁 List gifts for your partner'),
    ('disown', '💔 Remove a child from your family'),
    ('settings', '⚙️ Group settings (group admins)'),
    ('enroll', '📝 Join the Academy this season (stream & club)'),
    ('academy', '🎓 Your Academy dashboard: stats, Energy, today'),
    ('schedule', '📅 Academy week: today, countdown & full timetable'),
    ('study', f'📚 Study: raises Knowledge and builds a daily streak (⚡{AR.ACTIONS["study"].energy} Energy)'),
    ('attend', f'🏫 Attend class on class days: Knowledge and an attendance mark (⚡{AR.ACTIONS["attend"].energy} Energy)'),
    ('hangout', f'🎈 Hang out with friends: raises Charisma (⚡{AR.ACTIONS["hangout"].energy} Energy)'),
    ('rest', '😴 Rest: get some Energy back (free, limited per day)'),
    ('club', f'🎯 Club practice: points for your club and a stat boost (⚡{AR.ACTIONS["club"].energy} Energy)'),
    ('parttime', f'💼 Part-time job: a few diamonds, with a daily cap (⚡{AR.ACTIONS["parttime"].energy} Energy)'),
    ('exam', f'📝 Sit the Midterm (Day 4) or Finals (Day 6): strategy rounds, {AR.ROUND_SECONDS}s each'),
    ('grades', '📊 Your exam results, GPA and grade'),
    ('classrank', '🏅 Academy class rank: top 10 and your place (group or global)'),
    ('rival', '🤝 Your Academy rival (paired on Day 3) and Rival badge points'),
    ('rivalduel', f'⚔️ Duel your rival: {AR.RIVAL_DUEL_ROUNDS} scenario cards, winner gets {AR.RIVAL_WIN_DIAMONDS} 💎 (⚡{AR.RIVAL_DUEL_ENERGY} Energy)'),
    ('crush', '🤫 Secret crush (reply/@user): only revealed if it is mutual. Best used in a private chat'),
    ('crushoff', '🗑 Remove your secret crush'),
    ('campuscouple', '💞 Your Campus Couple status and points'),
    ('campusdate', f'🍿 Campus date once a day (⚡{AR.DATE_ENERGY} Energy + {AR.DATE_DIAMONDS} 💎): stat boost and couple points'),
    ('clubs', '🏟 Club standings and the club battle (/clubs play)'),
    ('buddy', f'📚 Study buddy (/buddy @user, /buddy off): +{AR.BUDDY_KNOWLEDGE_BONUS} Knowledge on your first /study each day'),
    ('adventure', f'🗺 Academy adventures from Day {AR.ADV_FIRST_DAY}: story choices, stat checks, rewards (max {AR.ADV_MAX_PER_DAY} a day, Fest Day bonus)'),
    ('inbox', '📬 Your Academy mail: reminders, recaps, report cards, exam results, duel/crush/club notices (send it in my DM)'),
    ('academyremind', '🔔 Academy reminders and recaps: /academyremind on or off (at most one reminder a day, quiet at night)'),
    ('reportcard', '📜 Your Academy report card: GPA, grade, rank, titles, badges (/reportcard last = previous season)'),
    ('halloffame', '🏛 Academy Hall of Fame: valedictorians, toppers and club champions of past seasons'),
    ('academyhelp', '❓ Academy guide: getting started, daily life, exams & grades, adventures, social, the week, privacy (e.g. /academyhelp week)'),
]
DESC: dict[str, str] = dict(DESC_LIST)

# primary command -> its alternative spellings (taken from the handlers)
ALIASES: dict[str, tuple[str, ...]] = {
    '8ball': ('ask8',),
    'inbox': ('mail',),
    'endgame': ('endseek', 'endwordly', 'endhack', 'endjumble', 'endchain', 'endcharades', 'endtap', 'endcrash'),
    'wordhelp': ('whelp',),
    'wlb': ('wleaderboard', 'wordtop'),
    'myscore': ('score', 'wscore'),
    'q': ('quote',),
    'tagall': ('tag_all',),
    'etagall': ('emojitagall',),
    'members': ('scanmembers',),
    'rules': ('rule', 'guide'),
    'academy': ('school',),
    'achievements': ('badges', 'ach'),
    'actions': ('fun',),
    'addfamily': ('relate', 'addrelative'),
    'arcade': ('games',),
    'ask': ('chat', 'bot'),
    'baby': ('child',),
    'bal': ('balance',),
    'cd': ('timers', 'cooldowns', 'cooldown'),
    'choose': ('pick',),
    'clear': ('reset',),
    'collect': ('rent',),
    'marriage': ('partner',),
    'deposit': ('dep',),
    'dungeon': ('dg', 'delve'),
    'expedition': ('exp', 'expeditions'),
    'fact': ('facts',),
    'font': ('fonts',),
    'imagine': ('draw',),
    'search': ('google', 'web'),
    'runcode': ('code', 'exec'),
    'ip': ('iplookup',),
    'domain': ('whoisdomain',),
    'pincode': ('pin',),
    'holidays': ('holiday',),
    'color': ('colour',),
    'tv': ('show',),
    'cocktail': ('drink',),
    'synonym': ('syn', 'similar'),
    'b64': ('base64',),
    'urban': ('ud',),
    'song': ('music', 'itunes'),
    'github': ('gh',),
    'name': ('guessname',),
    'thumb': ('ytthumb',),
    'ss': ('screenshot',),
    'family': ('kids', 'tree', 'relatives'),
    'familybonus': ('fbonus',),
    'familytree': ('ftree', 'treepic'),
    'fish': ('fishing',),
    'flip': ('coinflip', 'cf'),
    'fortune': ('cookie',),
    'hangman': ('hang',),
    'heist': ('job',),
    'horoscope': ('zodiac',),
    'houses': ('house', 'property'),
    'hunt': ('explore',),
    'inventory': ('inv',),
    'marry': ('propose',),
    'mine': ('mining',),
    'pet': ('pets',),
    'profile': ('me',),
    'card': ('pcard', 'profilecard'),
    'market': ('mkt',),
    'season': ('weeklytop',),
    'numdrop': ('numberdrop', 'numguess', 'endnum'),
    'birthday': ('bday',),
    'birthdays': ('bdays',),
    'rep': ('respect',),
    'info': ('whois',),
    'meaning': ('define',),
    'convert': ('currency',),
    'weather': ('forecast',),
    'wiki': ('wikipedia',),
    'read': ('reader',),
    'qr': ('qrcode',),
    'short': ('shorten',),
    'tts': ('speak',),
    'dl': ('download',),
    'cal': ('calc', 'calculate', 'math'),
    'kang': ('addsticker',),
    'clonepack': ('copypack',),
    'sticker': ('stickerize',),
    'gif': ('togif',),
    'onthisday': ('todayinhistory',),
    'drug': ('medicine',),
    'howgay': ('howcute', 'howhot', 'howsmart', 'howrich', 'howevil', 'howcool', 'howsingle', 'howdrunk', 'howstrong'),
    'mypacks': ('stickerpacks',),
    'tr': ('translate',),
    'new': ('new4', 'new5', 'new6', 'wordseek', 'wnew'),
    'jumble': ('jum',),
    'wordly': ('wl',),
    'wordchain': ('wc', 'startclassic'),
    'starthard': ('wchard',),
    'startchosenfirstletter': ('startcfl',),
    'startbannedletters': ('startbl',),
    'startrequiredletter': ('startrl',),
    'startelimination': ('startelim',),
    'wcstatus': ('wcinfo',),
    'wcstats': ('wcscore',),
    'wclb': ('wctop', 'wcleaderboard'),
    'charades': ('describe',),
    'roles': ('familyroles',),
    'roll': ('dice',),
    'rps': ('rockpaperscissors',),
    'schedule': ('timetable',),
    'scratch': ('scratchcard',),
    'slots': ('slot',),
    'spin': ('wheel',),
    'start': ('menu',),
    'top': ('leaderboard', 'lb'),
    'growdick': ('dick',),
    'dicktop': ('dtop',),
    'toprep': ('reps',),
    'trivia': ('quiz',),
    'ttt': ('tictactoe', 'xo'),
    'unfamily': ('removefamily', 'cutoff'),
    'withdraw': ('wd',),
    'wyr': ('wouldyourather',),
    'stext': ('stictext', 'stickertext', 'textsticker'),
}


def _fill(text: str, name: str, emoji: str) -> str:
    return text.replace("{name}", name).replace("{emoji}", emoji)


def menu(name: str = "Bot", emoji: str = "", group: bool = False) -> list[tuple[str, str]]:
    names = [c for c in MENU if not (group and c == "start")] + (list(GROUP_MENU_EXTRA) if group else [])      # /start does nothing in groups (owner request)
    return [(c, _fill(DESC[c], name, emoji)) for c in names]


def entries(name: str = "Bot", emoji: str = "", actions: dict | None = None, action_aliases: dict | None = None,
            roles: dict | None = None, role_aliases: dict | None = None) -> list[tuple[str, str, tuple[str, ...]]]:
    """Every public command as (command, description, aliases), sorted A-Z.
    actions = fun.ACTIONS (+ ACTION_ALIASES), roles = family.ROLES (+ ALIASES): commands generated in loops."""
    found: dict[str, tuple[str, tuple[str, ...]]] = {}
    for c, d in DESC.items():
        found[c] = (_fill(d, name, emoji), tuple(ALIASES.get(c, ())))
    for a, spec in (actions or {}).items():
        al = tuple(sorted(x for x, tgt in (action_aliases or {}).items() if tgt == a and x != a))
        if a in found:
            found[a] = (found[a][0], al or found[a][1])
        else:
            found[a] = (f"{spec[0]} {a.capitalize()} someone (reply/@user)", al)
    for r in (roles or {}):
        al = tuple(sorted(x for x, tgt in (role_aliases or {}).items() if tgt == r and x != r and x not in (roles or {}) and "-" not in x))
        if r in found:
            found[r] = (found[r][0], al or found[r][1])
        else:
            found[r] = (f"👪 Make them your {r.replace('_', ' ')} (reply)", al)
    return [(c, d, a) for c, (d, a) in sorted(found.items(), key=lambda kv: kv[0].lower()) if c not in STAFF]


def pages(items: list[tuple[str, str, tuple[str, ...]]], limit: int = 3300) -> list[str]:
    """Split the A-Z list into message-sized HTML pages (Telegram allows 4096 chars; the caller adds a header)."""
    out: list[str] = []
    cur: list[str] = []
    size = 0
    letter = ""
    for c, d, al in items:
        first = c[0].upper() if c[0].isalpha() else "0-9"
        line = _line(c, d, al)
        head = f"<b>▸ {first}</b>\n" if first != letter else ""
        if cur and size + len(head) + len(line) + 1 > limit:
            out.append("\n".join(cur)); cur, size = [], 0
            head = f"<b>▸ {first}</b>\n"
        if head:
            cur.append(head.rstrip("\n")); size += len(head)
            letter = first
        cur.append(line); size += len(line) + 1
    if cur:
        out.append("\n".join(cur))
    return out


# ------------------------------------------------------------------ /help categories
# (emoji + title, [commands]).  "@actions" / "@roles" expand to the commands that are generated in loops
# (fun.ACTIONS / family.ROLES) and are shown as one compact line.  Any public command that is not listed
# here still shows up under "Other", so a new command can never be missing from /help.
CATEGORIES: list[tuple[str, list[str]]] = [
    ("🚀 Basics", ["start", "help", "rules", "about", "info", "profile", "card", "cd", "settings", "clear"]),
    ("💰 Economy", ["bal", "daily", "weekly", "work", "crime", "rob", "pay", "deposit", "withdraw", "interest"]),
    ("🏠 Property & Rent", ["houses", "collect"]),
    ("🛒 Shop & Items", ["shop", "buy", "sell", "inventory", "use", "powers", "equip", "upgrade", "activate"]),
    ("🛍 Market", ["market", "mlist", "mbuy", "mcancel"]),
    ("⚔️ Combat & PvP", ["kill", "revenge", "revive", "duel", "protect", "bounty"]),
    ("🗺 Adventure & Pets", ["hunt", "dungeon", "expedition", "heist", "fish", "mine", "pet"]),
    ("🎰 Casino & Luck", ["spin", "slots", "flip", "scratch"]),
    ("🕹 Games", ["arcade", "app", "numdrop", "g", "ttt", "rps", "hangman", "tap", "jointap", "taptop", "crash", "joincrash", "crashtop", "trivia", "wyr", "riddle", "roll", "8ball", "choose",
              "wordly", "hack3", "hack4", "hack5", "hack6", "joinhack", "hackdaily", "hstats", "hlb", "jumble", "jlb", "jstats", "jskip",
              "new", "wlb", "myscore", "wordhelp", "wordchain", "starthard", "startchosenfirstletter", "startbannedletters", "startrequiredletter", "startelimination",
              "join", "flee", "extend", "forcestart", "forcejoin", "forceskip", "wcstatus", "wcmodes", "wchelp", "wcstats", "wclb",
              "charades", "uno", "ludo", "chess", "growdick", "pvp", "dicktop", "endgame"]),
    ("🏆 Progress & Ranking", ["top", "missions", "achievements"]),
    ("🌟 Season & Reputation", ["season", "rep", "toprep"]),
    ("💍 Love & Family", ["marry", "engage", "wedding", "anniversary", "sendgift", "loveletter", "honeymoon", "couplequest", "lovestreak", "marriage", "date", "gift", "gifts", "baby", "divorce", "adopt", "disown", "family",
                          "familytree", "addfamily", "unfamily", "roles", "gender", "familybonus", "ship",
                          "father", "mother", "brother", "sister", "@roles"]),
    ("🎂 Birthdays", ["birthday", "birthdays", "wish"]),
    ("🎭 Social & Fun", ["actions", "hug", "slap", "kiss", "compliment", "roast", "truth", "dare", "joke", "fact", "horoscope",
                         "fortune", "iq", "lucky", "rate", "howgay", "howcute", "howhot", "howsmart", "howrich", "howevil",
                         "howcool", "howsingle", "howdrunk", "howstrong", "waifu", "couple", "afk", "sex", "whisper", "tagall", "etagall", "welcomemsg", "leavemsg", "cancel", "members", "q", "@actions"]),
    ("Academy 🎓", ["enroll", "academy", "schedule", "study", "attend", "hangout", "rest", "club", "parttime", "exam", "grades", "classrank",
                      "rival", "rivalduel", "crush", "crushoff", "campuscouple", "campusdate", "clubs", "buddy", "adventure", "inbox", "academyremind", "reportcard", "halloffame", "academyhelp"]),
    ("🤖 AI Chat", ["ask", "voices", "v", "vtext"]),
    ("🎵 Music", ["play", "startplay", "playforce", "queue", "pause", "resume", "skip", "previous", "shuffle", "loop", "stopplay", "seek", "radio", "effects", "lyrics", "autoplay"]),
    ("🧰 Tools", ["meaning", "convert", "solve", "tr", "dl", "report", "font", "stext", "qcolor", "cal", "runcode", "search", "imagine", "pdf", "resize", "barcode", "ip", "domain", "pincode", "ifsc", "holidays", "color", "tv", "cocktail", "iss", "synonym", "hash", "b64", "urban", "meme", "song", "github", "name", "thumb", "ss", "uv", "news", "onthisday", "drug", "weather", "wiki", "read", "qr", "short", "tts", "air", "sun", "time", "crypto", "country", "pokemon", "anime", "book", "recipe", "earthquake"]),
    ("🖼 Stickers", ["kang", "clonepack", "sticker", "gif", "newpack", "mypacks", "unkang"]),
    ("💬 Filters", ["filter", "filters", "stop", "stopall"]),
]
OTHER = "📦 Other"


def _usage_split(c: str, d: str) -> tuple[str, str]:
    """('/rob <amount>', 'Rob a player (reply/@user)') for 'Rob a player: /rob <amount> (reply/@user)': the command is shown ONCE.
    Only a clear usage (': /cmd <arg>', ' - /cmd [arg]' or '(/cmd <arg>)') with at least one <arg>/[arg] is moved up front; every other
    description is left as it is."""
    arg = r"(?P<args>(?:\s+(?:<[^<>]*>|\[[^\[\]]*\]))+)"
    m = (re.search(r"\s*\(\s*/" + re.escape(c) + r"(?![\w])" + arg + r"\s*\)", d)
         or re.search(r"\s*[:\-–·]\s+/" + re.escape(c) + r"(?![\w])" + arg, d))
    if not m:
        return f"/{c}", d
    return f"/{c}{m.group('args')}", (d[:m.start()] + d[m.end():]).strip()


def _line(c: str, d: str, al: tuple[str, ...]) -> str:
    use, d = _usage_split(c, d)
    line = f"{html.escape(use, quote=False)} — {html.escape(d, quote=False)}"
    if al:
        line += " <i>(also " + " ".join("/" + a for a in al) + ")</i>"
    return line


def sections(items: list[tuple[str, str, tuple[str, ...]]], actions: dict | None = None,
             roles: dict | None = None, limit: int = 3300) -> list[tuple[str, list[str]]]:
    """Group the public commands into [(category title, [page html, ...]), ...] in the order of CATEGORIES.
    Generated commands (fun actions, family roles) become one compact line instead of one line each;
    anything not listed in CATEGORIES lands in 'Other'. A category only gets more than one page if it is huge."""
    by_name = {c: (d, a) for c, d, a in items}
    gen = {
        "@actions": sorted(a for a in (actions or {}) if a in by_name and a not in DESC),
        "@roles": sorted(r for r in (roles or {}) if r in by_name and r not in DESC),
    }
    used: set[str] = set()
    for names in gen.values():
        used.update(names)
    out: list[tuple[str, list[str]]] = []

    def build(title: str, tokens: list[str]) -> None:
        lines: list[str] = []
        for t in tokens:
            if t in gen:
                if gen[t]:
                    label = "More actions (reply/@user)" if t == "@actions" else "More relatives (reply to someone)"
                    lines.append(f"\n<b>{label}</b>\n" + " ".join("/" + n for n in gen[t]))
            elif t in by_name and t not in used:
                d, a = by_name[t]
                lines.append(_line(t, d, a))
                used.add(t)
        if not lines:
            return
        pages, cur, size = [], [], 0
        for ln in lines:
            if cur and size + len(ln) + 1 > limit:
                pages.append("\n".join(cur)); cur, size = [], 0
            cur.append(ln); size += len(ln) + 1
        pages.append("\n".join(cur))
        out.append((title, pages))

    for title, tokens in CATEGORIES:
        build(title, tokens)
    build(OTHER, sorted((c for c in by_name if c not in used), key=str.lower))
    return out
