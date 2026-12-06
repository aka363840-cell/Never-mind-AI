"""Word shield: deletes abusive / adult / scam / phishing / hate text (Hindi, Hinglish and English) on new AND edited messages.

The matching engine is moderation/lexicon.py (leetspeak, stretched letters, fancy fonts, spaced letters, Hinglish spellings).
Per group: topics can be switched on / off, own banned words and an allow-list can be added, the penalty is chosen
(none / warn / mute / ban), and repeat offenders can be escalated automatically. OFF until an admin turns it on."""
from __future__ import annotations

import copy

from aiogram import Bot, F
from aiogram.filters import CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardButton as B, InlineKeyboardMarkup, Message

from . import lexicon, perms, store
from .base import command, prepare, reply, router
from .matching import SlidingCounter
from .perms import ModError, esc
from .util import edit_in_place, fmt_duration, parse_duration

MAX_WORDS = 300
_strikes = SlidingCounter()
_PENALTY = ("off", "warn", "mute", "ban")
_BOOL = {"on": True, "yes": True, "true": True, "off": False, "no": False, "false": False}
_SHORT = {"abuse_en": "English abuse", "abuse_hi": "Hindi/Hinglish abuse", "mild": "mild insult", "short_hi": "short abuse code", "sexual": "adult text",
          "scam": "scam / promotion", "phishing": "phishing", "tos": "illegal / ToS", "hate": "hate speech", "custom": "this group's banned word"}


def check(m, st: dict, now: float, edited: bool = False) -> dict | None:
    """Decide for one message. Pure apart from the strike counter. -> {"reason","action","duration","delete","silent"} or None."""
    cfg = st["wordshield"]
    scope = cfg.get("scope", "both")
    if (scope == "new" and edited) or (scope == "edit" and not edited):
        return None
    text = getattr(m, "text", None) or getattr(m, "caption", None) or ""
    if not text:
        return None
    topics = [t for t, on in cfg["topics"].items() if on]
    if not topics and not cfg["words"]:
        return None
    hit = lexicon.shared().scan(text, topics, cfg["words"], set(cfg["allow"]))
    if hit is None:
        return None
    action = cfg["action"]
    if cfg["strikes"] and m.from_user is not None:
        key = (m.chat.id, m.from_user.id)
        if _strikes.hit(key, now, 600) >= cfg["strikes"]:
            _strikes.clear(key)
            if action in ("none", "warn"):
                action = "mute"
    act = "delete" if action == "none" else action
    return {"reason": f"filtered language ({_SHORT.get(hit.topic, hit.topic)})", "action": act,
            "duration": cfg["duration"] if act in ("mute", "ban") else None, "delete": cfg["delete"], "silent": False}


def _status(cfg: dict) -> str:
    topics = "\n".join(f"   {'🟢' if cfg['topics'].get(n) else '⚪'} <code>{n}</code> - {esc(t['label'])}" for n, t in lexicon.TOPICS.items())
    pen = {"none": "nothing extra", "warn": "warn", "mute": f"mute {fmt_duration(cfg['duration'])}", "ban": f"ban {fmt_duration(cfg['duration'])}"}[cfg["action"]]
    return (f"{'🟢 ON' if cfg['on'] else '🔴 OFF'} · delete message: <b>{'yes' if cfg['delete'] else 'no (watch only)'}</b> · penalty: <b>{pen}</b>"
            f" · repeat offenders: <b>{('mute after ' + str(cfg['strikes']) + ' in 10 min') if cfg['strikes'] else 'no escalation'}</b>\n"
            f"Checks: <b>{ {'new': 'new messages', 'edit': 'edited messages', 'both': 'new + edited'}[cfg.get('scope', 'both')] }</b> · Own words: <b>{len(cfg['words'])}</b> · allowed words: <b>{len(cfg['allow'])}</b>\n<b>Topics</b>\n{topics}")


HOWTO = ("\n\n<b>What it does</b>\nDeletes abusive, adult, scam and hate words in Hindi, Hinglish and English. It also catches tricks like <code>f*ck</code> or <code>c h u t i y a</code>, and edited messages. "
         "Switch each topic on / off with the buttons below.\n\n"
         "<b>Add your own word or phrase</b>\n<code>/ws add badword</code>\n<code>/ws add word one, word two</code>  <i>(several: separate with commas)</i>\n"
         "<b>Remove it again</b>\n<code>/ws remove badword</code>\n"
         "<b>Never delete a word</b> (a normal word that gets caught by mistake)\n<code>/ws allow word</code>  ·  undo: <code>/ws unallow word</code>\n"
         "<b>See your lists</b>\n<code>/ws list</code>\n"
         "<b>Test a text without deleting</b>\n<code>/ws test some text</code>  <i>(or reply to a message with /ws test)</i>\n"
         "<b>Punishment</b>\n<code>/ws penalty warn</code> · <code>/ws penalty mute 30m</code> · <code>/ws penalty ban</code> · <code>/ws penalty off</code> (only delete)\n"
         "<b>Repeat offenders</b>\n<code>/ws strikes 3</code>  <i>(3 hits in 10 minutes = mute)</i>\n"
         "<i>I must be an admin with Delete messages (and Restrict members for a punishment).</i>")


def panel_text(cfg: dict) -> str:
    return "🧼 <b>Word shield</b>\n" + _status(cfg) + HOWTO


def _kb(chat_id: int, cfg: dict) -> InlineKeyboardMarkup:
    c = chat_id
    b = lambda text, d: B(text=text, callback_data=f"mod:ws:{d}:{c}")  # noqa: E731
    return InlineKeyboardMarkup(inline_keyboard=[
        [b("🔴 Turn OFF" if cfg["on"] else "🟢 Turn ON", "on"), b(f"🗑 Delete: {'yes' if cfg['delete'] else 'no'}", "del")],
        [b(f"⚖️ Penalty: {cfg['action'] if cfg['action'] != 'none' else 'off'} (tap)", "act")],
        [b("🔞 adult", "t:sexual"), b("💸 scam", "t:scam"), b("🎣 phish", "t:phishing")],
        [b("🤬 EN", "t:abuse_en"), b("🤬 HI", "t:abuse_hi"), b("😒 mild", "t:mild")],
        [b("🚫 hate", "t:hate"), b("⛔ ToS", "t:tos"), b("🔤 codes", "t:short_hi")],
        [B(text="⬅️ Back", callback_data="mod:h:menu")]])


async def _need_rights(bot: Bot, chat_id: int, cfg: dict) -> None:
    if cfg["on"] and cfg["delete"]:
        await perms.require_bot(bot, chat_id, "delete")
    if cfg["on"] and cfg["action"] != "none":
        await perms.require_bot(bot, chat_id, "restrict")


async def _save(bot: Bot, chat_id: int, actor: int, mutate, what: str) -> dict:
    """Validate the bot's rights for the NEW state first, then store it."""
    probe = (await store.get_settings(chat_id))["wordshield"]
    new = copy.deepcopy(probe)
    mutate({"wordshield": new})
    await _need_rights(bot, chat_id, new)
    cfg = (await store.save_settings(chat_id, mutate))["wordshield"]
    await store.log_action(chat_id, actor, None, "wordshield-config", detail=what[:200])
    return cfg


def _words(arg: str) -> list[str]:
    """'bad word, other' -> ['bad word', 'other'] (commas separate several entries; spaces stay inside a phrase)."""
    out = []
    for part in arg.split(","):
        w = lexicon.clean_word(part)
        if w and w not in out:
            out.append(w)
    return out


@command("wordshield", "ws", "abuseguard", cat="guard", prefix="/!.",
         usage="/wordshield [on|off | delete on|off | penalty off|warn|mute|ban [time] | scope new|edit|both | wipe words|allow|all | strikes <n|off> | topic <name> on|off | add/remove/allow/unallow <word> | list | test <text>]",
         desc="Delete abusive, adult, scam, phishing and hate text in Hindi / Hinglish / English (also edited messages, also tricks like f*ck or c h u t i y a)")
async def cmd_wordshield(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="info", bot_right=None)
    cfg = r.st["wordshield"]
    a = r.args
    sub = a[0].lower() if a else "status"
    rest = " ".join(a[1:])
    cid, actor = r.chat_id, r.actor

    if sub in ("status", "panel", "menu"):
        return await reply(m, panel_text(cfg), _kb(cid, cfg))
    if sub in _BOOL:
        cfg = await _save(bot, cid, actor, lambda s: s["wordshield"].update(on=_BOOL[sub]), f"on={_BOOL[sub]}")
        return await reply(m, f"🧼 <b>Word shield</b> is now {'🟢 ON' if cfg['on'] else '🔴 OFF'}.")
    if sub in ("delete", "del") and len(a) >= 2 and a[1].lower() in _BOOL:
        v = _BOOL[a[1].lower()]
        cfg = await _save(bot, cid, actor, lambda s: s["wordshield"].update(delete=v), f"delete={v}")
        return await reply(m, "🧼 " + ("Offending messages are now <b>deleted</b>." if v else "Messages are <b>kept</b>: only the penalty (if any) and the log apply."))
    if sub in ("penalty", "action", "mode"):
        if len(a) < 2 or a[1].lower() not in _PENALTY:
            raise ModError("ℹ️ Penalty: <code>/wordshield penalty off|warn|mute|ban [time]</code> - e.g. <code>penalty mute 30m</code>.")
        pen = a[1].lower()
        dur = None
        if len(a) >= 3:
            dur = parse_duration(a[2])
            if not dur or dur < 30:
                raise ModError("❌ The time must be at least 30s, like <code>10m</code> or <code>1h</code>.")

        def mut(s):
            s["wordshield"]["action"] = "none" if pen == "off" else pen
            if dur:
                s["wordshield"]["duration"] = dur
        cfg = await _save(bot, cid, actor, mut, f"penalty={pen} {dur or ''}")
        return await reply(m, f"🧼 Penalty set to <b>{pen}</b>" + (f" for {fmt_duration(cfg['duration'])}" if pen in ("mute", "ban") else "") + ".")
    if sub == "strikes":
        v = a[1].lower() if len(a) > 1 else ""
        n = 0 if v in ("off", "0", "no") else int(v) if v.isdigit() and 2 <= int(v) <= 20 else None
        if n is None:
            raise ModError("ℹ️ <code>/wordshield strikes 3</code> = a member who trips the filter 3 times in 10 minutes gets muted. <code>strikes off</code> disables it. (2 - 20)")
        cfg = await _save(bot, cid, actor, lambda s: s["wordshield"].update(strikes=n), f"strikes={n}")
        return await reply(m, "🧼 Repeat-offender escalation: " + (f"<b>mute after {n} hits in 10 min</b>" if n else "<b>off</b>") + ".")
    if sub in ("topic", "topics", "cat"):
        if len(a) < 3 or a[1].lower() not in lexicon.TOPICS or a[2].lower() not in _BOOL:
            lines = "\n".join(f"<code>{n}</code> {'🟢' if cfg['topics'].get(n) else '⚪'} - {esc(t['label'])}" for n, t in lexicon.TOPICS.items())
            return await reply(m, "🧼 <b>Topics</b>\n" + lines + "\n\n<code>/wordshield topic scam off</code>")
        name, v = a[1].lower(), _BOOL[a[2].lower()]
        cfg = await _save(bot, cid, actor, lambda s: s["wordshield"]["topics"].__setitem__(name, v), f"topic {name}={v}")
        return await reply(m, f"🧼 Topic <b>{name}</b> is now {'🟢 ON' if v else '⚪ OFF'}.")
    if sub in ("add", "block", "remove", "rm", "del", "allow", "unallow"):
        ws = _words(rest)
        if not ws:
            raise ModError(f"ℹ️ Give a word or phrase: <code>/wordshield {sub} some word</code> (several: separate with commas).")
        field = "allow" if sub in ("allow", "unallow") else "words"
        adding = sub in ("add", "block", "allow")
        cur = list(cfg[field])
        if adding and len(cur) + len(ws) > MAX_WORDS:
            raise ModError(f"❌ The list is full ({MAX_WORDS} entries).")

        def mut(s):
            lst = s["wordshield"][field]
            for w in ws:
                if adding and w not in lst:
                    lst.append(w)
                elif not adding and w in lst:
                    lst.remove(w)
        cfg = await _save(bot, cid, actor, mut, f"{sub} {len(ws)}")
        verb = {"add": "added to the banned list", "block": "added to the banned list", "allow": "allowed here",
                "unallow": "no longer allowed", "remove": "removed from the banned list", "rm": "removed from the banned list", "del": "removed from the banned list"}[sub]
        return await reply(m, f"🧼 {len(ws)} word(s) {verb}: " + ", ".join(f"<code>{esc(w)}</code>" for w in ws[:8]))
    if sub == "scope":
        v = a[1].lower() if len(a) > 1 else ""
        if v not in ("new", "edit", "both"):
            raise ModError(f"ℹ️ Now: <b>{cfg.get('scope', 'both')}</b>. <code>/wordshield scope new|edit|both</code> - check new messages only, edited ones only, or both.")
        cfg = await _save(bot, cid, actor, lambda s: s["wordshield"].update(scope=v), f"scope={v}")
        return await reply(m, f"🧼 The shield now checks <b>{ {'new': 'new messages only', 'edit': 'edited messages only', 'both': 'new and edited messages'}[v] }</b>.")
    if sub in ("wipe", "clear"):
        what = a[1].lower() if len(a) > 1 else ""
        if what not in ("words", "allow", "all"):
            raise ModError("ℹ️ <code>/wordshield wipe words|allow|all</code> - empties this group's banned list, allow list, or both.")

        def mut(s):
            if what in ("words", "all"):
                s["wordshield"]["words"] = []
            if what in ("allow", "all"):
                s["wordshield"]["allow"] = []
        cfg = await _save(bot, cid, actor, mut, f"wipe {what}")
        return await reply(m, f"🧼 Emptied: <b>{what}</b>.")
    if sub in ("list", "words"):
        return await reply(m, "🧼 <b>This group's words</b>\n🚫 Banned: " + (", ".join(f"<code>{esc(w)}</code>" for w in cfg["words"][:80]) or "<i>none</i>")
                           + "\n✅ Allowed: " + (", ".join(f"<code>{esc(w)}</code>" for w in cfg["allow"][:80]) or "<i>none</i>"))
    if sub in ("test", "check"):
        text = rest or ((m.reply_to_message.text or m.reply_to_message.caption or "") if m.reply_to_message else "")
        if not text:
            raise ModError("ℹ️ <code>/wordshield test some text</code> - or reply to a message with it.")
        topics = [t for t, on in cfg["topics"].items() if on]
        hit = lexicon.shared().scan(text, topics, cfg["words"], set(cfg["allow"]))
        if hit is None:
            return await reply(m, "✅ <b>Clean</b> - this would not trigger the shield (with this group's current topics).")
        return await reply(m, f"🚫 <b>Would trigger</b>\nTopic: <b>{_SHORT.get(hit.topic, hit.topic)}</b> ({hit.how}) · match: <code>{esc(hit.term)}</code>")
    raise ModError("ℹ️ Use <code>/wordshield</code> to open the panel, or <code>/modhelp wordshield</code> for every option.")


@router.callback_query(F.data.startswith("mod:ws:"))
async def ws_cb(cb: CallbackQuery, bot: Bot):
    parts = cb.data.split(":")
    chat_id, act = int(parts[-1]), ":".join(parts[2:-1])
    await perms.require_actor(bot, chat_id, cb.from_user.id, "info")
    cfg = (await store.get_settings(chat_id))["wordshield"]
    if act == "on":
        cfg = await _save(bot, chat_id, cb.from_user.id, lambda s: s["wordshield"].update(on=not cfg["on"]), "panel on/off")
    elif act == "del":
        cfg = await _save(bot, chat_id, cb.from_user.id, lambda s: s["wordshield"].update(delete=not cfg["delete"]), "panel delete")
    elif act == "act":
        order = ["none", "warn", "mute", "ban"]
        nxt = order[(order.index(cfg["action"]) + 1) % 4]
        cfg = await _save(bot, chat_id, cb.from_user.id, lambda s: s["wordshield"].update(action=nxt), f"panel penalty {nxt}")
    elif act.startswith("t:") and act[2:] in lexicon.TOPICS:
        name = act[2:]
        cfg = await _save(bot, chat_id, cb.from_user.id, lambda s: s["wordshield"]["topics"].__setitem__(name, not cfg["topics"].get(name)), f"panel topic {name}")
    if cb.message is not None:
        await edit_in_place(cb.message, panel_text(cfg), _kb(chat_id, cfg))
    await cb.answer()
