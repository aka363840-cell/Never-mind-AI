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


def test_free_info_tool_urls():
    assert T.air_url(19.07, 72.88).startswith("https://air-quality-api.open-meteo.com/")
    assert "daily=sunrise,sunset" in T.sun_url(19.07, 72.88)
    assert T.crypto_search_url("btc").endswith("query=btc")
    assert "ids=bitcoin" in T.crypto_price_url("bitcoin")
    assert T.country_list_url().startswith("https://api.worldbank.org/")
    assert "SP.POP.TOTL" in T.country_indicator_url("IND", "SP.POP.TOTL")
    assert T.pokemon_url("Mr Mime").endswith("/mr-mime")
    assert T.book_url("atomic habits").endswith("q=atomic%20habits&limit=1")
    assert T.recipe_url("pasta").endswith("s=pasta")
    assert T.earthquake_url().endswith("all_day.geojson")


def test_onthisday_and_drug_formatters():
    assert T.onthisday_url(12, 6).endswith("/selected/12/06")
    text = T.onthisday_text("06 December", [{
        "year": 1992,
        "text": "The Babri <b>Masjid</b> in Ayodhya was demolished.",
        "pages": [{"content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Babri_Masjid"}}}],
    }])
    assert "1992" in text and "Babri" in text and "wikipedia.org" in text
    assert "<b>Masjid</b>" not in text
    assert T.onthisday_text("06 December", []) is None

    drug = T.drug_text({
        "openfda": {"brand_name": ["TYLENOL Extra Strength"], "generic_name": ["ACETAMINOPHEN"]},
        "active_ingredient": ["Acetaminophen 500 mg"],
        "purpose": ["Pain reliever/fever reducer"],
        "warnings": ["Liver warning: this product contains acetaminophen."],
        "indications_and_usage": ["Temporarily relieves minor aches and pains."],
    })
    assert "TYLENOL" in drug and "ACETAMINOPHEN" in drug and "Active ingredients" in drug
    assert "Purpose" in drug and "FDA warning" in drug and "Usage" in drug and "OpenFDA" in drug
    assert T.drug_text({}) is None


def test_free_info_tool_formatters():
    air = T.air_text({"name": "Mumbai", "admin": "Maharashtra", "country": "India",
                      "current": {"us_aqi": 83, "european_aqi": 52, "pm2_5": 36.1, "pm10": 43.9},
                      "units": {"pm2_5": "μg/m³", "pm10": "μg/m³"}, "time": "2026-12-13T23:30"})
    assert "Mumbai" in air and "Moderate" in air and "PM2.5" in air

    sun = T.sun_text({"name": "Mumbai", "country": "India", "date": "2026-12-13",
                      "sunrise": "2026-12-13T07:02", "sunset": "2026-12-13T18:02"})
    assert "07:02" in sun and "11h 00m" in sun

    clock = T.clock_text({"name": "Mumbai", "country": "India", "timezone": "Asia/Kolkata",
                          "local": "23:59", "date": "Sun, 13 Dec 2026", "utc": "18:29", "offset": "UTC+05:30"})
    assert "23:59" in clock and "Asia/Kolkata" in clock

    crypto = T.crypto_text({"id": "bitcoin", "name": "Bitcoin", "symbol": "BTC", "price": 48015,
                            "change": 0.7, "market_cap": 966_270_000_000})
    assert "Bitcoin" in crypto and "$48,015.00" in crypto and "+0.70%" in crypto

    country = T.country_text({"name": "India", "iso2": "IN", "capital": "New Delhi", "region": "South Asia",
                              "income": "Lower middle income", "population": 1_463_865_525, "pop_year": "2025",
                              "area": 3_287_263, "area_year": "2024"})
    assert "India" in country and "New Delhi" in country and "1,463,865,525" in country

    poke = T.pokemon_text({"id": 25, "name": "pikachu", "types": ["electric"], "height_m": 0.4, "weight_kg": 6.0,
                           "abilities": [("static", False), ("lightning-rod", True)],
                           "stats": {"hp": 35, "attack": 55}, "total": 90})
    assert "Pikachu" in poke and "#025" in poke and "Lightning Rod (hidden)" in poke

    anime = T.anime_text({"title": "Naruto", "year": 2002, "score": 80, "episodes": 220, "status": "FINISHED",
                          "genres": ["Action"], "description": "A ninja story.", "url": "https://anilist.co/anime/20"})
    assert "Naruto" in anime and "220 episodes" in anime and "Finished" in anime

    book = T.book_text({"title": "Atomic Habits", "authors": ["James Clear"], "year": 2016,
                        "pages": 320, "url": "https://openlibrary.org/works/OL1W"})
    assert "Atomic Habits" in book and "James Clear" in book and "320 pages" in book

    recipe = T.recipe_text({"name": "Pasta", "category": "Italian", "area": "Italy",
                            "ingredients": ["200 g pasta", "1 cup sauce"], "instructions": "Boil.\nServe.",
                            "url": "https://www.themealdb.com/meal/1"})
    assert "Pasta" in recipe and "Ingredients" in recipe and "Boil." in recipe

    quake = T.earthquake_text({"count": 2, "quakes": [{"mag": 5.2, "place": "Somewhere", "time": "13 Dec 2026 18:00 UTC"}]})
    assert "Somewhere" in quake and "M 5.2" in quake and "Total" in quake
