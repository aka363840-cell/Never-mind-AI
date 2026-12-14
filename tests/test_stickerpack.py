import io

from utils import stickerpack as SP


def test_names_and_emoji():
    n = SP.pack_name(123, "static", 2, "ItzElla_AI_Bot")
    assert n == "e123_s2_by_itzella_ai_bot" and "__" not in n
    assert SP.pick_emoji("😍🔥 extra") == "😍🔥" and SP.pick_emoji("nothing") == "🙂" and SP.pick_emoji("", "🐱") == "🐱"
    assert SP.clean_title("", "Fallback") == "Fallback" and len(SP.clean_title("x" * 100, "d")) == 60


def test_next_index_survives_deleted_packs():
    packs = [{"n": "e1_s2_by_b", "f": "static"}, {"n": "e1_a1_by_b", "f": "animated"}]
    assert SP.next_index(packs, "static") == 3 and SP.next_index(packs, "animated") == 2 and SP.next_index([], "video") == 1


def test_png512():
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (1000, 400), "red").save(b, "JPEG")
    out = Image.open(io.BytesIO(SP.to_png512(b.getvalue())))
    assert out.format == "PNG" and out.size == (512, 205)


def test_square_sticker_webp():
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (1000, 400), "blue").save(b, "JPEG")
    png = Image.open(io.BytesIO(SP.to_square512(b.getvalue())))
    assert png.format == "PNG" and png.size == (512, 512)
    raw = SP.to_sticker_webp(b.getvalue())
    assert 0 < len(raw) <= 512 * 1024
    webp = Image.open(io.BytesIO(raw))
    assert webp.format == "WEBP" and webp.size == (512, 512)
