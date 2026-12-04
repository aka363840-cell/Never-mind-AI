from utils import toolsfmt as T


def test_parse_convert():
    assert T.parse_convert("1 usd inr") == (1.0, "USD", "INR")
    assert T.parse_convert("1 USD to INR") == (1.0, "USD", "INR")
    assert T.parse_convert("2.5usd eur") == (2.5, "USD", "EUR")
    assert T.parse_convert("1,000 usd inr")[0] == 1000
    for bad in ("", "x", "1 usd", "-1 usd inr", "usd inr 1", "1 dollar rupee"):
        assert T.parse_convert(bad) is None


def test_convert_text_matches_example():
    assert "1.0 USD = 75.505 INR" in T.convert_text(1, "USD", "INR", 75.505)


def test_meaning_text():
    d = [{"word": "hi", "phonetic": "/haɪ/", "meanings": [{"partOfSpeech": "noun", "definitions": [{"definition": "a greeting", "example": "say hi"}], "synonyms": ["hello"]}]}]
    t = T.meaning_text("hi", d)
    assert "a greeting" in t and "hello" in t and "noun" in t
    assert T.meaning_text("x", []) is None


def test_language_names():
    from utils.langs import resolve
    assert resolve("Hindi") == "hi" and resolve("odia") == "or" and resolve("oriya") == "or" and resolve("pt-br") == "pt"
    assert resolve("xx") is None and resolve("") is None


def test_insta_url():
    from utils.insta import find_url
    assert find_url("see https://www.instagram.com/reel/Cabc123_x/?igsh=1 ok") == "https://www.instagram.com/reel/Cabc123_x/"
    assert find_url("https://instagram.com/p/AbC-1/") == "https://instagram.com/p/AbC-1/"
    assert find_url("https://example.com/reel/x") is None and find_url("") is None


def test_wiktionary_answer_is_formatted_like_the_dictionary_one():
    import pytest
    pytest.importorskip("aiohttp")
    from services import webtools
    e = webtools._wiktionary_to_entries("run", {"en": [{"partOfSpeech": "Verb", "definitions": [{"definition": "To <a>move</a> fast &amp; far", "examples": ["I run daily"]}]}]})
    t = T.meaning_text("run", e)
    assert "To move fast &amp; far" in t and "verb" in t and "I run daily" in t
    assert webtools._wiktionary_to_entries("x", {"title": "Not found."}) is None
