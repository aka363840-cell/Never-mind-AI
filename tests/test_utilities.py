"""/convert units, Code 128 barcode, /uv /forecast /news formatting, /pdf /resize helpers (no network)."""
import io
import sys
import types

from PIL import Image

from utils import barcode128 as B, units as U, utilfmt as F, toolsfmt as TF


def test_units():
    assert U.text(*U.parse("10 km to mi")) == "📏 <b>10 km = 6.2137 mi</b>"
    assert "37.7778 °C" in U.text(*U.parse("100 f c"))
    assert "86 °F" in U.text(*U.parse("30 c to f"))
    assert "1,024 MB" in U.text(*U.parse("1 gb mb"))
    assert "43,560 ft²" in U.text(*U.parse("1 acre sqft"))
    assert U.text(10, "km", "kg") is None                  # different kinds
    assert U.find_unit("usd") is None and U.find_unit("inr") is None     # money stays with the currency converter
    assert U.parse("1 usd inr") == (1.0, "usd", "inr")


def test_code128():
    P = B.PATTERNS
    assert len(P) == 107 and len(set(P)) == 107 and all(sum(map(int, p)) == 11 for p in P[:106])
    assert B.encode("PJJ123C")[-2] == 879 % 103
    assert B.encode("12345")[:5] == [105, 12, 34, 100, 21]
    for bad in ("", "é", "x" * 61):
        try:
            B.encode(bad)
            assert False
        except ValueError:
            pass
    im = Image.open(io.BytesIO(B.render("HELLO123")))
    assert im.format == "PNG" and im.size[0] > 200


def test_weather_and_news_text():
    assert "UV index - Mumbai" in F.uv_text("Mumbai", {"daily": {"uv_index_max": [6.1]}}) and "High" in F.uv_text("x", {"daily": {"uv_index_max": [6.1]}})
    assert F.uv_text("x", {}) is None
    rss = b"<rss><channel><item><title>A &amp; B</title><link>https://x.test/1</link></item><item><title>bad</title><link>javascript:1</link></item></channel></rss>"
    items = F.parse_rss(rss)
    assert items == [("A & B", "https://x.test/1")]
    assert "A &amp; B" in F.news_text("cricket", items)
    assert F.parse_rss(b"not xml") == [] and F.news_text("x", []) is None


def test_pdf_and_resize_helpers():
    for name in ("aiogram", "aiogram.filters", "aiogram.types", "services", "services.webtools", "services.kv"):
        pass
    try:
        from handlers import utilities as H
    except Exception:                                    # aiogram is not installed in the sandbox
        import pytest
        pytest.skip("aiogram missing")
    buf = io.BytesIO()
    Image.new("RGBA", (300, 200), (255, 0, 0, 128)).save(buf, "PNG")
    pdf = H._to_pdf([buf.getvalue(), buf.getvalue()])
    assert pdf.startswith(b"%PDF") and pdf.count(b"/Type /Page") >= 2
    out, old, new = H._shrink(buf.getvalue(), 100)
    assert old == (300, 200) and new == (100, 67) and out[:2] == b"\xff\xd8"


def test_live_fun_parsers():
    assert F.parse_fact({"text": "Honey never spoils &amp; lasts."}) == "Honey never spoils & lasts."
    assert F.parse_fact({"fact": "Cats have five toes on their front paws."}).startswith("Cats have")
    assert F.parse_fact({"facts": ["Dogs have three eyelids."]}).startswith("Dogs have")
    assert F.parse_fact({"extract": "A short random encyclopedia summary."}).startswith("A short")
    assert F.parse_fact({}) is None and F.parse_fact(None) is None and F.parse_fact({"text": "hi"}) is None
    assert F.parse_riddle({"riddle": "What has keys but cannot open locks?", "answer": "A piano"}) == ("What has keys but cannot open locks?", "A piano")
    assert F.parse_riddle({"riddle": "What has keys but cannot open locks?", "answer": "x" * 250}) == ("What has keys but cannot open locks?", "x" * 250)
    assert F.parse_riddle({"riddle": "What has keys but cannot open locks?", "answer": "x" * 550}) is None
    assert F.parse_riddle([]) is None
    ok = {"data": {"horoscope_data": "Today you will find a calm moment in a busy day, so use it well."}}
    assert F.parse_horoscope(ok).startswith("Today you will")
    assert F.parse_horoscope({"data": None}) is None and F.parse_horoscope(None) is None


def test_live_truth_dare_joke_advice_parsers():
    assert F.parse_truth_dare({"question": "What is your biggest fear?"}) == "What is your biggest fear?"
    assert F.parse_truth_dare({}) is None
    assert F.parse_joke({"setup": "Why did the chicken cross?", "punchline": "To get across."}) == "Why did the chicken cross?\n\nTo get across."
    assert F.parse_joke({"setup": "x"}) is None
    assert F.parse_advice({"slip": {"advice": "Smile more than you cry."}}) == "Smile more than you cry." and F.parse_advice(None) is None


def test_live_compliment_roast_and_dad_joke_parsers():
    assert F.parse_compliment({"compliment": "Your laugh makes the whole room brighter."}).startswith("Your laugh")
    assert F.parse_compliment([{"compliment": "You make hard days feel lighter."}]).startswith("You make")
    assert F.parse_compliment({"affirmation": "You are a capable human"}).startswith("You are")
    assert F.parse_compliment({}) is None
    assert F.parse_roast({"insult": "You are as slow as a sleepy snail."}).startswith("You are")
    assert F.parse_roast({}) is None
    assert F.parse_roast_text("You are as messy as a toddler's art table.").startswith("You are")
    assert F.parse_roast_text("short") is None
    assert F.parse_joke({"id": "abc", "joke": "I only know 25 letters of the alphabet.", "status": 200}).startswith("I only")
    assert F.parse_joke({"value": "Chuck Norris counted to infinity, twice."}).startswith("Chuck")
    assert F.parse_quote({"quote": {"content": "If you're going through hell, keep going."}}).startswith("If you're")
    assert F.parse_quote({"quote": "Style is genderless"}).startswith("Style")
    assert F.parse_quote({}) is None
    assert F.parse_horoscope_alt({"horoscope": "NEW"}) is None
    html = '<div class="main-horoscope"><p><strong>Dec 14, 2026</strong> - Today brings a calm and steady mood, so use it well.</p></div>'
    assert F.parse_horoscope_html(html).startswith("Dec 14")
    assert F.parse_horoscope_html("<html>no horoscope here</html>") is None
    ganesha = '<div><p><p>You may feel busy today, so protect your energy and rest well.</p><p>Keep a calm mind.</p></p></div>'
    assert F.parse_horoscope_ganesha(ganesha).startswith("You may")
    assert F.parse_horoscope_ganesha("<html>no horoscope here</html>") is None


def test_live_trivia_and_wyr_parsers():
    opentdb = {"response_code": 0, "results": [{
        "question": "What&#039;s the capital of France?", "correct_answer": "Paris",
        "incorrect_answers": ["Lyon", "Marseille", "Nice"]}]}
    assert F.parse_trivia_opentdb(opentdb) == ("What's the capital of France?", ["Paris", "Lyon", "Marseille", "Nice"], 0)
    assert F.parse_trivia_opentdb({"response_code": 1}) is None
    assert F.parse_trivia_opentdb({"response_code": 0, "results": []}) is None
    alt = [{"question": {"text": "Which planet is closest to the Sun?"}, "correctAnswer": "Mercury",
            "incorrectAnswers": ["Venus", "Earth", "Mars"]}]
    assert F.parse_trivia_alt(alt) == ("Which planet is closest to the Sun?", ["Mercury", "Venus", "Earth", "Mars"], 0)
    assert F.parse_trivia_alt([]) is None
    assert F.parse_wyr({"question": "Would you rather be able to fly or turn invisible?"}) == ("be able to fly", "turn invisible")
    assert F.parse_wyr({"question": "Would you rather be able to breathe underwater or fly?", "translations": {"de": "x"}}) == ("be able to breathe underwater", "fly")
    assert F.parse_wyr({"question": "No choice here"}) is None
    assert F.parse_wyr({}) is None


def test_live_text_has_no_word_filter_and_joke_shapes():
    assert F.parse_advice({"slip": {"advice": "Don't let the bastards grind you down."}}) == "Don't let the bastards grind you down."
    assert F.parse_truth_dare({"question": "Kiss the person on your left"}) == "Kiss the person on your left"
    assert F.parse_joke({"type": "single", "joke": "I told my wife she drew her eyebrows too high."}).startswith("I told")
    assert F.parse_joke({"type": "twopart", "setup": "Why did the cow?", "delivery": "To get to the udder side."}) == "Why did the cow?\n\nTo get to the udder side."
    assert F.parse_joke({"error": True, "type": "single", "joke": "x" * 20}) is None
    assert F.parse_horoscope_alt({"horoscope": "You will have a calm and steady day with good news in the evening."})


def test_horoscope_new_api_shape_and_riddle_flow_source():
    d = {"data": {"date": "2026-12-13", "sign": "Leo", "horoscope": "Leos may find themselves drawn to new friends today and enjoy a warm evening."}}
    assert F.parse_horoscope(d).startswith("Leos may")
    import os
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "handlers", "arcade.py"), encoding="utf-8").read()
    assert '_riddle_text(idx, _timer_line(RIDDLE_SECONDS)), None, reply)' in src and "_reveal_later" in src and "RIDDLE_SECONDS = 30" in src
    assert "_reveal_later" in src and "RIDDLE_SECONDS = 30" in src and "async def riddle_run(m: Message) -> bool:\n    \"\"\"Nobody is told right or wrong" in src


def test_news_summaries_and_wiki_full_chunks():
    rss = (b"<rss><channel><item><title>Cricket win</title>"
           b"<link>http://www.bing.com/news/apiclick.aspx?url=https%3a%2f%2fexample.com%2fstory</link>"
           b"<description>India won by five wickets.</description>"
           b"<pubDate>Sun, 13 Dec 2026 18:00:00 GMT</pubDate></item></channel></rss>")
    items = F.parse_news(rss)
    assert items[0]["link"] == "https://example.com/story"
    assert items[0]["summary"] == "India won by five wickets."
    assert "India won by five wickets." in F.news_text("cricket", items)
    parts = TF.wiki_full_chunks({"title": "Test", "extract": "A" * 9000,
                                "url": "https://en.wikipedia.org/wiki/Test"})
    assert len(parts) >= 3 and all(len(p) <= 4000 for p in parts)
    assert "Read on Wikipedia" in parts[-1]
    assert TF.wiki_full_chunks({"title": "x", "extract": ""}) is None


def test_paging_store_and_news_page_header():
    import asyncio
    from utils import paging
    async def run():
        token = await paging.store("test", ["one", "two"])
        assert await paging.load("test", token) == ["one", "two"]
        assert await paging.load("test", "missing") is None
    asyncio.run(run())
    assert "(2/3)" in F.news_text("x", [("Title", "https://example.com")], 1, 3)

def test_math_question_detector():
    from utils import mathq as M
    yes = ["@bot integrate sin(x)^2 dx", "solve 2x+3=7", "find the derivative of x^3 + 2x", "ella sin(2x) = cos(x) find all x", "@bot x^2-5x+6=0", "limit of sin x / x as x->0"]
    no = ["how are you", "i will solve my problem tomorrow", "kya haal hai", "@bot tell me a joke", "I sin every day", "what is your name 123"]
    for t in yes:
        assert M.is_math_question(t), t
    for t in no:
        assert not M.is_math_question(t), t
    assert M.strip_tag("@ItzElla_AI_Bot solve x+1=2") == "solve x+1=2"


def test_live_lines_do_not_repeat_in_a_chat():
    import asyncio
    from utils import deck
    deck._recent.clear()
    seq = iter(["Same joke", "same  JOKE", "Other joke"])

    async def fetch():
        return next(seq)
    assert asyncio.run(deck.fresh("joke", 1, fetch)) == "Same joke"
    assert asyncio.run(deck.fresh("joke", 1, fetch)) == "Other joke"            # the repeat (any case/spacing) was skipped
    only = iter(["Same joke"] * 10)

    async def stuck():
        return next(only)
    assert asyncio.run(deck.fresh("joke", 1, stuck)) is None                    # nothing new: caller uses its built-in lines
    assert asyncio.run(deck.fresh("joke", 2, lambda: _async("Same joke"))) == "Same joke"    # another chat has its own memory
    assert asyncio.run(deck.fresh("joke", 3, lambda: _async(None))) is None


async def _async(v):
    return v


def test_tglink_parse():
    from utils import tglink
    assert tglink.parse("https://t.me/mygroup") == ("@mygroup", [])
    assert tglink.parse("t.me/mygroup/55") == ("@mygroup", [55])
    assert tglink.parse("https://t.me/c/1234567890/7/99") == (-1001234567890, [7])
    assert tglink.parse("https://t.me/+AbCdEf") is None
    assert tglink.parse("hello") is None


def test_imagine_urls_and_image_check(monkeypatch):
    import sys
    import types
    if "aiohttp" not in sys.modules:
        try:
            import aiohttp  # noqa: F401
        except ModuleNotFoundError:                       # sandbox without the package: a stub is enough for the pure helpers
            fake = types.ModuleType("aiohttp")
            fake.ClientTimeout = lambda **kw: None
            monkeypatch.setitem(sys.modules, "aiohttp", fake)
    sys.modules.pop("services.webtools", None)
    from services import webtools
    u = webtools.imagine_urls("a cat & a dog?", 7)
    assert u[0].startswith("https://image.pollinations.ai/prompt/a%20cat%20%26%20a%20dog%3F?") and "seed=7" in u[0]
    assert u[1].endswith("&model=turbo")
    assert webtools.is_image(b"\xff\xd8\xff\xe0abc") and webtools.is_image(b"\x89PNG\r\n\x1a\nxx")
    assert not webtools.is_image(b"<html>error</html>") and not webtools.is_image(None) and not webtools.is_image(b"")


def test_search_text_formats_links_and_skips_bad_rows():
    from utils import utilfmt as U
    t = U.search_text("cats <x>", [{"title": "A & B", "href": "https://e.com/?a=1&b=2", "body": "hello  world"},
                                  {"title": "bad", "href": "javascript:alert(1)"}, {"title": "N", "url": "https://n.com", "source": "BBC"}])
    assert "&lt;x&gt;" in t and 'href="https://e.com/?a=1&amp;b=2"' in t and "A &amp; B" in t and "hello world" in t
    assert "javascript" not in t and "https://n.com" in t and "BBC" in t
    assert U.search_text("q", [{"title": "x", "href": "ftp://x"}]) == ""


def test_run_parse_and_text():
    from utils import utilfmt as U
    assert U.parse_run("py print(1)") == ("python", "print(1)")
    assert U.parse_run("python\nprint(1)\nprint(2)") == ("python", "print(1)\nprint(2)")
    assert U.parse_run("JS ```js\nconsole.log(1)\n```") == ("javascript", "console.log(1)")
    assert U.parse_run("py", "x = 5\nprint(x)") == ("python", "x = 5\nprint(x)")
    assert U.parse_run("") is None and U.parse_run("python") is None
    ok = U.run_text("python", {"run": {"stdout": "4\n", "stderr": "", "code": 0, "output": "4\n"}})
    assert "✅" in ok and "<pre>4</pre>" in ok
    bad = U.run_text("c++", {"compile": {"code": 1, "output": "err <x>"}, "run": {}})
    assert "compile error" in bad and "&lt;x&gt;" in bad
    assert "exit code 2" in U.run_text("python", {"run": {"output": "boom", "code": 2}})


def test_wandbox_pick_and_mapping():
    from utils import utilfmt as U
    lst = [{"name": "gcc-4.9", "language": "C++", "version": "4.9"}, {"name": "clang-head", "language": "C++", "version": "head"},
           {"name": "gcc-head", "language": "C++", "version": "head"}, {"name": "cpython-3.8", "language": "Python", "version": "3.8"},
           {"name": "cpython-head", "language": "Python", "version": "head"}, {"name": "ruby-3.1", "language": "Ruby", "version": "3.1"}]
    assert U.wandbox_pick(lst, "c++") == "gcc-4.9" and U.wandbox_pick(lst, "python") == "cpython-3.8"
    assert U.wandbox_candidates(lst, "python") == ["cpython-3.8", "cpython-head"] and U.wandbox_candidates(lst, "c++")[1] == "gcc-head"
    assert U.wandbox_pick(lst, "ruby") == "ruby-3.1" and U.wandbox_pick(lst, "go") is None and U.wandbox_pick(lst, "cobol") is None
    ok = U.wandbox_to_piston({"status": "0", "program_output": "4\n"})
    assert "✅" in U.run_text("python", ok) and "<pre>4</pre>" in U.run_text("python", ok)
    ce = U.wandbox_to_piston({"status": "1", "compiler_error": "bad", "compiler_message": "bad\n", "program_output": ""})
    assert "compile error" in U.run_text("c", ce)
    rt = U.wandbox_to_piston({"status": "1", "program_error": "Traceback"})
    assert "exit code 1" in U.run_text("python", rt) and "Traceback" in U.run_text("python", rt)
