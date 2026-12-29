from game import charades as C


def test_matching():
    assert C.matches("is it an Elephant?", "elephant") and C.matches("elephants!!", "elephant")
    assert C.matches("ICE-CREAM", "ice cream") and C.matches("I think ice   cream", "ice cream")
    assert not C.matches("elephan", "elephant") and not C.matches("the cat sat", "cats a") and not C.matches("catalog", "cat")


def test_words_and_pick():
    assert len(C.WORDS) > 150 and len(set(C.WORDS)) == len(C.WORDS)
    assert all(w == w.lower() and C.norm(w) == w for w in C.WORDS)
    assert C.pick(set(C.WORDS[:-1])) == C.WORDS[-1]


def test_wordly_hack_endgame_filter_ignores_other_games():
    """/endgame of Wordly/Hack must not swallow /endgame while Charades / Word Chain / ... run (their own handlers come after it)."""
    import ast, pathlib
    src = pathlib.Path(__file__).resolve().parent.parent.joinpath("handlers", "wordgames.py").read_text()
    cls = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ClassDef) and n.name == "_HasGame")
    assert '("wordly", "hack")' in ast.get_source_segment(src, cls)


def test_custom_word_from_the_host():
    assert C.clean_custom("  Ice   Cream ") == "ice cream" and C.clean_custom("Chhota Bheem") == "chhota bheem"
    assert C.clean_custom("a") is None and C.clean_custom("hi!!") is None and C.clean_custom("x" * 41) is None and C.clean_custom("   ") is None
    assert C.matches("it is ice cream!", C.clean_custom("Ice Cream"))
