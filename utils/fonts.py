"""Fancy-text styles for /font (pure Unicode letter swaps, no network, no fonts to install)."""
from __future__ import annotations

_UP, _LO, _DG = "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz", "0123456789"


def block(upper: int, lower: int | None = None, digits: int | None = None, fix: dict[str, str] | None = None) -> dict[str, str]:
    """Letters from a Unicode math block; `fix` holds the letters that live elsewhere in Unicode (script H, fraktur C ...)."""
    t = {chr(65 + i): chr(upper + i) for i in range(26)}
    t.update({chr(97 + i): chr((upper if lower is None else lower) + i) for i in range(26)})
    if digits is not None:
        t.update({str(i): chr(digits + i) for i in range(10)})
    t.update(fix or {})
    return t


def pairs(lower: str, upper: str | None = None, digits: str | None = None) -> dict[str, str]:
    """26 replacement letters (and optionally 10 digits) given as strings."""
    lo = list(lower)
    assert len(lo) == 26, lower
    up = list(upper) if upper else lo
    assert len(up) == 26, upper
    t = {c: lo[i] for i, c in enumerate(_LO)}
    t.update({c: up[i] for i, c in enumerate(_UP)})
    if digits:
        assert len(digits) == 10
        t.update({c: digits[i] for i, c in enumerate(_DG)})
    return t


def combine(mark: str) -> dict[str, str]:
    return {c: c + mark for c in _UP + _LO + _DG}


_SCRIPT = {"B": "ℬ", "E": "ℰ", "F": "ℱ", "H": "ℋ", "I": "ℐ", "L": "ℒ", "M": "ℳ", "R": "ℛ", "e": "ℯ", "g": "ℊ", "o": "ℴ"}
_FRAKTUR = {"C": "ℭ", "H": "ℌ", "I": "ℑ", "R": "ℜ", "Z": "ℨ"}
_DOUBLE = {"C": "ℂ", "H": "ℍ", "N": "ℕ", "P": "ℙ", "Q": "ℚ", "R": "ℝ", "Z": "ℤ"}
_SMALL_CAPS = pairs("ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ")
_SUPER = pairs("ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖqʳˢᵗᵘᵛʷˣʸᶻ", "ᴬᴮᶜᴰᴱᶠᴳᴴᴵᴶᴷᴸᴹᴺᴼᴾQᴿˢᵀᵁⱽᵂˣʸᶻ", "⁰¹²³⁴⁵⁶⁷⁸⁹")
_SUB = pairs("ₐbcdₑfgₕᵢⱼₖₗₘₙₒₚqᵣₛₜᵤᵥwₓyz", None, "₀₁₂₃₄₅₆₇₈₉")
_FLIP = pairs("ɐqɔpǝɟƃɥᴉɾʞlɯuodbɹsʇnʌʍxʎz", "∀ꓭƆꓷƎℲ⅁HIſꓘ˥WNOԀꝹꓤSꓕ∩ΛMX⅄Z", "0ƖᄅƐㄣϛ9ㄥ86")
_MIRROR = pairs("ɒdɔbɘꟻɡʜiꞁʞlmᴎoqpɿꙅƚυvwxʏƨ", "AᗺƆᗡƎꟻGHIႱꓘ⅃MᴎOꟼpЯꙄTUVWXYƧ")
_CANADIAN = pairs("ᗩᗷᑕᗪᗴᖴǤᕼIᒍKᒪᗰᑎOᑭᑫᖇᔕTᑌᐯᗯ᙭Ꭹᘔ")
_ASIAN = pairs("卂乃匚刀乇下厶卄工丁长乚从ん口尸㔿尺丂丅凵リ山乂丫乙")
_ROUND2 = pairs("αв¢∂єƒgнιנкℓмησρqяѕтυνωχуz", "ΔβĆĐЄƑǤĦƗĴҚŁΜŊΘƤQЯŚƬЦVШЖҮŹ")
_REGIONAL = {c: chr(0x1F1E6 + i) + "​" for i, c in enumerate(_UP)}
_REGIONAL.update({c: chr(0x1F1E6 + i) + "​" for i, c in enumerate(_LO)})
_NEG_SQUARE = {**{c: chr(0x1F170 + i) for i, c in enumerate(_UP)}, **{c: chr(0x1F170 + i) for i, c in enumerate(_LO)}}
_DOUBLE_DIGITS = {str(i): chr(0x1D7D8 + i) for i in range(10)}
_ENCLOSED_DIGITS = {str(i): chr(0x24EA if i == 0 else 0x245F + i) for i in range(10)}


def _spaced(text: str) -> str:
    return " ".join(text)


# (name, table-or-function). A function gets the whole text.
STYLES: list[tuple[str, object]] = [
    ("Bold", block(0x1D400, 0x1D41A, 0x1D7CE)),
    ("Italic", block(0x1D434, 0x1D44E, None, {"h": "ℎ"})),
    ("Bold italic", block(0x1D468, 0x1D482)),
    ("Script", block(0x1D49C, 0x1D4B6, None, _SCRIPT)),
    ("Bold script", block(0x1D4D0, 0x1D4EA)),
    ("Fraktur", block(0x1D504, 0x1D51E, None, _FRAKTUR)),
    ("Bold fraktur", block(0x1D56C, 0x1D586)),
    ("Double-struck", {**block(0x1D538, 0x1D552, 0x1D7D8), **_DOUBLE}),
    ("Sans", block(0x1D5A0, 0x1D5BA, 0x1D7E2)),
    ("Sans bold", block(0x1D5D4, 0x1D5EE, 0x1D7EC)),
    ("Sans italic", block(0x1D608, 0x1D622)),
    ("Sans bold italic", block(0x1D63C, 0x1D656)),
    ("Monospace", block(0x1D670, 0x1D68A, 0x1D7F6)),
    ("Circled", {**block(0x24B6, 0x24D0), **_ENCLOSED_DIGITS}),
    ("Negative circled", block(0x1F150)),
    ("Squared", block(0x1F130)),
    ("Negative squared", _NEG_SQUARE),
    ("Parenthesized", block(0x1F110, 0x249C)),
    ("Fullwidth", block(0xFF21, 0xFF41, 0xFF10)),
    ("Small caps", _SMALL_CAPS),
    ("Superscript", _SUPER),
    ("Subscript", _SUB),
    ("Upside down", lambda t: "".join(_FLIP.get(c, c) for c in reversed(t))),
    ("Mirror", lambda t: "".join(_MIRROR.get(c, c) for c in reversed(t))),
    ("Canadian", _CANADIAN),
    ("Asian", _ASIAN),
    ("Cool round", _ROUND2),
    ("Dotted above", combine("\u0307")),
    ("Regional flags", _REGIONAL),
    ("Underline", combine("̲")),
    ("Double underline", combine("̳")),
    ("Strikethrough", combine("̶")),
    ("Slash through", combine("̸")),
    ("Overline", combine("̅")),
    ("Dotted below", combine("̣")),
    ("Wavy", combine("̰")),
    ("Bubbles above", combine("͜")),
    ("Spaced", _spaced),
    ("Wide dots", lambda t: "·".join(t)),
    ("Stars", lambda t: "★彡 " + t + " 彡★"),
    ("Wings", lambda t: "꧁༺ " + t + " ༻꧂"),
    ("Brackets", lambda t: "【" + t + "】"),
    ("Corners", lambda t: "『" + t + "』"),
    ("Sparkles", lambda t: "✧･ﾟ: *✧･ﾟ:* " + t + " *:･ﾟ✧*:･ﾟ✧"),
    ("Hearts", lambda t: "♡ " + t + " ♡"),
    ("Wave line", lambda t: "•°¯`•• " + t + " ••´¯°•"),
    ("Arrows", lambda t: "▶ " + t + " ◀"),
    ("Bold script hearts", lambda t: "💗 " + "".join(STYLES_BY_NAME["Bold script"].get(c, c) for c in t) + " 💗"),
]
STYLES_BY_NAME: dict[str, dict[str, str]] = {n: t for n, t in STYLES if isinstance(t, dict)}


def apply(style: object, text: str) -> str:
    return style(text) if callable(style) else "".join(style.get(c, c) for c in text)       # type: ignore[union-attr]


def render_all(text: str, limit: int = 3900) -> list[str]:
    """Every style for `text`, split into messages that stay under Telegram's limit (UTF-16 units)."""
    msgs, cur, size = [], [], 0
    for name, style in STYLES:
        block_txt = f"{name}:\n{apply(style, text)}"
        n = len(block_txt.encode("utf-16-le")) // 2 + 2
        if cur and size + n > limit:
            msgs.append("\n\n".join(cur))
            cur, size = [], 0
        cur.append(block_txt)
        size += n
    if cur:
        msgs.append("\n\n".join(cur))
    return msgs
