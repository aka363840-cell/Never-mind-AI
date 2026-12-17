"""/pinbroadcast: the message is delivered AND pinned; a failed pin never makes the delivery fail."""
import asyncio
from types import SimpleNamespace

from aiogram.exceptions import TelegramBadRequest

from services import broadcast as bc


class FakeBot:
    def __init__(self, pin_error=False):
        self.sent, self.pinned, self.pin_error = [], [], pin_error

    async def send_message(self, chat_id, text, **kw):
        self.sent.append(chat_id)
        return SimpleNamespace(message_id=100 + chat_id)

    async def copy_message(self, chat_id, src_chat, src_msg, **kw):
        self.sent.append(chat_id)
        return SimpleNamespace(message_id=7)

    async def pin_chat_message(self, chat_id, message_id, disable_notification=False):
        if self.pin_error and chat_id < 0:
            raise TelegramBadRequest(method=None, message="not enough rights to pin a message")
        self.pinned.append((chat_id, message_id, disable_notification))


def test_pinned_in_dm_and_group_and_pin_failure_is_not_a_delivery_failure():
    b = FakeBot(pin_error=True)
    p = {"text": "hi", "pin": True}
    assert asyncio.run(bc._send_one(b, 5, p)) == "ok" and asyncio.run(bc._send_one(b, -100, p)) == "ok"
    assert b.sent == [5, -100] and b.pinned == [(5, 105, False)]
    assert p["_pins"]["pinned"] == 1 and p["_pins"]["pin_failed"] == 1 and "rights" in list(p["_pin_why"])[0]


def test_plain_broadcast_does_not_pin():
    b = FakeBot()
    assert asyncio.run(bc._send_one(b, 5, {"src_chat": 1, "src_msg": 2})) == "ok" and b.pinned == []
    assert asyncio.run(bc._send_one(b, 5, {"src_chat": 1, "src_msg": 2, "pin": True})) == "ok" and b.pinned == [(5, 7, False)]
