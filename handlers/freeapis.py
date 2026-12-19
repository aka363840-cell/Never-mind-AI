"""🔎 Free keyless lookups: /ip /domain /pincode /ifsc /holidays /color /tv /cocktail /iss /synonym /hash /b64 (all free, no key, no AI)."""
from __future__ import annotations

import base64
import hashlib
import html
import io
import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, Message

from handlers.utilities import _cool
from services import webtools
from utils import freefmt as F

log = logging.getLogger(__name__)
router = Router()
_BUSY = "⚠️ That service isn't reachable right now. Try again in a minute."


async def _lookup(m: Message, command: CommandObject, usage: str, valid, fetch, fmt, not_found: str, secs: int = 5):
    q = (command.args or (m.reply_to_message.text if m.reply_to_message and m.reply_to_message.text else "")).strip()
    if not q:
        return await m.reply(usage)
    if not valid(q):
        return await m.reply("❌ That doesn't look right.\n" + usage)
    if not await _cool(m, secs):
        return
    try:
        data = await fetch(q)
    except Exception:
        log.exception("%s lookup failed", command.command)
        return await m.reply(_BUSY)
    text = fmt(q, data)
    if not text:
        return await m.reply(not_found)
    await m.reply(text, disable_web_page_preview=True)


@router.message(Command("ip", "iplookup"))
async def ip_cmd(m: Message, command: CommandObject):
    await _lookup(m, command, "🌐 <code>/ip 8.8.8.8</code> or <code>/ip example.com</code>", lambda q: bool(re.fullmatch(r"[A-Za-z0-9.:\-]{3,100}", q)),
                  lambda q: webtools.free_json(f"https://ipwho.is/{quote(q, safe=':.')}"), lambda q, d: F.ip_text(d), "❌ I couldn't find that address.")


@router.message(Command("domain", "whoisdomain"))
async def domain_cmd(m: Message, command: CommandObject):
    await _lookup(m, command, "🌍 <code>/domain example.com</code>", lambda q: bool(re.fullmatch(r"[A-Za-z0-9.\-]{3,100}\.[A-Za-z]{2,}", q.lower().removeprefix("https://").removeprefix("http://").split("/")[0])),
                  lambda q: webtools.free_json("https://rdap.org/domain/" + q.lower().removeprefix("https://").removeprefix("http://").split("/")[0]),
                  lambda q, d: F.domain_text(d), "❌ No public registration record found for that domain.")


@router.message(Command("pincode", "pin"))
async def pincode_cmd(m: Message, command: CommandObject):
    await _lookup(m, command, "📮 <code>/pincode 110001</code> (India)", lambda q: bool(re.fullmatch(r"\d{6}", q)),
                  lambda q: webtools.free_json(f"https://api.postalpincode.in/pincode/{q}"), lambda q, d: F.pincode_text(d), "❌ No post office found for that PIN code.")


@router.message(Command("ifsc"))
async def ifsc_cmd(m: Message, command: CommandObject):
    await _lookup(m, command, "🏦 <code>/ifsc SBIN0000691</code>", lambda q: bool(re.fullmatch(r"[A-Za-z]{4}0[A-Za-z0-9]{6}", q)),
                  lambda q: webtools.free_json(f"https://ifsc.razorpay.com/{q.upper()}"), lambda q, d: F.ifsc_text(d), "❌ I couldn't find that IFSC code.")


@router.message(Command("holidays", "holiday"))
async def holidays_cmd(m: Message, command: CommandObject):
    cc = (command.args or "IN").strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", cc):
        return await m.reply("🎉 <code>/holidays</code> (India) or <code>/holidays US</code> — two-letter country code")
    if not await _cool(m, 5):
        return
    today = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()
    try:
        if cc == "IN":                                            # Nager has no India data (HTTP 204): Google's public India holiday calendar instead
            ics = await webtools.free_text("https://calendar.google.com/calendar/ical/en.indian%23holiday%40group.v.calendar.google.com/public/basic.ics")
            text = F.holidays_text(F.ics_holidays(ics), cc, today)
        else:
            rows = await webtools.free_json(f"https://date.nager.at/api/v3/PublicHolidays/{today.year}/{cc}")
            text = F.holidays_text(rows, cc, today)
            if not text:                                          # near year end: the rest of this year may be empty -> next year
                text = F.holidays_text(await webtools.free_json(f"https://date.nager.at/api/v3/PublicHolidays/{today.year + 1}/{cc}"), cc, today)
    except Exception:
        log.exception("holidays failed")
        return await m.reply(_BUSY)
    await m.reply(text or "❌ No holiday data for that country code.")


@router.message(Command("color", "colour"))
async def color_cmd(m: Message, command: CommandObject):
    hexv = F.parse_hex(command.args or "")
    if not hexv:
        return await m.reply("🎨 <code>/color #ff5733</code> (hex code)")
    from PIL import Image
    try:
        info = await webtools.free_json(f"https://www.thecolorapi.com/id?hex={hexv}")
    except Exception:
        info = None                                               # the swatch and RGB still work without the name service
    buf = io.BytesIO()
    Image.new("RGB", (400, 200), tuple(int(hexv[i:i + 2], 16) for i in (0, 2, 4))).save(buf, "PNG")
    await m.reply_photo(BufferedInputFile(buf.getvalue(), "color.png"), caption=F.color_text(hexv, info))


@router.message(Command("tv", "show"))
async def tv_cmd(m: Message, command: CommandObject):
    q = (command.args or "").strip()
    if not q or len(q) > 80:
        return await m.reply("📺 <code>/tv Breaking Bad</code> — TV show info")
    if not await _cool(m, 5):
        return
    try:
        d = await webtools.free_json(f"https://api.tvmaze.com/singlesearch/shows?q={quote(q)}")
    except Exception:
        return await m.reply(_BUSY)
    text = F.tv_text(d)
    if not text:
        return await m.reply("❌ I couldn't find that show.")
    img = ((d.get("image") or {}).get("medium") or "") if isinstance(d, dict) else ""
    if img.startswith("http"):
        try:
            return await m.reply_photo(img.replace("http://", "https://"), caption=text[:1024])
        except Exception:
            pass
    await m.reply(text, disable_web_page_preview=True)


@router.message(Command("cocktail", "drink"))
async def cocktail_cmd(m: Message, command: CommandObject):
    await _lookup(m, command, "🍹 <code>/cocktail margarita</code>", lambda q: 0 < len(q) <= 50,
                  lambda q: webtools.free_json(f"https://www.thecocktaildb.com/api/json/v1/1/search.php?s={quote(q)}"), lambda q, d: F.cocktail_text(d), "❌ I couldn't find that cocktail.")


@router.message(Command("iss"))
async def iss_cmd(m: Message):
    if not await _cool(m, 5):
        return
    try:
        text = F.iss_text(await webtools.free_json("https://api.wheretheiss.at/v1/satellites/25544"))
    except Exception:
        return await m.reply(_BUSY)
    await m.reply(text or _BUSY, disable_web_page_preview=True)


@router.message(Command("synonym", "syn", "similar"))
async def synonym_cmd(m: Message, command: CommandObject):
    w = (command.args or "").strip().lower()
    if not re.fullmatch(r"[a-z' \-]{2,40}", w):
        return await m.reply("📚 <code>/synonym happy</code> — similar and opposite words (English)")
    if not await _cool(m, 4):
        return
    try:
        syn = await webtools.free_json(f"https://api.datamuse.com/words?rel_syn={quote(w)}&max=12")
        ant = await webtools.free_json(f"https://api.datamuse.com/words?rel_ant={quote(w)}&max=8")
    except Exception:
        return await m.reply(_BUSY)
    await m.reply(F.synonym_text(w, syn, ant) or "❌ No similar words found for that.")


@router.message(Command("hash"))
async def hash_cmd(m: Message, command: CommandObject):
    t = (command.args or (m.reply_to_message.text if m.reply_to_message and m.reply_to_message.text else "")).strip()
    if not t:
        return await m.reply("🔐 <code>/hash your text</code> — MD5, SHA-1, SHA-256 (made here, nothing is sent anywhere)")
    b = t.encode()
    await m.reply("🔐 <b>Hashes</b>\n" + "\n".join(f"{n}: <code>{getattr(hashlib, n.lower().replace('-', ''))(b).hexdigest()}</code>" for n in ("MD5", "SHA-1", "SHA-256")))


@router.message(Command("b64", "base64"))
async def b64_cmd(m: Message, command: CommandObject):
    a = (command.args or "").strip()
    mode, _, t = a.partition(" ")
    if mode.lower() not in ("encode", "decode", "e", "d") or not t.strip():
        return await m.reply("🔤 <code>/b64 encode hello</code> · <code>/b64 decode aGVsbG8=</code>")
    try:
        out = base64.b64encode(t.strip().encode()).decode() if mode.lower() in ("encode", "e") else base64.b64decode(t.strip() + "=" * (-len(t.strip()) % 4), validate=False).decode("utf-8")
    except Exception:
        return await m.reply("❌ That isn't valid Base64 text.")
    await m.reply(f"<code>{html.escape(out[:3500])}</code>")


@router.message(Command("urban", "ud"))
async def urban_cmd(m: Message, command: CommandObject):
    await _lookup(m, command, "📖 <code>/urban rizz</code> — slang meaning (Urban Dictionary)", lambda q: 0 < len(q) <= 60,
                  lambda q: webtools.free_json(f"https://api.urbandictionary.com/v0/define?term={quote(q)}"), lambda q, d: F.urban_text(d, q), "❌ No definition found.")


@router.message(Command("meme"))
async def meme_cmd(m: Message):
    if not await _cool(m, 6):
        return
    for _ in range(4):                                            # skip the posts flagged NSFW / spoiler
        try:
            d = await webtools.free_json("https://meme-api.com/gimme")
            if not isinstance(d, dict) or d.get("nsfw") or d.get("spoiler") or not str(d.get("url", "")).startswith("http"):
                continue
            img = await webtools._image_bytes(d["url"], webtools._IMG_TIMEOUT)
        except Exception:
            log.info("meme failed", exc_info=True)
            continue
        if not img:
            continue
        cap = f"😂 {html.escape(str(d.get('title', ''))[:200])}\n<i>r/{html.escape(str(d.get('subreddit', '')))}</i>"
        if img.startswith(b"GIF8"):
            return await m.reply_animation(BufferedInputFile(img, "meme.gif"), caption=cap)
        return await m.reply_photo(BufferedInputFile(img, "meme.jpg"), caption=cap)
    await m.reply("😕 Couldn't get a meme right now. Try again in a moment.")


@router.message(Command("song", "music", "itunes"))
async def song_cmd(m: Message, command: CommandObject):
    q = (command.args or "").strip()
    if not q or len(q) > 100:
        return await m.reply("🎵 <code>/song kesariya</code> — song info + 30-second preview")
    if not await _cool(m, 6):
        return
    try:
        got = F.song_text(await webtools.free_json(f"https://itunes.apple.com/search?term={quote(q)}&entity=song&limit=1&country=IN"))
    except Exception:
        return await m.reply(_BUSY)
    if not got:
        return await m.reply("❌ I couldn't find that song.")
    cap, prev = got
    audio = None
    if prev:
        try:
            audio = await webtools.fetch_bytes(prev, 6_000_000)
        except Exception:
            audio = None
    if audio:
        import re as _re
        title = _re.sub(r"<[^>]+>", "", cap.split("\n")[0])[2:].strip()
        return await m.reply_audio(BufferedInputFile(audio, "preview.m4a"), caption=cap, title=title[:60])
    await m.reply(cap, disable_web_page_preview=True)


def _gh(x: str) -> str:
    return x.strip().removeprefix("https://").removeprefix("http://").removeprefix("www.").removeprefix("github.com/").strip("/")


@router.message(Command("github", "gh"))
async def github_cmd(m: Message, command: CommandObject):
    await _lookup(m, command, "🐙 <code>/github torvalds</code> or <code>/github torvalds/linux</code>",
                  lambda x: bool(re.fullmatch(r"[A-Za-z0-9._\-]{1,39}(/[A-Za-z0-9._\-]{1,100})?", _gh(x))),
                  lambda x: webtools.free_json("https://api.github.com/" + ("repos/" if "/" in _gh(x) else "users/") + _gh(x)),
                  lambda x, d: F.github_text(d, "/" in _gh(x)), "❌ I couldn't find that user or repository.")


@router.message(Command("name", "guessname"))
async def name_cmd(m: Message, command: CommandObject):
    n = (command.args or "").strip().split(" ")[0].lower()
    if not re.fullmatch(r"[a-z\u00c0-\u024f]{2,30}", n):
        return await m.reply("🔮 <code>/name rahul</code> — guesses age, gender and country from a first name (for fun)")
    if not await _cool(m, 5):
        return
    try:
        age = await webtools.free_json(f"https://api.agify.io?name={quote(n)}")
        gen = await webtools.free_json(f"https://api.genderize.io?name={quote(n)}")
        nat = await webtools.free_json(f"https://api.nationalize.io?name={quote(n)}")
    except Exception:
        return await m.reply(_BUSY)
    await m.reply(F.name_text(n, age, gen, nat) or "❌ I have no guess for that name.")


@router.message(Command("thumb", "ytthumb"))
async def thumb_cmd(m: Message, command: CommandObject):
    link = (command.args or (m.reply_to_message.text if m.reply_to_message and m.reply_to_message.text else "")).strip()
    vid = F.yt_id(link)
    if not vid:
        return await m.reply("🖼 <code>/thumb https://youtu.be/dQw4w9WgXcQ</code> — YouTube thumbnail in full size")
    if not await _cool(m, 5):
        return
    img = None
    for name in ("maxresdefault", "sddefault", "hqdefault"):
        try:
            img = await webtools._image_bytes(f"https://i.ytimg.com/vi/{vid}/{name}.jpg", webtools._PIC_TIMEOUT_SHORT)
        except Exception:
            img = None
        if img:
            break
    if not img:
        return await m.reply("❌ I couldn't get a thumbnail for that video.")
    await m.reply_document(BufferedInputFile(img, f"{vid}.jpg"), caption="🖼 Thumbnail (full size)")


@router.message(Command("ss", "screenshot"))
async def screenshot_cmd(m: Message, command: CommandObject):
    from utils import toolsfmt as T
    url = (command.args or "").strip()
    if not url:
        return await m.reply("📸 <code>/ss https://example.com</code> — screenshot of a web page")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    if not T.valid_http_url(url):
        return await m.reply("❌ Send a full web address.")
    if not await _cool(m, 15):
        return
    note = await m.reply("📸 Taking the screenshot… (up to 30 seconds)")
    try:
        img = await webtools._image_bytes(f"https://image.thum.io/get/width/1280/crop/800/noanimate/{url}", webtools._IMG_TIMEOUT)
    except Exception:
        log.info("screenshot failed", exc_info=True)
        img = None
    try:
        await note.delete()
    except Exception:
        pass
    if not img:
        return await m.reply("😕 I couldn't take a screenshot of that page (it may block bots, or the service is busy).")
    await m.reply_photo(BufferedInputFile(img, "page.png"), caption=f"📸 {html.escape(url[:200])}")
