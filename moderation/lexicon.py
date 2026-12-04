"""Word-shield engine (pure Python, no Telegram / database): normalises text and matches it against topic lists.

Handles the usual bypass tricks: fancy Unicode fonts, look-alike letters (Cyrillic / Greek), leetspeak (f*ck, sh1t, @ss),
stretched letters (fuuuuck), spaced / dotted letters (f u c k, c.h.u.t.i.y.a), zero-width characters and Hinglish spelling
variants. To avoid the classic false positives ("class", "assistant", "chutney") words are matched as WHOLE tokens
(with a short list of allowed endings); only a few long, unambiguous roots are matched inside bigger words."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_ZW = dict.fromkeys(map(ord, "​‌‍⁠﻿­᠎⁢⁣"), None)
# look-alike letters that survive NFKC (Cyrillic / Greek / a few symbols)
_CONF = str.maketrans({"а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y", "к": "k", "м": "m", "т": "t", "н": "h", "в": "b",
                       "і": "i", "ї": "i", "ѕ": "s", "ј": "j", "ο": "o", "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ρ": "p", "τ": "t",
                       "υ": "u", "ø": "o", "ß": "ss", "ł": "l", "đ": "d", "ɡ": "g", "ƒ": "f", "ʙ": "b", "ɪ": "i", "ᴛ": "t", "ᴄ": "c", "ᴀ": "a", "ᴅ": "d", "ᴇ": "e", "ɢ": "g", "ʜ": "h", "ᴊ": "j", "ᴋ": "k", "ʟ": "l",
                       "ᴍ": "m", "ɴ": "n", "ᴏ": "o", "ᴘ": "p", "ʀ": "r", "ᴜ": "u", "ᴠ": "v", "ᴡ": "w", "ʏ": "y", "ᴢ": "z", "ꜱ": "s", "ꜰ": "f"})
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "8": "b", "9": "g", "@": "a", "$": "s", "!": "i", "+": "t", "|": "i", "€": "e", "£": "l"})
_SPLIT = re.compile(r"[\s.,;:?\"'`()\[\]{}<>/\\~^%&=_\-•·]+")
_SPACED = re.compile(r"(?<![^\W_])(?:[^\W_\d][\s.\-_*,|/\\]{1,2}){2,}[^\W_\d](?![^\W_])")
_EDGE = "@$!+*#|"


def fold(text: str) -> str:
    """Lower-case, strip accents / zero-width characters, fold fancy fonts and look-alike letters."""
    t = unicodedata.normalize("NFKC", text or "").translate(_ZW)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return t.lower().translate(_CONF)


def collapse(s: str) -> str:
    """'fuuuuck' -> 'fuck', 'gaand' -> 'gand' (runs of the same letter become one)."""
    return re.sub(r"(.)\1+", r"\1", s)


def tokens(text: str) -> list[str]:
    """Candidate words of a message, with spaced-out letters re-joined. Each token keeps inner symbols (f*ck, sh!t)."""
    t = fold(text)
    t = _SPACED.sub(lambda m: re.sub(r"[\s.\-_*,|/\\]+", "", m.group(0)), t)
    out = []
    for raw in _SPLIT.split(t):
        raw = raw.strip(_EDGE)
        if raw and any(c.isalpha() for c in raw):
            out.append(raw)
    return out


_LEETCH = set("0134578@$!+|9€£")


def forms(tok: str) -> set[str]:
    """Spellings of one token worth testing: as typed, leet-decoded, a single star/hash filled with each vowel."""
    keep = re.sub(r"[^a-z0-9@$!+|€£*#]", "", tok)
    fs = {keep}
    if any(c.isalpha() for c in keep) and any(c in _LEETCH for c in keep):
        fs.add(keep.translate(_LEET))
    if len(re.findall(r"[*#]", keep)) == 1:
        fs |= {re.sub(r"[*#]", v, keep) for v in "aeiou"}
    out = {re.sub(r"[^a-z0-9]", "", f) for f in fs}
    out.discard("")
    return out


def variants(tok: str) -> set[str]:
    """forms() plus the same spellings with runs of one letter collapsed ('fuuuck' -> 'fuck')."""
    out = forms(tok)
    return out | {collapse(o) for o in out}


def contains_word(text: str, word: str) -> bool:
    """True when the single word `word` appears in `text` - also leet / spaced / fancy-font / stretched ('goood' finds 'good').
    A plain word never matches a different, shorter one ('god' does not find 'good')."""
    w = clean_word(word)
    if not w or " " in w:
        return False
    wc = collapse(w)
    for tok in tokens(text):
        fs = forms(tok)
        if w in fs:
            return True
        if len(w) >= 4 and any(collapse(f) == wc and collapse(f) != f for f in fs):
            return True
    return False


# ------------------------------------------------------------------------------------------------ topic data
# Each topic: whole-word regex stems (matched against a full token, optional ending allowed), strong long roots matched anywhere
# inside a token, and phrase regexes matched on the folded, whitespace-normalised message.
TOPICS: dict[str, dict] = {
    "abuse_en": {
        "label": "English abuse / profanity",
        "words": ["fuck", "fck", "fuk", "fucker", "motherfucker", "mofo", "shit", "shite", "bullshit", "bitch", "bastard", "asshole", "arsehole",
                  "dickhead", "cunt", "slut", "whore", "prick", "wanker", "twat", "bollocks", "douchebag", "cocksucker", "dipshit"],
        "roots": ["motherfuck", "cocksuck", "fuckyou", "fuckoff", "dickhead", "asshole", "bullshit"],
        "phrases": [r"\bass ?hole\b", r"\bson of a (?:bitch|whore)\b", r"\bfuck (?:you|off|u|your|ur)\b", r"\bsuck (?:my|a) (?:dick|cock)\b"],
        "default": True,
    },
    "abuse_hi": {
        "label": "Hindi / Hinglish abuse",
        "words": ["madarchod", "maderchod", "madrchod", "behenchod", "bhenchod", "behnchod", "behanchod", "bhosdike", "bhosdika", "bhosadike", "bhosdi",
                  "bhosda", "bhosad", "bsdk", "bkl", "mkc", "chutiya", "chutia", "chutiye", "chutiyapa", "chut", "chutad", "chutmarike", "lund", "lauda",
                  "lawda", "loda", "lodu", "gaand", "gand", "gandu", "gandwa", "randi", "raand", "randwa", "harami", "haramzada", "haramkhor", "haramzade",
                  "kamina", "kamine", "kamini", "bhadwa", "bhadva", "bhadwe", "bhadve", "jhaatu", "jhatu", "jhantu", "chinal", "chinaal", "bhosri", "bhosrike",
                  "lavde", "lavda", "bakchod", "bakchodi", "bakland", "chodu", "chodunga", "chodenge", "chodungi"],
        "roots": ["madarchod", "maderchod", "behenchod", "bhenchod", "behnchod", "bhosdike", "bhosadike", "chutiya", "chutmarike", "haramzada", "haramkhor",
                  "bakchod", "gandmara", "gaandmara"],
        "phrases": [r"\bteri (?:maa|ma|mummy|mom|ammi|behen|bahan|bhen|didi) (?:ki|ka|ko|ke|ne)\b", r"\b(?:maa|ma|behen|bahan|bhen) ki (?:chut|aankh|chud)\b",
                    r"\btere baap\b", r"\bg[ao]+nd (?:me|mein|mai|marao|maar)\b", r"\bchod (?:de|dunga|dungi|denge)\b", r"\b(?:maa|ma|behen|bhen) chod",
                    r"\bbhen ke (?:lode|lund|laude)\b", r"\bterimaa\b"],
        "default": True,
    },
    "mild": {
        "label": "Mild insults (idiot, pagal, kutta, saala …) - off by default",
        "words": ["idiot", "moron", "scumbag", "jackass", "dumbass", "crap", "piss", "damn", "stfu", "gtfo", "pagal", "ullu", "gadha", "suar", "kutta", "kutte",
                  "kutti", "kuttiya", "saala", "saale", "nikamma", "nalayak", "besharam", "behaya", "tatti", "dalla", "gadhe"],
        "roots": [], "phrases": [], "default": False,
    },
    "short_hi": {
        "label": "Short abuse codes (mc, bc, mf, wtf) - off by default, they have innocent uses",
        "words": ["mc", "bc", "mf", "wtf", "lvda"],
        "roots": [], "phrases": [], "default": False,
    },
    "sexual": {
        "label": "Sexual / adult text",
        "words": ["porn", "porno", "pornhub", "xvideos", "xnxx", "xxx", "nude", "nudes", "boobs", "boobies", "tits", "titties", "nipple", "nipples", "horny",
                  "blowjob", "handjob", "rimjob", "milf", "onlyfans", "cumshot", "cum", "orgasm", "dildo", "masturbate", "masturbation", "pussy", "sexting",
                  "hentai", "chudai", "chudaai", "choot", "muth", "mutth", "nangi", "nanga", "sexchat", "camgirl"],
        "roots": ["pornhub", "xvideos", "blowjob", "onlyfans", "chudai", "masturbat"],
        "phrases": [r"\bsex (?:chat|video|videos|call|bot|link|group|vdo|pics?|photos?)\b", r"\bsend (?:me )?(?:nudes?|nude pics?|pics? nude)\b", r"\bnude (?:pics?|photos?|videos?|girls?|call)\b",
                    r"\b(?:hot|sexy|horny|desi|bhabhi|aunty) (?:girls?|videos?|pics?|photos?|aunties|bhabhi)\b", r"\bvideo call (?:sex|nude|girl)\b",
                    r"\b18\+? (?:link|video|videos|group|channel|content)\b", r"\badult (?:channel|group|content|link)\b"],
        "default": True,
    },
    "scam": {
        "label": "Scams, fake earning offers & promotions",
        "words": ["carding", "cvv", "fullz"],
        "roots": ["freerobux", "carding", "fullz"],
        "phrases": [r"\bearn (?:rs\.?|₹|\$|money|cash|daily|weekly|upto|up to)\b", r"\b(?:earn|make) (?:\$|₹|rs\.?\s?)?\d[\d,]*\s?(?:/|per|a|every)\s?(?:day|week|hour|daily)\b",
                    r"\bwork from home\b.{0,40}\b(?:earn|income|salary|job)\b", r"\bpart[\s-]?time (?:job|work)\b.{0,40}\b(?:earn|income|salary|daily|whatsapp|dm|telegram)\b",
                    r"\bdouble (?:your )?(?:money|investment|btc|crypto|usdt)\b", r"\b(?:guaranteed|assured|fixed) (?:profit|returns?|income)\b",
                    r"\bcrypto (?:giveaway|signals?|investment)\b", r"\bfree (?:signals|robux|vbucks|v-bucks|followers|likes|subscribers|gift ?cards?|money|recharge)\b",
                    r"\bdm (?:me )?(?:for|to) (?:promotion|promo|paid|collab|earning|business|work)\b", r"\bpaid promotion\b.{0,25}\b(?:dm|contact|inbox|pm)\b",
                    r"\bclaim (?:your )?(?:prize|reward|bonus|gift|airdrop)\b", r"\byou(?:'ve| have)? (?:won|been selected)\b.{0,40}\b(?:prize|reward|lottery|iphone|cash)\b",
                    r"\b(?:loan|credit) (?:approved|offer available)\b", r"\bkyc (?:update|expired|pending|verification)\b", r"\bsend (?:me )?(?:your )?otp\b",
                    r"\bjoin (?:my|our) (?:vip|premium|paid) (?:channel|group)\b", r"\binvest(?:ment)? (?:now|today)\b.{0,40}\b(?:profit|return|daily)\b"],
        "default": True,
    },
    "phishing": {
        "label": "Phishing & fake-verification wording",
        "words": [], "roots": [],
        "phrases": [r"\bverify your (?:account|wallet|identity|telegram|number)\b", r"\b(?:account|wallet|telegram|sim|bank account) (?:will be|has been|is) (?:suspended|blocked|banned|deactivated|locked)\b",
                    r"\bconnect (?:your )?wallet\b", r"\b(?:seed|recovery|secret) (?:phrase|words?)\b", r"\bclick (?:here|the link|below) to (?:verify|claim|unlock|login|log in|win|get)\b",
                    r"\bsecurity (?:alert|warning)\b.{0,40}\b(?:click|verify|login)\b", r"\b(?:free|premium|mod|cracked) (?:apk|telegram premium|netflix|spotify|prime)\b",
                    r"\b(?:install|download) (?:this )?apk\b", r"\bunlimited (?:free )?(?:telegram )?premium\b"],
        "default": True,
    },
    "tos": {
        "label": "Illegal / Telegram-ToS violations",
        "words": ["pedo", "paedo", "pedophile", "paedophile", "loli", "lolicon", "shota", "zoophilia", "bestiality"],
        "roots": ["pedophile", "paedophile", "lolicon", "bestiality"],
        "phrases": [r"\bchild (?:porn|pornography|abuse material|sex)\b", r"\bcp (?:links?|videos?|group|channel|mega|folder)\b",
                    r"\b(?:buy|sell|selling|available)\b.{0,15}\b(?:weed|cocaine|heroin|mdma|lsd|ganja|charas|drugs|meth)\b",
                    r"\b(?:fake|forged|duplicate) (?:id|passport|aadhaar|aadhar|pan|license|licence|documents?|certificate|marksheet|degree)\b",
                    r"\bhack (?:instagram|insta|facebook|fb|whatsapp|telegram|snapchat|account)\b", r"\b(?:ddos|doxx?ing|swat+ing)\b",
                    r"\b(?:gun|pistol|weapons?|ammo|firearms?) (?:for sale|available|selling)\b", r"\b(?:rape|raped|raping) (?:her|him|them|you|u|all)\b",
                    r"\bkill (?:yourself|urself)\b", r"\bkys\b"],
        "default": True,
    },
    "hate": {
        "label": "Hate speech / slurs",
        "words": ["nigger", "nigga", "niggers", "faggot", "faggots", "tranny", "chink", "kike", "spic", "paki", "sandnigger", "towelhead", "katua", "katwe", "bhangi", "hijda"],
        "roots": ["nigger", "faggot", "sandnigger", "towelhead"],
        "phrases": [r"\b(?:kill|death to|ban|kick out) (?:all )?(?:muslims|hindus|christians|jews|sikhs|blacks|gays|dalits|brahmins)\b",
                    r"\b(?:all|every) (?:muslims|hindus|christians|jews|blacks|gays) (?:are|should)\b.{0,25}\b(?:terrorists?|die|killed|dogs|pigs|trash)\b"],
        "default": True,
    },
}

# words that look like abuse after folding / collapsing but are fine
SAFE_WORDS = frozenset("""class classic classes assist assistant assistance assume assure asset assess passage pass bass mass grass glass brass compass
cockpit peacock hancock scunthorpe analysis analyst analytics therapist arsenal title button cumin cucumber document documents accumulate circumstance
shiitake shitake chutney chutneys hello hell shell shellfish mishit shoes horror pistol dickens dickinson dickson sex sexes sexual sexuality essex
middlesex sussex wessex bonus dump dumps dumb dumpling lundgren sandwich passion passing mule fagin pelican pelvis randy randall random randomly
standard stand bastion scrap analyse analyze cumbria cumbersome circumference retardant fagan penistone chutti chutiyan loan loans loaner coon
cocoon raccoon sandals bobs""".split())


@dataclass
class Hit:
    topic: str
    term: str
    how: str            # word | root | phrase | custom


_ENDS = ("s", "z", "es", "ed", "er", "ers", "ing", "in", "ya", "iya", "wala", "wali")


class Matcher:
    """Compiled word lists. Build once (cheap) and reuse via `shared()`."""
    def __init__(self) -> None:
        self.exact: dict[str, dict[str, str]] = {}          # topic -> {spelling: canonical word}
        self.roots: dict[str, list[str]] = {}
        self.phrases: dict[str, list[re.Pattern]] = {}
        for name, t in TOPICS.items():
            ex = {}
            for w in t["words"]:
                ex[w] = w
                cw = collapse(w)
                if cw != w and len(cw) >= 4:
                    ex.setdefault(cw, w)                    # 'fuuuck' finds 'fuck'; too-short collapses ('xxx' -> 'x') are skipped
            self.exact[name] = ex
            self.roots[name] = [collapse(r) for r in t["roots"] if len(r) >= 6]
            self.phrases[name] = [re.compile(p, re.I) for p in t["phrases"]]

    def scan(self, text: str, topics: list[str] | None = None, extra: list[str] | None = None, allow: set[str] | None = None) -> Hit | None:
        """First hit in `text`, or None. `topics` = topics switched on (default: all), `extra` = this chat's own banned words / phrases,
        `allow` = words this chat explicitly allows."""
        text = (text or "")[:4000]
        if not text.strip():
            return None
        allow_f = {fold(a).strip() for a in (allow or ())}
        toks = tokens(text)[:400]
        folded = re.sub(r"\s+", " ", fold(text)).strip()
        decoded = folded.translate({ord("@"): "a", ord("$"): "s", ord("0"): "o"}) if any(c in folded for c in "@$0") else folded
        use = [t for t in (topics if topics is not None else TOPICS) if t in TOPICS]
        for tok in toks:
            if tok in SAFE_WORDS or tok in allow_f:
                continue
            vs = {v for v in variants(tok) if v not in SAFE_WORDS and v not in allow_f}
            if not vs:
                continue
            for topic in use:
                ex = self.exact[topic]
                for v in vs:
                    if v in ex:
                        return Hit(topic, ex[v], "word")
                    for end in _ENDS:
                        if v.endswith(end) and len(v) - len(end) >= 3:
                            stem = v[: -len(end)]
                            if stem in ex and stem not in SAFE_WORDS and stem not in allow_f:
                                return Hit(topic, ex[stem], "word")
                for r in self.roots[topic]:
                    if any(r in v for v in vs):
                        return Hit(topic, r, "root")
        for topic in use:
            for p in self.phrases[topic]:
                mt = p.search(folded) or p.search(decoded)
                if mt:
                    return Hit(topic, mt.group(0)[:40], "phrase")
        for raw in extra or ():
            w = fold(raw).strip()
            if not w or w in allow_f:
                continue
            if " " in w:
                if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", folded):
                    return Hit("custom", raw[:40], "custom")
            elif contains_word(text, w):
                return Hit("custom", raw[:40], "custom")
        return None


_shared: Matcher | None = None


def shared() -> Matcher:
    global _shared
    if _shared is None:
        _shared = Matcher()
    return _shared


def topic_names() -> list[str]:
    return list(TOPICS)


def default_topics() -> dict[str, bool]:
    return {n: bool(t["default"]) for n, t in TOPICS.items()}


def clean_word(raw: str) -> str:
    """A word / phrase an admin typed, ready to store (lower-case, single spaces, no markup). '' if unusable."""
    w = re.sub(r"\s+", " ", fold(raw)).strip(" .,;:!?\"'")
    return w[:60] if len(w) >= 2 else ""
