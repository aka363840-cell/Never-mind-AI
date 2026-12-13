"""Code 128 barcode as a PNG - local, Pillow only (no python-barcode, no API). Code C for long digit strings, otherwise Code B (ASCII 32-126)."""
from __future__ import annotations

import io

_P = ("212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 123122 123221 223211 221132 "
      "221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 "
      "231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 "
      "314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 "
      "111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 "
      "114131 311141 411131 211412 211214 211232").split()
PATTERNS = _P + ["2331112"]                                   # 106 = STOP
START_B, START_C = 104, 105
MAX_LEN = 60


def encode(data: str) -> list[int]:
    """Symbol values incl. start, checksum and stop. Raises ValueError for text Code 128 cannot hold."""
    if not data or len(data) > MAX_LEN:
        raise ValueError("empty or too long")
    if data.isdigit() and len(data) >= 4:
        vals = [START_C]
        body = data if len(data) % 2 == 0 else data[:-1]
        vals += [int(body[i:i + 2]) for i in range(0, len(body), 2)]
        if len(data) % 2:                                    # odd count: finish the last digit in Code B
            vals += [100, ord(data[-1]) - 32]                # 100 = CODE B (in set C)
    else:
        if any(not 32 <= ord(c) <= 126 for c in data):
            raise ValueError("only plain letters, digits and symbols")
        vals = [START_B] + [ord(c) - 32 for c in data]
    chk = vals[0]
    for i, v in enumerate(vals[1:], 1):
        chk += i * v
    return vals + [chk % 103, 106]


def modules(vals: list[int]) -> list[int]:
    """Bar/space widths, starting with a bar."""
    return [int(c) for v in vals for c in PATTERNS[v]]


def render(data: str, module: int = 3, height: int = 160, label: bool = True) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    widths = modules(encode(data))
    quiet = 10 * module
    w = sum(widths) * module + 2 * quiet
    txt_h = 34 if label else 0
    img = Image.new("RGB", (w, height + txt_h + 20), "white")
    d = ImageDraw.Draw(img)
    x = quiet
    for i, n in enumerate(widths):
        if i % 2 == 0:
            d.rectangle([x, 10, x + n * module - 1, 10 + height], fill="black")
        x += n * module
    if label:
        try:
            f = ImageFont.load_default(size=22)
        except TypeError:
            f = ImageFont.load_default()
        tw = d.textlength(data, font=f)
        d.text(((w - tw) / 2, height + 16), data, fill="black", font=f)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()
