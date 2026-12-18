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


def test_clone_names_never_collide_with_kang_packs():
    assert SP.clone_name(5, 2, "ItzElla_AI_Bot") == "e5_c2_by_itzella_ai_bot"
    packs = [{"n": "e5_s1_by_b", "f": "static"}, {"n": "e5_c1_by_b", "f": "clone"}, {"n": "e5_c3_by_b", "f": "clone"}]
    assert SP.next_clone_index(packs) == 4 and SP.next_clone_index([]) == 1
    assert SP.next_index(packs, "static") == 2          # a clone does not count as a /kang pack


def test_clonepack_copies_every_sticker_into_a_pack_owned_by_the_sender(monkeypatch):
    import asyncio
    from types import SimpleNamespace as NS
    from handlers import stickers as H

    class Bot:
        def __init__(self):
            self.created, self.added = [], []

        async def me(self):
            return NS(username="Bot")

        async def get_sticker_set(self, name):
            sts = [NS(file_id=f"f{i}", emoji="😀", is_video=False, is_animated=False, mask_position=None) for i in range(3)]
            return NS(title="Cats", stickers=sts, sticker_type="regular")

        async def create_new_sticker_set(self, **kw):
            self.created.append(kw)

        async def add_sticker_to_set(self, **kw):
            self.added.append(kw)

    saved = {}

    async def load(uid): return {"packs": [], "pending": None}
    async def save(uid, d): saved[uid] = d
    monkeypatch.setattr(H.store, "load", load); monkeypatch.setattr(H.store, "save", save)
    _sleep = asyncio.sleep
    async def fast(*_): await _sleep(0)
    monkeypatch.setattr(H.asyncio, "sleep", fast)
    edits = []

    class Msg:
        from_user = NS(id=77, first_name="A")
        reply_to_message = NS(sticker=NS(set_name="cats_by_x"))
        async def reply(self, text, **kw):
            return NS(edit_text=lambda t, **k: _rec(edits, t))
    async def _rec(lst, t): lst.append(t)
    b = Bot()
    asyncio.run(H.clonepack_cmd(Msg(), b))
    assert b.created[0]["user_id"] == 77 and b.created[0]["name"] == "e77_c1_by_bot" and b.created[0]["title"] == "Cats"
    assert len(b.added) == 2 and all(a["name"] == "e77_c1_by_bot" for a in b.added)
    assert saved[77]["packs"][0]["f"] == "clone" and "3/3" in edits[-1]
