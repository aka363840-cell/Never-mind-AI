"""DM command gate (owner request): in a private chat every command except /start /menu /help /about /rules is dropped silently; the owner is exempt.
Pure test: aiogram and the admin service are stubbed, so it runs anywhere."""
import asyncio
import importlib.util
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(owner=1):
    class Base:
        pass
    ai = types.ModuleType("aiogram"); ai.BaseMiddleware = Base
    tp = types.ModuleType("aiogram.types")

    class Message:
        pass
    tp.Message = Message; tp.TelegramObject = object
    adm = types.ModuleType("services.admin"); adm.role = lambda uid: "owner" if uid == owner else "none"
    sv = types.ModuleType("services"); sv.admin = adm
    saved = {k: sys.modules.get(k) for k in ("aiogram", "aiogram.types", "services", "services.admin")}
    sys.modules.update({"aiogram": ai, "aiogram.types": tp, "services": sv, "services.admin": adm})
    try:
        spec = importlib.util.spec_from_file_location("dmgate_t", os.path.join(ROOT, "middlewares", "dmgate.py"))
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return mod, Message


def _msg(Message, text, chat="private", uid=5, caption=None):
    m = Message()
    m.text, m.caption, m.chat, m.from_user = text, caption, types.SimpleNamespace(type=chat), types.SimpleNamespace(id=uid)
    return m


def _run(gate, m):
    hit = []

    async def h(ev, data):
        hit.append(1)
    asyncio.run(gate(h, m, {}))
    return bool(hit)


def test_dm_commands_are_dropped_except_the_info_pages():
    mod, Message = _load()
    gate = mod.DmCommandGate()
    for t in ("/kiss", "/kill @x", "/cal 2+2", "/tr hindi hello", "/KISS@ItzElla_AI_Bot", "/v hi"):
        assert not _run(gate, _msg(Message, t)), t
    assert not _run(gate, _msg(Message, None, caption="/kang 😍"))
    for t in ("/start", "/start about", "/menu", "/help", "/about", "/rules kill", "/help@ItzElla_AI_Bot"):
        assert _run(gate, _msg(Message, t)), t


def test_plain_text_groups_and_owner_are_untouched():
    mod, Message = _load(owner=1)
    gate = mod.DmCommandGate()
    assert _run(gate, _msg(Message, "hello there")) and _run(gate, _msg(Message, "2+2"))
    assert _run(gate, _msg(Message, "/kiss", chat="supergroup"))                 # groups are not affected
    assert _run(gate, _msg(Message, "/broadcast hi", uid=1))                       # the owner keeps every command in the DM
    assert not _run(gate, _msg(Message, "/broadcast hi", uid=2))
