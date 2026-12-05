from utils.insta import find_link, find_url, instagram_code


def test_sites():
    cases = {
        "https://www.instagram.com/reel/Cabc_12/?igsh=x": ("instagram", "https://www.instagram.com/reel/Cabc_12/"),
        "look https://www.instagram.com/p/XyZ-9/ nice": ("instagram", "https://www.instagram.com/p/XyZ-9/"),
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=5": ("youtube", "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=5"),
        "https://youtu.be/dQw4w9WgXcQ": ("youtube", "https://youtu.be/dQw4w9WgXcQ"),
        "https://www.youtube.com/shorts/abc123": ("youtube", "https://www.youtube.com/shorts/abc123"),
        "https://www.facebook.com/reel/123456": ("facebook", "https://www.facebook.com/reel/123456"),
        "https://fb.watch/abcd/": ("facebook", "https://fb.watch/abcd/"),
        "https://www.pinterest.com/pin/123456789/": ("pinterest", "https://www.pinterest.com/pin/123456789/"),
        "https://in.pinterest.com/pin/987/": ("pinterest", "https://in.pinterest.com/pin/987/"),
        "https://pin.it/4AbCd": ("pinterest", "https://pin.it/4AbCd"),
        "https://vm.tiktok.com/ZMabc/": ("tiktok", "https://vm.tiktok.com/ZMabc/"),
        "https://x.com/user/status/12345": ("twitter", "https://x.com/user/status/12345"),
    }
    for text, want in cases.items():
        assert find_link(text) == want, text


def test_none_and_code():
    assert find_link("hello there") is None and find_url("") is None and find_url(None) is None
    assert find_link("https://example.com/watch") is None
    assert instagram_code("https://www.instagram.com/reel/Cabc_12/") == "Cabc_12"
    assert instagram_code("https://www.instagram.com/someone/p/XyZ-9/") == "XyZ-9"
    assert instagram_code("https://youtu.be/x") is None


def test_first_link_wins():
    assert find_link("https://youtu.be/aaa and https://pin.it/bbb")[0] == "youtube"
