from utils import fonts as F


def test_many_styles_and_known_letters():
    assert len(F.STYLES) >= 45 and len({n for n, _ in F.STYLES}) == len(F.STYLES)
    st = {n: s for n, s in F.STYLES}
    assert F.apply(st["Bold"], "Ab1") == "𝐀𝐛𝟏"
    assert F.apply(st["Script"], "BHe") == "ℬℋℯ"          # letters that live outside the math block
    assert F.apply(st["Fraktur"], "CZ") == "ℭℨ"
    assert F.apply(st["Double-struck"], "NR1") == "ℕℝ𝟙"
    assert F.apply(st["Upside down"], "ab") == "qɐ"        # reversed and flipped
    assert F.apply(st["Underline"], "ab") == "a̲b̲"
    assert F.apply(st["Brackets"], "hi") == "【hi】"


def test_messages_stay_under_telegram_limit():
    for text in ("a", "Hello Ella " * 5, "𝐇" * 60, "ñ" * 60):
        msgs = F.render_all(text)
        assert msgs and all(len(m.encode("utf-16-le")) // 2 <= 4096 for m in msgs), text
        assert sum(m.count(":\n") for m in msgs) >= len(F.STYLES)
