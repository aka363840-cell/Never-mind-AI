from ai.routing import extract_facts, is_hard, memory_line, order_models, pack, unpack

M = ["gemini-3.1-flash-lite", "gemini-flash-latest", "gemini-flash-lite-latest"]


def test_short_chat_is_not_hard_and_keeps_order():
    assert not is_hard("hi kaise ho")
    assert order_models(M, False) == M


def test_hard_question_puts_stronger_model_first():
    assert is_hard("explain how photosynthesis works in detail please")
    assert order_models(M, True) == ["gemini-flash-latest", "gemini-3.1-flash-lite", "gemini-flash-lite-latest"]


def test_memory_roundtrip():
    f = extract_facts("my name is ravi and I like cricket.")
    assert f["name"] == "Ravi" and f["likes"].startswith("cricket")
    assert unpack(pack(f)) == f
    assert "Ravi" in memory_line(f) and memory_line({}) == ""
    assert extract_facts("hello there") == {}
