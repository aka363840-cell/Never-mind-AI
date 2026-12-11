"""Quote stickers (/q) — QuotLy-style chat bubbles with Pillow → WebP/PNG.
Pure drawing; no Telegram I/O here.
"""
from __future__ import annotations

import colorsys
import io
import math
import os
import random
import re
import unicodedata

from PIL import Image, ImageDraw, ImageFilter, ImageFont

_BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")

COLORS = {
    "red": "#e5393f", "blue": "#2f80ed", "green": "#27ae60", "yellow": "#f2c94c",
    "orange": "#f2994a", "purple": "#9b51e0", "pink": "#ff7eb6", "black": "#17171b",
    "white": "#f5f5f7", "gray": "#6b7280", "grey": "#6b7280", "teal": "#14b8a6",
    "cyan": "#22d3ee", "brown": "#8d6e63", "lavender": "#cbafff", "mint": "#7ee0b0",
    "dark": "#1c1b29", "indigo": "#5c6bc0", "violet": "#7c4dff", "lime": "#c6ff00",
    "amber": "#ffc107", "navy": "#1a237e", "maroon": "#880e4f", "olive": "#827717",
    "telegram": "#182533", "midnight": "#0b0f1a", "ocean": "#0c3b5c",
    "sunset": "#3b1d2f", "neon": "#0f0f1a", "slate": "#1e293b", "forest": "#0f2922",
    "rose": "#3b1524", "gold": "#2a2110", "transparent": "#000000",
}
DEFAULT_BG = "#182533"
_cache: dict = {}
_have: dict = {}
_NAME_PAL = [
    (238, 105, 105), (108, 173, 245), (110, 210, 160), (240, 185, 80),
    (186, 140, 255), (255, 140, 190), (100, 210, 210), (255, 160, 100),
    (160, 200, 100), (200, 140, 160),
]


def parse_color(tok: str) -> tuple[int, int, int] | None:
    t = tok.lower().strip()
    if t in ("random", "rand"):
        h, s, v = random.random(), random.uniform(0.40, 0.75), random.uniform(0.35, 0.75)
        return tuple(int(c * 255) for c in colorsys.hsv_to_rgb(h, s, v))
    hx = COLORS.get(t) or (t if re.fullmatch(r"#?[0-9a-fA-F]{6}|#?[0-9a-fA-F]{3}", t) else None)
    if not hx:
        return None
    hx = hx.lstrip("#")
    if len(hx) == 3:
        hx = "".join(c * 2 for c in hx)
    return tuple(int(hx[i:i + 2], 16) for i in (0, 2, 4))


def _font(name: str, size: int):
    k = (name, size)
    if k not in _cache:
        try:
            _cache[k] = ImageFont.truetype(os.path.join(_BASE, name), size)
        except Exception:
            _cache[k] = ImageFont.load_default()
    return _cache[k]


def _lum(c) -> float:
    return (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255


def _has(font, ch: str) -> bool:
    k = (id(font), ch)
    if k not in _have:
        try:
            _have[k] = ch.isspace() or bytes(font.getmask(ch)) != bytes(font.getmask("\uffff"))
        except Exception:
            _have[k] = False
    return _have[k]


class Stack:
    """Inter first; FreeSans / FreeSerif / DejaVu for Hindi, Cyrillic, symbols."""

    def __init__(self, main: str, size: int, bold: bool = False):
        order = [main]
        if bold:
            order += ["Inter-Bold.otf", "Poppins-Bold.ttf", "FreeSansBold.ttf"]
        order += ["FreeSans.ttf", "FreeSerif.ttf", "DejaVuMathTeXGyre.ttf", "DejaVuSans.ttf", "unifont.otf", "unifont_upper.otf"]   # unifont: last resort for rare scripts / fancy letters
        seen, fonts = set(), []
        for n in order:
            if n in seen:
                continue
            seen.add(n)
            fonts.append(_font(n, size))
        self.fonts = fonts

    def clean(self, text: str) -> str:
        out = []
        for c in text or "":
            if c in ("\n", "\t"):
                out.append("\n" if c == "\n" else " ")
                continue
            if not c.isprintable() and c not in ("\u200d", "\ufe0f", "\u20e3"):
                continue
            main = self.fonts[:-2]                         # every font but the two Unifont ones
            if any(_has(f, c) for f in main) or c in ("\u200d", "\ufe0f", "\u20e3"):
                out.append(c)
                continue
            alt = unicodedata.normalize("NFKC", c)         # fancy / full-width letter: its plain form looks better than Unifont (𝓢 -> S, Ｒ -> R)
            if alt != c and all(any(_has(f, x) for f in main) for x in alt if not x.isspace()):
                out.append(alt)
            elif any(_has(f, c) for f in self.fonts):
                out.append(c)
        return "".join(out)

    def _f(self, ch: str):
        return next((f for f in self.fonts if _has(f, ch)), self.fonts[0])

    def _runs(self, text: str):
        out: list[list] = []
        for c in text:
            f = self._f(c) if not c.isspace() or not out else out[-1][0]
            if out and out[-1][0] is f:
                out[-1][1] += c
            else:
                out.append([f, c])
        return out

    def length(self, text: str) -> float:
        return sum(f.getlength(t) for f, t in self._runs(text))

    def draw(self, d, xy, text: str, fill) -> None:
        x, y = xy
        for f, t in self._runs(text):
            d.text((x, y), t, font=f, fill=fill)
            x += f.getlength(t)


def _wrap(text: str, font: Stack, width: int) -> list[str]:
    lines: list[str] = []
    for para in (text or "").split("\n"):
        cur = ""
        for word in para.split(" "):
            while font.length(word) > width:
                k = max(1, int(len(word) * width / max(1, font.length(word))))
                if cur:
                    lines.append(cur)
                    cur = ""
                lines.append(word[:k])
                word = word[k:]
            trial = (cur + " " + word).strip()
            if font.length(trial) <= width:
                cur = trial
            else:
                if cur:
                    lines.append(cur)
                cur = word
        lines.append(cur)
    return lines or [""]


def _name_color(name: str, bg) -> tuple[int, int, int]:
    col = _NAME_PAL[sum(map(ord, name or "?")) % len(_NAME_PAL)]
    if _lum(bg) > 0.6:
        col = tuple(int(c * 0.55) for c in col)
    if abs(_lum(col) - _lum(bg)) < 0.25:
        return (20, 20, 24) if _lum(bg) > 0.6 else (245, 245, 250)
    return col


def _circle(av: bytes | None, name: str, size: int, tint) -> Image.Image:
    im = None
    if av:
        try:
            im = Image.open(io.BytesIO(av)).convert("RGB").resize((size, size), Image.LANCZOS)
        except Exception:
            im = None
    if im is None:
        im = Image.new("RGB", (size, size), tint)
        d = ImageDraw.Draw(im)
        fs = int(size * 0.48)
        st = Stack("Poppins-Bold.ttf", fs, bold=True)
        ch = next((c for c in st.clean(unicodedata.normalize("NFKC", name or "?")) if c.isalnum()), "?").upper()
        st.draw(d, ((size - st.length(ch)) / 2, size / 2 - fs * 0.62), ch, (255, 255, 255))
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask.resize((size, size), Image.LANCZOS))
    return out


# ------------------------------------------------------------------ emoji (colour glyphs from Noto Color Emoji when the font exists)
_EMOJI_FONTS = (os.path.join(_BASE, "NotoColorEmoji.ttf"), "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
                "/usr/share/fonts/noto/NotoColorEmoji.ttf", "/usr/share/fonts/truetype/noto-color-emoji/NotoColorEmoji.ttf",
                "/usr/share/fonts/opentype/noto/NotoColorEmoji.ttf")
_SKIN = "\U0001F3FB-\U0001F3FF"
_PICT = ("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2190-\u21FF\u2300-\u23FF\u25A0-\u25FF\u2900-\u297F"
         "\u3030\u303D\u3297\u3299\u00A9\u00AE\u203C\u2049\u2122\u2139\u24C2]")
EMOJI_RE = re.compile(
    "(?:[\U0001F1E6-\U0001F1FF]{2}|[0-9#*]\uFE0F?\u20E3|" + _PICT + "\uFE0F?[" + _SKIN + "]?(?:\u200D" + _PICT + "\uFE0F?[" + _SKIN + "]?)*)")
_emo_font = None
_emo_cache: dict = {}


def _emoji_font():
    global _emo_font
    if _emo_font is None:
        _emo_font = False
        for p in _EMOJI_FONTS:
            if os.path.exists(p):
                try:
                    _emo_font = ImageFont.truetype(p, 109)
                    break
                except Exception:
                    pass
    return _emo_font or None


def _emoji_img(cluster: str, px: int) -> Image.Image | None:
    k = (cluster, px)
    if k in _emo_cache:
        return _emo_cache[k]
    out = None
    f = _emoji_font()
    if f is not None:
        try:
            im = Image.new("RGBA", (160, 144), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((8, 4), cluster, font=f, embedded_color=True)
            bb = im.getbbox()
            if bb:
                im = im.crop(bb)
                k2 = px / max(im.size)
                out = im.resize((max(1, round(im.size[0] * k2)), max(1, round(im.size[1] * k2))), Image.LANCZOS)
        except Exception:
            out = None
    if len(_emo_cache) > 600:
        _emo_cache.clear()
    _emo_cache[k] = out
    return out


def _fit_image(data: bytes | None, px: int) -> Image.Image | None:
    if not data:
        return None
    try:
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        k = px / max(im.size)
        return im.resize((max(1, round(im.size[0] * k)), max(1, round(im.size[1] * k))), Image.LANCZOS)
    except Exception:
        return None


# ------------------------------------------------------------------ rich text: Telegram entities -> styled tokens, wrapped
_ENT_FLAG = {"bold": "b", "italic": "i", "underline": "u", "strikethrough": "s", "code": "c", "pre": "c", "spoiler": "",
             "url": "l", "text_link": "l", "mention": "l", "text_mention": "l", "hashtag": "l", "cashtag": "l", "bot_command": "l",
             "email": "l", "phone_number": "l", "blockquote": "", "expandable_blockquote": ""}


def _char_styles(text: str, ents) -> tuple[list[str], dict[int, bytes | None]]:
    """Per character: a string of style flags (b i u s c l); and {char index: image bytes} for custom emoji.
    Telegram entity offsets count UTF-16 code units, so we map them to character positions first."""
    pos16, p = [], 0
    for ch in text:
        pos16.append(p)
        p += 2 if ord(ch) > 0xFFFF else 1
    idx = {u: i for i, u in enumerate(pos16)}
    styles = [""] * len(text)
    custom: dict[int, bytes | None] = {}
    for e in ents or ():
        typ, off, ln = e[0], e[1], e[2]
        a = idx.get(off)
        if a is None:
            continue
        b = a
        while b < len(text) and pos16[b] < off + ln:
            b += 1
        if typ == "custom_emoji":
            custom[a] = e[3] if len(e) > 3 else None
            continue
        fl = _ENT_FLAG.get(typ, "")
        for i in range(a, b):
            for c in fl:
                if c not in styles[i]:
                    styles[i] += c
    return styles, custom


def _tokens(text: str, ents):
    """-> list of (kind, text, flags, extra): kind in 'w' word, 's' space, 'n' newline, 'e' emoji (extra = custom image bytes or None)."""
    styles, custom = _char_styles(text, ents)
    spans = {m.start(): m.end() for m in EMOJI_RE.finditer(text)}
    out, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if i in custom or i in spans:
            j = spans.get(i, i + 1)
            out.append(("e", text[i:j], styles[i], custom.get(i)))
            i = j
        elif ch == "\n":
            out.append(("n", "", "", None)); i += 1
        elif ch.isspace():
            out.append(("s", " ", styles[i], None)); i += 1
        else:
            j = i + 1
            while j < n and not text[j].isspace() and j not in spans and j not in custom and styles[j] == styles[i]:
                j += 1
            out.append(("w", text[i:j], styles[i], None)); i = j
    return out


class Fonts:
    """The font stacks of one scale: regular / bold / mono, all with the Hindi / Cyrillic / symbol fallbacks."""

    def __init__(self, size: int):
        self.size = size
        self.reg = Stack("Inter-Regular.otf", size)
        self.bold = Stack("Inter-SemiBold.otf", size, bold=True)
        self.mono = Stack("DejaVuSans.ttf", int(size * 0.88))

    def for_flags(self, fl: str) -> "Stack":
        return self.mono if "c" in fl else self.bold if "b" in fl else self.reg


def _layout(tokens, fonts: Fonts, maxw: int, max_lines: int):
    """Wrap tokens into lines. -> (lines, truncated); a line is [(token, width)]."""
    em = int(fonts.size * 1.15)
    lines, cur, w = [], [], 0
    trunc = False

    def width(tk):
        k, t, fl, ex = tk
        if k == "e":
            return em + int(fonts.size * 0.12) if (ex or _emoji_img(t, em) is not None) else 0
        return fonts.for_flags(fl).length(fonts.for_flags(fl).clean(t)) if t else 0

    def push_line():
        nonlocal cur, w
        while cur and cur[-1][0][0] == "s":
            cur.pop()
        lines.append(cur); cur, w = [], 0

    for tk in tokens:
        k, t, fl, ex = tk
        if k == "e" and not ex and _emoji_img(t, em) is None:       # no colour glyph (e.g. ♡ is text-only): draw it as a normal character
            k = "w"; tk = ("w", t, fl, ex)
        if k == "n":
            push_line(); continue
        if k == "s" and not cur:
            continue
        tw = width(tk)
        if k == "w":
            st = fonts.for_flags(fl)
            t = st.clean(t); tk = (k, t, fl, ex); tw = st.length(t)
            while tw > maxw and len(t) > 1:                       # a word longer than the line: break it
                cut = max(1, int(len(t) * maxw / tw))
                head, t = t[:cut], t[cut:]
                if cur:
                    push_line()
                cur.append(((k, head, fl, ex), st.length(head))); push_line()
                tk = (k, t, fl, ex); tw = st.length(t)
        if cur and w + tw > maxw and k != "s":
            push_line()
        cur.append((tk, tw)); w += tw
    if cur or not lines:
        push_line()
    if len(lines) > max_lines:
        lines, trunc = lines[:max_lines], True
        last = lines[-1]
        st = fonts.reg
        last.append((("w", "…", "", None), st.length("…")))
    return lines, trunc


def _draw_italic(im: Image.Image, st: "Stack", xy, text: str, fill, h: int) -> None:
    x, y = xy
    wd = int(st.length(text)) + h
    tmp = Image.new("RGBA", (wd, h), (0, 0, 0, 0))
    st.draw(ImageDraw.Draw(tmp), (h * 0.2, 0), text, fill)
    sh = 0.2
    tmp = tmp.transform(tmp.size, Image.AFFINE, (1, sh, -sh * h * 0.75, 0, 1, 0), Image.BICUBIC)
    im.alpha_composite(tmp, (int(x - h * 0.2), int(y)))


def _draw_lines(im: Image.Image, lines, fonts: Fonts, x0: int, y0: int, lh: int, fg, link, codebg) -> None:
    d = ImageDraw.Draw(im)
    em = int(fonts.size * 1.15)
    for li, line in enumerate(lines):
        x, y = x0, y0 + li * lh
        for (k, t, fl, ex), tw in line:
            if k == "e":
                img = _fit_image(ex, em) if ex else None
                img = img or _emoji_img(t, em)
                if img is not None:
                    im.alpha_composite(img, (int(x + (em - img.size[0]) / 2), int(y + (lh - img.size[1]) / 2)))
                x += tw
                continue
            if k == "s":
                x += tw
                continue
            st = fonts.for_flags(fl)
            col = link if "l" in fl else fg
            if "c" in fl:
                d.rounded_rectangle((x - 3, y + lh * 0.08, x + tw + 3, y + lh * 0.92), radius=8, fill=codebg)
            if "i" in fl:
                _draw_italic(im, st, (x, y + (lh - fonts.size) * 0.3), t, col, lh)
                d = ImageDraw.Draw(im)
            else:
                st.draw(d, (x, y + (lh - fonts.size) * 0.3), t, col)
            if "u" in fl or "l" in fl:
                d.line((x, y + lh * 0.86, x + tw, y + lh * 0.86), fill=col, width=max(1, fonts.size // 18))
            if "s" in fl:
                d.line((x, y + lh * 0.52, x + tw, y + lh * 0.52), fill=col, width=max(1, fonts.size // 18))
            x += tw


def _round(im: Image.Image, r: int) -> Image.Image:
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.size[0] - 1, im.size[1] - 1), radius=r, fill=255)
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    return out


def _media(data: bytes | None, max_w: int, max_h: int, crop: bool, play: bool, r: int) -> Image.Image | None:
    if not data:
        return None
    try:
        im = Image.open(io.BytesIO(data)).convert("RGBA")
    except Exception:
        return None
    if crop:
        side = min(im.size)
        l, t = (im.size[0] - side) // 2, (im.size[1] - side) // 2
        im = im.crop((l, t, l + side, t + side))
    k = min(max_w / im.size[0], max_h / im.size[1])
    im = im.resize((max(1, round(im.size[0] * k)), max(1, round(im.size[1] * k))), Image.LANCZOS)
    if play:
        d = ImageDraw.Draw(im)
        cx, cy, rad = im.size[0] // 2, im.size[1] // 2, max(18, min(im.size) // 7)
        ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        od.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(0, 0, 0, 140))
        od.polygon([(cx - rad // 3, cy - rad // 2), (cx - rad // 3, cy + rad // 2), (cx + rad // 2, cy)], fill=(255, 255, 255, 235))
        im = Image.alpha_composite(im, ov)
    return _round(im, r)


def _ellipsize(st: "Stack", text: str, width: int) -> str:
    text = " ".join(st.clean(text or "").split())
    if st.length(text) <= width:
        return text
    while text and st.length(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


def render(items: list[dict], bg: tuple[int, int, int] | None = None, reply: dict | None = None, max_lines: int = 20,
           scale: float = 1.0, crop_media: bool = False, fmt: str = "webp") -> bytes:
    """QuotLy-style quote: a transparent picture with one rounded bubble per message, the avatar beside the last bubble of each
    person, the name on top, then (inside the bubble) the reply, the media, the formatted text.
    item = {uid, name, avatar?, text, ents?: [(type, utf16_offset, utf16_length[, custom emoji image])],
            media?: {kind: photo|clip|sticker, img: bytes}, reply?: {name, text, img?}}
    `reply` (old argument) applies to the first item when that item has none. fmt: 'webp' | 'png'."""
    bg = bg or parse_color(DEFAULT_BG)
    dark = _lum(bg) <= 0.55
    fg = (245, 247, 250) if dark else (22, 24, 28)
    mute = (170, 178, 190) if dark else (95, 103, 115)
    link = (110, 185, 255) if dark else (28, 98, 190)
    codebg = (255, 255, 255, 34) if dark else (0, 0, 0, 30)
    scale = max(0.5, min(4.0, float(scale or 1.0)))
    S = lambda v: max(1, int(round(v * scale)))                        # noqa: E731
    fonts = Fonts(S(40))
    f_name = Stack("Inter-SemiBold.otf", S(34), bold=True)
    nfonts = Fonts(S(34))
    nfonts.reg = nfonts.bold                                          # names are always semi-bold (and may hold emoji)
    f_rep = Stack("Inter-Regular.otf", S(30))
    f_rep_b = Stack("Inter-SemiBold.otf", S(30), bold=True)
    PAD, AV, GAP, PIN, LH = S(28), S(84), S(14), S(26), S(52)
    inner_max = S(620)
    if reply and items and not items[0].get("reply"):
        items = [dict(items[0], reply=reply)] + list(items[1:])

    # ---- measure every message
    msgs = []
    budget = max_lines
    for n, it in enumerate(items):
        name = " ".join(str(it.get("name") or "").split()) or "User"
        nlines, _ = _layout(_tokens(name, []), nfonts, inner_max, 1)
        if not nlines or not any(tk[1].strip() for ln in nlines for tk, _w in ln):
            name = "User"
            nlines, _ = _layout(_tokens(name, []), nfonts, inner_max, 1)
        uid = it.get("uid") or name
        nxt = items[n + 1] if n + 1 < len(items) else None
        first = n == 0 or (items[n - 1].get("uid") or items[n - 1].get("name")) != uid
        last = nxt is None or (nxt.get("uid") or nxt.get("name")) != uid
        media = it.get("media") or {}
        kind = media.get("kind")
        text = (it.get("text") or "").strip()
        lines = []
        if text:
            lines, _ = _layout(_tokens(text, it.get("ents")), fonts, inner_max, max(1, min(budget, 14)))
            budget = max(2, budget - len(lines))
        img = None
        if kind == "sticker":
            img = _fit_image(media.get("img"), S(360))
        elif kind in ("photo", "clip") and media.get("img"):
            img = _media(media.get("img"), inner_max, S(420), crop_media, kind == "clip", S(18))
        rep = it.get("reply")
        rep_img = _fit_image(rep.get("img"), S(70)) if rep and rep.get("img") else None
        bare = kind == "sticker" and img is not None and not lines and not rep
        msgs.append(dict(it=it, name=name, nlines=nlines, nw=sum(tw for _, tw in nlines[0]) if nlines else 0, first=first, last=last, lines=lines, img=img, rep=rep, rep_img=rep_img, bare=bare))

    # ---- widths / heights
    for m in msgs:
        w = max([sum(tw for _, tw in ln) for ln in m["lines"]] or [0])
        if m["first"] and not m["bare"]:
            w = max(w, min(inner_max, int(m["nw"])))
        if m["img"] is not None:
            w = max(w, m["img"].size[0])
        rh = 0
        if m["rep"]:
            rtxt = _ellipsize(f_rep, m["rep"].get("text") or "…", S(420))
            rn = _ellipsize(f_rep_b, m["rep"].get("name") or "User", S(420))
            m["rep_t"], m["rep_n"] = rtxt, rn
            rw = S(18) + (m["rep_img"].size[0] + S(12) if m["rep_img"] else 0) + int(max(f_rep.length(rtxt), f_rep_b.length(rn)))
            w = max(w, rw)
            rh = max(S(30) * 2 + S(8), (m["rep_img"].size[1] if m["rep_img"] else 0)) + S(10)
        m["w"], m["rh"] = int(math.ceil(max(w, S(90)))), int(rh)
        h = PIN
        if m["first"] and not m["bare"]:
            h += S(44)
        h += (rh + S(8)) if rh else 0
        if m["img"] is not None:
            h += m["img"].size[1] + (S(10) if m["lines"] else 0)
        h += LH * len(m["lines"])
        h += PIN - (S(6) if m["lines"] else 0) if not m["bare"] else 0
        m["h"] = h if not m["bare"] else m["img"].size[1]
        m["bw"] = m["w"] + PIN * 2 if not m["bare"] else m["img"].size[0]

    Wc = PAD + AV + GAP + max(m["bw"] for m in msgs) + PAD
    Hc = PAD + sum(m["h"] + S(10) for m in msgs) + PAD - S(10)
    im = Image.new("RGBA", (Wc, Hc), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x0, y = PAD + AV + GAP, PAD
    bubble = bg + (255,)
    for m in msgs:
        name, it, h = m["name"], m["it"], m["h"]
        col = _name_color(name, bg)
        if m["bare"]:
            im.alpha_composite(m["img"], (x0, y))
        else:
            d.rounded_rectangle((x0, y, x0 + m["bw"], y + h), radius=S(34), fill=bubble)
            ty = y + PIN
            if m["first"]:
                _draw_lines(im, m["nlines"], nfonts, x0 + PIN, ty - S(4), S(44), col, col, codebg)
                d = ImageDraw.Draw(im)
                ty += S(44)
            if m["rep"]:
                rx, ry = x0 + PIN, ty
                d.rounded_rectangle((rx, ry, rx + S(6), ry + m["rh"] - S(10)), radius=S(3), fill=col)
                tx = rx + S(18)
                if m["rep_img"] is not None:
                    im.alpha_composite(_round(m["rep_img"], S(8)), (tx, ry))
                    tx += m["rep_img"].size[0] + S(12)
                f_rep_b.draw(d, (tx, ry), m["rep_n"], col)
                f_rep.draw(d, (tx, ry + S(34)), m["rep_t"], mute)
                ty += m["rh"] + S(8)
            if m["img"] is not None:
                im.alpha_composite(m["img"], (x0 + PIN, ty))
                ty += m["img"].size[1] + (S(10) if m["lines"] else 0)
            if m["lines"]:
                _draw_lines(im, m["lines"], fonts, x0 + PIN, ty, LH, fg, link, codebg)
            d = ImageDraw.Draw(im)
        if m["last"]:
            av = _circle(it.get("avatar"), name, AV, col)
            im.alpha_composite(av, (PAD, y + h - AV))
        y += h + S(10)

    max_side = 512 if fmt == "webp" else max(512, int(512 * min(scale, 2.5)))     # sticker: exactly 512; PNG/photo: sharper with s2
    fit = min(max_side / Wc, max_side / max(1, Hc))
    if fmt == "webp" or fit < 1.0:
        im = im.resize((max(1, int(Wc * fit)), max(1, int(Hc * fit))), Image.LANCZOS)
    buf = io.BytesIO()
    if fmt == "png":
        im.save(buf, "PNG", optimize=True)
    else:
        im.save(buf, "WEBP", quality=95, method=6)
    return buf.getvalue()
