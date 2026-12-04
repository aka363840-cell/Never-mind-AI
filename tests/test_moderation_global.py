"""Night Mode, Log Channel and Global Actions.
Part 1 is pure (clock logic, log formatting, who-may-do-what). Part 2 drives the real aiogram dispatcher with a fake Telegram session
and a temporary SQLite file, so it checks the complete flows (needs aiogram + sqlalchemy + aiosqlite; skipped without them)."""
import asyncio
import calendar
import os
import sys
import tempfile
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["OWNER_ID"] = "111111"
os.environ["ADMIN_IDS"] = "112112"
from config import get_settings   # noqa: E402
get_settings.cache_clear()
import moderation as _mod            # noqa: E402
_INSTALL = _mod.install              # the function (importing the submodule of the same name would shadow it)
from moderation import defaults as D   # noqa: E402


def _utc(*a):
    return calendar.timegm(a)


# ------------------------------------------------------------------ pure
def test_night_window_is_12am_to_7am_ist():
    assert D.is_night(_utc(2026, 12, 4, 18, 30, 0))          # 00:00 IST exactly
    assert not D.is_night(_utc(2026, 12, 4, 18, 29, 59))     # 23:59:59 IST
    assert D.is_night(_utc(2026, 12, 5, 1, 29, 59))          # 06:59:59 IST
    assert not D.is_night(_utc(2026, 12, 5, 1, 30, 0))       # 07:00 IST
    assert not D.is_night(_utc(2026, 12, 5, 9, 0, 0))        # 14:30 IST
    assert D.ist_parts(_utc(2026, 12, 4, 18, 30, 0)) == (0, 0)


def test_next_night_change():
    assert D.next_night_change(_utc(2026, 12, 4, 18, 30, 0)) == 7 * 3600          # night just began -> ends in 7 h
    assert D.next_night_change(_utc(2026, 12, 5, 1, 30, 0)) == 17 * 3600          # day just began -> next night in 17 h
    assert D.next_night_change(_utc(2026, 12, 5, 1, 29, 59)) == 1


def test_night_only_blocks_stickers_and_gifs():
    assert D.night_blocks({"sticker"}) and D.night_blocks({"gif"}) and D.night_blocks({"sticker", "animated_sticker"})
    assert not D.night_blocks({"text"}) and not D.night_blocks({"photo"}) and not D.night_blocks(set())


def test_defaults_are_off():
    st = D.with_defaults(None)
    assert st["nightmode"]["on"] is False and st["logchannel"] == 0
    assert D.with_defaults({"logchannel": -1001})["logchannel"] == -1001


def test_log_entry_format_and_noise_filter():
    from moderation import logchannel as L
    assert L.is_noisy("auto-slowmode") and L.is_noisy("auto-lock-stickers") and L.is_noisy("auto-nightmode")
    assert not L.is_noisy("ban") and not L.is_noisy("auto-spam-link")
    txt = L.format_entry("tban", "My <Group>", -100, "A", "B", "spam <b>", 3600, "ok", "", "manual", _utc(2026, 12, 4, 18, 30, 0))
    assert "Temporarily banned" in txt and "My &lt;Group&gt;" in txt and "1h" in txt and "05 Dec 2026, 12:00 AM IST" in txt and "&lt;b&gt;" in txt
    assert "❌" in L.format_entry("ban", "G", -1, "", "", "", None, "failed", "no rights", "manual")


def test_protected_targets():
    from moderation import globalmod as G
    assert G.protected_reason(111111) and G.protected_reason(112112) and G.protected_reason(777000) and G.protected_reason(999, 999)
    assert G.protected_reason(5) is None
    assert G.is_owner(111111) and G.is_owner(112112) and not G.is_owner(5) and not G.is_owner(0)
    assert G.is_dev(111111) and not G.is_dev(112112)


# ------------------------------------------------------------------ integration with a fake Telegram
aiogram = pytest.importorskip("aiogram")
pytest.importorskip("sqlalchemy")
pytest.importorskip("aiosqlite")

from aiogram import Bot, Dispatcher                                                 # noqa: E402
from aiogram.client.session.base import BaseSession                                 # noqa: E402
from aiogram.methods import (BanChatMember, DeleteMessage, EditMessageText, GetChat, GetChatAdministrators, GetChatMember, SendMessage,   # noqa: E402
                             UnbanChatMember)
from aiogram.types import Chat, ChatMemberAdministrator, ChatMemberBanned, ChatMemberMember, ChatMemberOwner, Message, Update, User   # noqa: E402

BOT_ID = 999
OWNER, SUDO = 111111, 112112
CREATOR, ADMIN, USER, USER2, VICTIM = 700001, 800001, 500001, 600001, 500050


def _u(i, bot=False):
    return User(id=i, is_bot=bot, first_name=f"u{i}", username=f"user{i}")



def _admin(uid, bot=False, ban=True):
    """A ChatMemberAdministrator with EVERY right set (works with any aiogram version: required fields are read from the model)."""
    kw = {n: True for n, f in ChatMemberAdministrator.model_fields.items() if n.startswith("can_") and f.is_required()}
    kw.update(can_be_edited=False, can_restrict_members=ban)
    return ChatMemberAdministrator(status="administrator", user=_u(uid, bot), is_anonymous=False, **kw)


class FakeTG(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls, self.banned, self.sent_id = [], set(), 1000
        self.roles = {}                                      # (chat, uid) -> "creator" | "admin"
        self.no_rights = set()                               # chats where the bot may not ban

    async def close(self): ...
    async def stream_content(self, *a, **k): yield b""

    def role(self, chat, uid):
        return self.roles.get((chat, uid), "member")

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if isinstance(method, GetChatAdministrators):
            out = [_admin(BOT_ID, True, ban=method.chat_id not in self.no_rights)]
            for (c, uid), r in self.roles.items():
                if c == method.chat_id:
                    out.append(ChatMemberOwner(status="creator", user=_u(uid), is_anonymous=False) if r == "creator" else _admin(uid))
            return out
        if isinstance(method, GetChatMember):
            r = self.role(method.chat_id, method.user_id)
            if r == "creator":
                return ChatMemberOwner(status="creator", user=_u(method.user_id), is_anonymous=False)
            if r == "admin":
                return _admin(method.user_id)
            if (method.chat_id, method.user_id) in [(c, u) for c, u in self.banned]:
                return ChatMemberBanned(status="kicked", user=_u(method.user_id), until_date=0)
            return ChatMemberMember(status="member", user=_u(method.user_id))
        if isinstance(method, BanChatMember):
            if method.chat_id in self.no_rights:
                from aiogram.exceptions import TelegramBadRequest
                raise TelegramBadRequest(method=method, message="Bad Request: not enough rights to restrict/unrestrict chat member")
            self.banned.add((method.chat_id, method.user_id))
            return True
        if isinstance(method, UnbanChatMember):
            self.banned.discard((method.chat_id, method.user_id))
            return True
        if isinstance(method, (DeleteMessage,)):
            return True
        if isinstance(method, GetChat):
            return Chat(id=method.chat_id, type="supergroup" if method.chat_id < 0 else "private", title=f"Chat {method.chat_id}")
        if isinstance(method, (SendMessage, EditMessageText)):
            self.sent_id += 1
            cid = method.chat_id
            return Message(message_id=self.sent_id, date=int(time.time()), chat=Chat(id=cid if isinstance(cid, int) else 1, type="supergroup" if isinstance(cid, int) and cid < 0 else "private"),
                           text=getattr(method, "text", ""))
        return True

    def of(self, cls):
        return [c for c in self.calls if isinstance(c, cls)]


def _msg(chat_id, uid, mid, **kw):
    ctype = "private" if chat_id > 0 else "supergroup"
    return Message(message_id=mid, date=int(time.time()), chat=Chat(id=chat_id, type=ctype, title=None if chat_id > 0 else "G"), from_user=_u(uid), **kw)


async def _env():
    from database.session import db
    from moderation import store, globalmod, logchannel, perms
    path = os.path.join(tempfile.mkdtemp(), "t.db")
    db.init(f"sqlite+aiosqlite:///{path}")
    from database.models import Base
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await store.init_schema()
    store._settings.clear(); perms.invalidate()
    globalmod._mute.clear(); globalmod._ban.clear(); globalmod._tried.clear(); globalmod._loaded["ok"] = False
    fake = FakeTG()
    bot = Bot(f"{BOT_ID}:TEST", session=fake)
    dp = Dispatcher()
    head, tail = _INSTALL(dp)
    _mod.install = _INSTALL
    for r in (head, tail):                                 # the moderation routers are module singletons: detach them from the previous test's dispatcher
        r._parent_router = None
        dp.include_router(r)
    await globalmod.load()
    logchannel._tasks.clear()
    logchannel._queue = asyncio.Queue(maxsize=1000); logchannel._worker = None
    logchannel._bot["bot"] = bot
    store.set_mirror(logchannel.mirror)
    return dp, bot, fake, store, globalmod, logchannel


async def _feed(dp, bot, message=None, channel_post=None):
    await dp.feed_update(bot, Update(update_id=int(time.time() * 1000) % 2**31, message=message, channel_post=channel_post))
    await asyncio.sleep(0.05)


def _sticker():
    from aiogram.types import Sticker
    return Sticker(file_id="x", file_unique_id="y", type="regular", width=1, height=1, is_animated=False, is_video=False)


def _gif():
    from aiogram.types import Animation
    return Animation(file_id="x", file_unique_id="y", width=1, height=1, duration=1)


def test_night_mode_flow(monkeypatch):
    async def go():
        dp, bot, fake, store, G, L = await _env()
        fake.roles[(-100, CREATOR)] = "creator"; fake.roles[(-100, ADMIN)] = "admin"
        night, day = _utc(2026, 12, 4, 20, 0, 0), _utc(2026, 12, 5, 6, 0, 0)       # 01:30 IST / 11:30 IST
        # a non-admin cannot switch it on
        await _feed(dp, bot, _msg(-100, USER, 1, text="/nightmode on", entities=[{"type": "bot_command", "offset": 0, "length": 10}]))
        assert not (await store.get_settings(-100))["nightmode"]["on"]
        # the owner of the group can, with the dot prefix too
        await _feed(dp, bot, _msg(-100, CREATOR, 2, text=".nightmode on"))
        assert (await store.get_settings(-100))["nightmode"]["on"]
        monkeypatch.setattr(time, "time", lambda: night)
        fake.calls.clear()
        await _feed(dp, bot, _msg(-100, USER, 3, sticker=_sticker()))
        await _feed(dp, bot, _msg(-100, USER, 4, animation=_gif(), document=None))
        assert [c.message_id for c in fake.of(DeleteMessage)] == [3, 4]                      # sticker + GIF deleted at night
        fake.calls.clear()
        await _feed(dp, bot, _msg(-100, USER, 5, text="hello"))
        await _feed(dp, bot, _msg(-100, ADMIN, 6, sticker=_sticker()))
        assert not fake.of(DeleteMessage)                                                    # text is fine, admins are never affected
        monkeypatch.setattr(time, "time", lambda: day)
        await _feed(dp, bot, _msg(-100, USER, 7, sticker=_sticker()))
        assert not fake.of(DeleteMessage)                                                    # daytime: allowed
        # off again
        await _feed(dp, bot, _msg(-100, CREATOR, 8, text="/nightmode off", entities=[{"type": "bot_command", "offset": 0, "length": 10}]))
        monkeypatch.setattr(time, "time", lambda: night)
        await _feed(dp, bot, _msg(-100, USER, 9, sticker=_sticker()))
        assert not fake.of(DeleteMessage)
    asyncio.run(go())


def test_night_mode_announcements(monkeypatch):
    async def go():
        from moderation import nightmode
        dp, bot, fake, store, G, L = await _env()
        await store.save_settings(-100, lambda s: s["nightmode"].update(on=True, state="day"))
        monkeypatch.setattr(time, "time", lambda: _utc(2026, 12, 4, 20, 0, 0))
        fake.calls.clear()
        await nightmode.tick(bot); await nightmode.tick(bot)
        sent = fake.of(SendMessage)
        assert len(sent) == 1 and "Night mode started" in sent[0].text                       # announced once
        monkeypatch.setattr(time, "time", lambda: _utc(2026, 12, 5, 6, 0, 0))
        await nightmode.tick(bot)
        assert "Night mode is over" in fake.of(SendMessage)[-1].text
    asyncio.run(go())


def _cmd(chat_id, uid, mid, text, reply_to=None):
    n = text.split()[0]
    return _msg(chat_id, uid, mid, text=text, entities=[{"type": "bot_command", "offset": 0, "length": len(n)}], reply_to_message=reply_to)


def test_global_mute_and_ban_flow():
    async def go():
        dp, bot, fake, store, G, L = await _env()
        for c in (-100, -200, -300):
            await store.save_settings(c, lambda s: s)                                         # known groups
        fake.no_rights.add(-300)                                                             # bot has no ban right there
        # strangers are ignored completely (no reply at all)
        fake.calls.clear()
        await _feed(dp, bot, _cmd(-100, USER2, 1, f"/gban {VICTIM}"))
        assert not fake.of(SendMessage) and not G.banned(VICTIM)
        # owner: gmute by id in private chat
        await _feed(dp, bot, _cmd(OWNER, OWNER, 2, f"/gmute {USER} being rude"))
        assert G.muted(USER) and (await store.gl_get("mute", USER))["reason"] == "being rude"
        fake.calls.clear()
        await _feed(dp, bot, _msg(-100, USER, 3, text="hi"))
        await _feed(dp, bot, _msg(-200, USER, 4, text="hi"))
        await _feed(dp, bot, _msg(-100, USER2, 5, text="hi"))
        assert [(c.chat_id, c.message_id) for c in fake.of(DeleteMessage)] == [(-100, 3), (-200, 4)]   # muted user deleted everywhere, others untouched
        # protected accounts
        fake.calls.clear()
        await _feed(dp, bot, _cmd(OWNER, OWNER, 6, "/gban 111111"))
        assert not G.banned(111) and "protected" in fake.of(SendMessage)[-1].text
        # gban: banned in every group where possible, failure counted
        fake.calls.clear()
        await _feed(dp, bot, _cmd(OWNER, SUDO, 7, f"/gban {VICTIM} scam"))
        assert G.banned(VICTIM) and {(-100, VICTIM), (-200, VICTIM)} <= fake.banned and (-300, VICTIM) not in fake.banned
        row = await store.gl_get("ban", VICTIM)
        assert sorted(row["groups"]) == [-200, -100] or sorted(row["groups"]) == [-200, -100][::-1] or set(row["groups"]) == {-100, -200}
        final = (fake.of(EditMessageText) or fake.of(SendMessage))[-1].text
        assert "Banned in <b>2</b> of 3" in final and "could not in <b>1</b>" in final
        # a globally banned user joining a group nobody told us about is banned on the spot
        fake.calls.clear()
        await _feed(dp, bot, _msg(-400, VICTIM, 8, new_chat_members=[_u(VICTIM)]))
        assert (-400, VICTIM) in fake.banned
        # ... and so is one who is added by somebody else
        fake.calls.clear()
        await _feed(dp, bot, _msg(-500, USER2, 9, new_chat_members=[_u(VICTIM)]))
        assert (-500, VICTIM) in fake.banned
        # lists
        fake.calls.clear()
        await _feed(dp, bot, _cmd(OWNER, OWNER, 10, "/gbanned")); await _feed(dp, bot, _cmd(OWNER, OWNER, 11, "/gmuted"))
        texts = [c.text for c in fake.of(SendMessage)]
        assert f"<code>{VICTIM}</code>" in texts[0] and f"<code>{USER}</code>" in texts[1]
        # ungban lifts it exactly in the recorded groups
        fake.calls.clear()
        await _feed(dp, bot, _cmd(OWNER, OWNER, 12, f"/ungban {VICTIM}"))
        assert not G.banned(VICTIM) and not fake.banned
        assert {c.chat_id for c in fake.of(UnbanChatMember)} == {-100, -200, -400, -500}
        # ungmute
        await _feed(dp, bot, _cmd(OWNER, OWNER, 13, f"/ungmute {USER}"))
        assert not G.muted(USER)
        fake.calls.clear()
        await _feed(dp, bot, _msg(-100, USER, 14, text="hi"))
        assert not fake.of(DeleteMessage)
        # dev-only clear-all needs the dev AND the word confirm
        await _feed(dp, bot, _cmd(OWNER, OWNER, 15, f"/gmute {USER}"))
        await _feed(dp, bot, _cmd(OWNER, SUDO, 16, "/ungmuteall confirm"))                       # 112 is only an owner-level admin
        assert G.muted(USER)
        await _feed(dp, bot, _cmd(OWNER, OWNER, 17, "/ungmuteall"))
        assert G.muted(USER)
        await _feed(dp, bot, _cmd(OWNER, OWNER, 18, "/ungmuteall confirm"))
        assert not G.muted(USER) and not await store.gl_all()
    asyncio.run(go())


def test_log_channel_flow():
    async def go():
        dp, bot, fake, store, G, L = await _env()
        fake.roles[(-100, CREATOR)] = "creator"; fake.roles[(-100, ADMIN)] = "admin"
        fake.roles[(-1001, CREATOR)] = "creator"
        ch = Chat(id=-1001, type="channel", title="Logs")
        # step 2: /setlog inside the channel
        fake.calls.clear()
        post = Message(message_id=50, date=int(time.time()), chat=ch, text="/setlog", entities=[{"type": "bot_command", "offset": 0, "length": 7}])
        await _feed(dp, bot, channel_post=post)
        link = fake.of(SendMessage)[0]
        assert link.chat_id == -1001 and L.MARK in link.text
        link_id = fake.sent_id
        assert await store.meta_get(f"ls:-1001:{link_id}")
        fwd = lambda uid, mid: _msg(-100, uid, mid, text=link.text, forward_origin={"type": "channel", "date": int(time.time()), "chat": ch.model_dump(), "message_id": link_id})
        # an admin who is not the owner cannot link
        fake.calls.clear()
        await _feed(dp, bot, fwd(ADMIN, 60))
        assert not (await store.get_settings(-100)).get("logchannel") and "group owner" in fake.of(SendMessage)[-1].text
        # a stranger's ordinary forward is ignored
        await _feed(dp, bot, _msg(-100, USER, 61, text="news", forward_origin={"type": "channel", "date": int(time.time()), "chat": ch.model_dump(), "message_id": 5}))
        # step 3: the group owner forwards it
        await _feed(dp, bot, fwd(CREATOR, 62))
        assert (await store.get_settings(-100))["logchannel"] == -1001
        assert await store.meta_get(f"ls:-1001:{link_id}") is None                            # one-time link
        await asyncio.sleep(0.2)
        first = L._queue.get_nowait()
        assert "Log channel linked" in first[1]                                              # the link itself is the first entry of the log
        # moderation actions and joins are now mirrored; noisy auto-deletes are not
        fake.calls.clear()
        await store.log_action(-100, CREATOR, USER, "ban", reason="spam")
        await store.log_action(-100, bot.id, USER, "auto-slowmode")
        await store.log_action(-200, CREATOR, USER, "ban")                                    # another group without a channel
        await asyncio.sleep(0.2)
        L.event(-100, "join", _u(USER2))
        await asyncio.sleep(0.2)
        qs = []
        while not L._queue.empty():
            qs.append(L._queue.get_nowait())
        assert len(qs) == 2 and all(q[0] == -1001 for q in qs)
        assert "Banned" in qs[0][1] and "spam" in qs[0][1] and "Joined" in qs[1][1] and "By:" not in qs[1][1]
        # /logchannel shows it, /unsetlog is group-owner only
        fake.calls.clear()
        await _feed(dp, bot, _cmd(-100, ADMIN, 70, "/logchannel"))
        assert "Log channel:" in fake.of(SendMessage)[-1].text and "-1001" in fake.of(SendMessage)[-1].text
        await _feed(dp, bot, _cmd(-100, ADMIN, 71, "/unsetlog"))
        assert (await store.get_settings(-100))["logchannel"] == -1001
        await _feed(dp, bot, _cmd(-100, CREATOR, 72, "/unsetlog"))
        assert (await store.get_settings(-100))["logchannel"] == 0
    asyncio.run(go())
