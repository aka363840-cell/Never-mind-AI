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


def test_zero_key_tool_urls_are_encoded():
    assert T.weather_geocode_url("New York").endswith("name=New%20York&count=1")
    assert T.weather_url(19.07, 72.87).endswith("latitude=19.07&longitude=72.87&current_weather=true")
    assert T.wiki_url("Ada Lovelace").endswith("/Ada_Lovelace")
    assert T.wiki_url("C++").endswith("/C%2B%2B")
    assert T.qr_url("a b&c").endswith("data=a%20b%26c")
    assert T.jina_url("https://example.com/a b") == "https://r.jina.ai/https://example.com/a%20b"


def test_weather_text_has_temperature_and_wind():
    t = T.weather_text({"name": "Mumbai", "admin": "Maharashtra", "country": "India", "temperature": 28.4, "windspeed": 12.3, "weathercode": 2})
    assert "Mumbai" in t and "28.4" in t and "12.3" in t and "Partly cloudy" in t and "Wind" in t


def test_wiki_text_has_extract_and_source_link():
    t = T.wiki_text({"title": "Ada Lovelace", "extract": "Mathematician.", "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Ada_Lovelace"}}})
    assert "Ada Lovelace" in t and "Mathematician." in t and "wikipedia.org" in t
    assert T.wiki_text({"title": "x"}) is None and T.wiki_text(None) is None


def test_read_text_cleanup_and_chunks():
    assert T.clean_reader_text("Title: X\nURL Source: y\n\nMarkdown Content:\nHello") == "Hello"
    text = "a" * 9000
    parts = T.chunks(text, 4000)
    assert [len(p) for p in parts] == [4000, 4000, 1000]
    assert "".join(parts) == text
    assert T.chunks("", 4000) == []


def test_valid_http_url():
    assert T.valid_http_url("https://example.com/a?b=1")
    assert T.valid_http_url("http://example.com")
    assert not T.valid_http_url("example.com")
    assert not T.valid_http_url("ftp://example.com")
    assert not T.valid_http_url("https://example.com/a b")


def test_shortener_and_tts_helpers():
    assert T.shorten_url("https://example.com/a b").endswith("url=https%3A%2F%2Fexample.com%2Fa%20b")
    assert T.tts_url("Hello world").endswith("tl=en&q=Hello%20world")
    assert T.is_short_link("https://is.gd/abc") and T.is_short_link("http://is.gd/abc")
    assert not T.is_short_link("https://example.com")
    assert T.is_mp3(b"\xff\xf3\x84\xc4") and T.is_mp3(b"ID3xxxx")
    assert not T.is_mp3(b"<html>") and not T.is_mp3(b"")
    assert [len(p) for p in T.chunks("a" * 450, 200)] == [200, 200, 50]
