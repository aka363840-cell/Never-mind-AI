"""5. Group settings: rules, welcome / goodbye, title / description, slow mode, flood and warning configuration."""
from __future__ import annotations

from aiogram import Bot
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.filters import CommandObject
from aiogram.types import Message

from . import greet, perms, store
from .base import command, prepare, reply, throttled
from .defaults import ACTIONS, FLOOD_ACTIONS, WARN_MODES, flood_punishment
from .perms import ModError, esc, tg
from .util import fmt_duration, parse_duration, strip_command

MAX_TEXT = 3500


def _body(m: Message, command: CommandObject) -> str:
    """The text after the command; or, if empty, the replied message's text - both with their formatting preserved."""
    txt = strip_command(m.html_text or "")
    if not txt and m.reply_to_message and (m.reply_to_message.text or m.reply_to_message.caption):
        txt = (m.reply_to_message.html_text or "").strip()
    return txt


# ------------------------------------------------------------------------------------------------------------ rules
@command("setrules", cat="settings", usage="/setrules <text> (or reply to a message)", desc="Set this group's rules (formatting kept)")
async def cmd_setrules(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="info", bot_right=None)
    txt = _body(m, command)
    if not txt:
        raise ModError("✍️ Write the rules after the command, or reply to a message that contains them.")
    if len(txt) > MAX_TEXT:
        raise ModError(f"✂️ Too long ({len(txt)} chars). Keep it under {MAX_TEXT}.")
    await reply(m, "✅ <b>Rules saved.</b> Preview:\n\n" + txt)          # if the formatting is invalid this raises BEFORE anything is saved
    await store.save_settings(r.chat_id, lambda s: s.update(rules=txt))
    await store.log_action(r.chat_id, r.actor, None, "setrules")


@command("rules", "grouprules", cat="settings", usage="/rules", gate=False, shared=True,
         desc="Show this group's rules (if none are set, /rules still shows the game guide)")
async def cmd_rules(m: Message, command: CommandObject, bot: Bot):
    st = await store.get_settings(m.chat.id)
    if not st["rules"]:
        if command.command.lower() == "rules":
            return UNHANDLED                                 # no custom rules -> the game's own /rules keeps working exactly as before
        return await reply(m, "📜 No rules have been set yet. Admins: <code>/setrules …</code>")
    await reply(m, f"📜 <b>Rules of {esc(m.chat.title)}</b>\n\n{st['rules']}")


@command("resetrules", "clearrules", cat="settings", usage="/resetrules", desc="Delete the group's rules")
async def cmd_resetrules(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="info", bot_right=None)
    await store.save_settings(r.chat_id, lambda s: s.update(rules=""))
    await store.log_action(r.chat_id, r.actor, None, "resetrules")
    await reply(m, "🧹 Rules cleared.")


# ------------------------------------------------------------------------------------------------------------ welcome / goodbye
async def _set_greeting(m: Message, command: CommandObject, bot: Bot, key: str):
    r = await prepare(m, command, bot, right="info", bot_right=None)
    txt = _body(m, command)
    if not txt:
        raise ModError(f"✍️ Write the {key} text after the command. Placeholders: <code>{esc(greet.HELP_VARS)}</code>\n"
                       f"Buttons: <code>[Label](buttonurl://https://link.com:same:primary)</code> (<code>:same</code> = same row, <code>:primary</code> / <code>:success</code> / <code>:danger</code> = colour).")
    if len(txt) > 1500:
        raise ModError("✂️ Too long (max 1500 characters).")
    text, kb = greet.build(txt, m.from_user, m.chat.title, m.chat.id, None, (await bot.me()).username)
    await tg(bot.send_message, m.chat.id, "👁 <b>Preview</b>\n\n" + text, reply_markup=kb, disable_web_page_preview=True)   # invalid markup raises here: nothing saved
    await store.save_settings(r.chat_id, lambda s: s[key].update(text=txt, on=True))
    from . import api
    await api.set_greeting_switch(r.chat_id, "join" if key == "welcome" else "leave", False)       # a freshly saved text must not stay muted by an old OFF
    await store.log_action(r.chat_id, r.actor, None, f"set{key}")
    await reply(m, f"✅ {key.capitalize()} message saved and <b>enabled</b>.")


@command("setwelcome", cat="settings", dot=True, usage="/setwelcome <text> (or .setwelcome) - reply to a message or type text", desc="Custom welcome message with {first} {mention} {chatname} {count} {chatid} {botuser}… and buttons")
async def cmd_setwelcome(m: Message, command: CommandObject, bot: Bot):
    await _set_greeting(m, command, bot, "welcome")


@command("setgoodbye", cat="settings", dot=True, usage="/setgoodbye <text> (or .setgoodbye)", desc="Custom goodbye message when someone leaves (same placeholders and buttons as /setwelcome)")
async def cmd_setgoodbye(m: Message, command: CommandObject, bot: Bot):
    await _set_greeting(m, command, bot, "goodbye")


async def _greeting_cmd(m: Message, command: CommandObject, bot: Bot, key: str):
    st = await store.get_settings(m.chat.id)
    sec = st[key]
    arg = (command.args or "").strip().lower().split()
    if not arg:
        await perms.require_actor(bot, m.chat.id, m.from_user.id, None)
        from . import api
        off = await api.greeting_switched_off(m.chat.id, "join" if key == "welcome" else "leave")
        lines = [f"👋 <b>{key.capitalize()}</b>: {'🔴 OFF' if off else '🟢 ON'}" + f" · clean: {'on' if sec.get('clean') else 'off'}"]
        lines.append("Text:\n" + (esc(sec["text"]) if sec["text"] else "<i>(not set - " + ("the bot's default greeting is used)" if key == "welcome" else "no goodbye is sent)") + "</i>"))
        lines.append(f"\n<code>/{key} on|off</code> · <code>/{key} clean on|off</code> · <code>/set{key} …</code> · <code>/reset{key}</code>")
        await reply(m, "\n".join(lines))
        if sec["text"]:                                                   # status + preview: show exactly what a member would see (you are the sample member)
            try:
                text, kb = greet.build(sec["text"], m.from_user, m.chat.title, m.chat.id, None, (await bot.me()).username)
                await tg(bot.send_message, m.chat.id, "👁 <b>Preview</b>\n\n" + text, reply_markup=kb, disable_web_page_preview=True)
            except Exception:
                pass
        return
    r = await prepare(m, command, bot, right="info", bot_right=None)
    if arg[0] in ("on", "off", "yes", "no"):
        on = arg[0] in ("on", "yes")
        from . import api
        await api.set_greeting_switch(r.chat_id, "join" if key == "welcome" else "leave", not on)      # OFF = nothing is sent at all (no default greeting either)
        if sec["text"]:
            await store.save_settings(r.chat_id, lambda s: s[key].update(on=on))
        await store.log_action(r.chat_id, r.actor, None, f"{key}-{'on' if on else 'off'}")
        return await reply(m, f"✅ {key.capitalize()} is now <b>{'ON' if on else 'OFF'}</b>.")
    if arg[0] == "clean" and len(arg) > 1 and arg[1] in ("on", "off", "yes", "no"):
        return await _set_clean(m, r, key, arg[1] in ("on", "yes"))
    raise ModError(f"ℹ️ Usage: <code>/{key} on|off</code> or <code>/{key} clean on|off</code>")


async def _set_clean(m: Message, r, key: str, on: bool):
    await store.save_settings(r.chat_id, lambda s: s[key].update(clean=on))
    await store.log_action(r.chat_id, r.actor, None, f"clean{key}-{'on' if on else 'off'}")
    return await reply(m, f"🧽 Deleting the previous {key} message when a new one is sent: <b>{'ON' if on else 'OFF'}</b>.")


async def _clean_cmd(m: Message, command: CommandObject, bot: Bot, key: str):
    st = await store.get_settings(m.chat.id)
    arg = (command.args or "").strip().lower()
    if not arg:
        await perms.require_actor(bot, m.chat.id, m.from_user.id, None)
        return await reply(m, f"🧽 Clean {key}: <b>{'ON' if st[key].get('clean') else 'OFF'}</b>\n"
                              f"<code>/clean{key} on|off</code> - when ON, I delete my previous {key} message before sending the next one.")
    if arg not in ("on", "off", "yes", "no"):
        raise ModError(f"ℹ️ Usage: <code>/clean{key} on|off</code>")
    r = await prepare(m, command, bot, right="info", bot_right=None)
    await _set_clean(m, r, key, arg in ("on", "yes"))


@command("cleanwelcome", cat="settings", usage="/cleanwelcome [on|off]", desc="Delete the previous welcome message when a new one is sent (same as /welcome clean on|off)")
async def cmd_cleanwelcome(m: Message, command: CommandObject, bot: Bot):
    await _clean_cmd(m, command, bot, "welcome")


@command("cleangoodbye", cat="settings", usage="/cleangoodbye [on|off]", desc="Delete the previous goodbye message when a new one is sent (same as /goodbye clean on|off)")
async def cmd_cleangoodbye(m: Message, command: CommandObject, bot: Bot):
    await _clean_cmd(m, command, bot, "goodbye")


@command("welcome", cat="settings", usage="/welcome [on|off|clean on|off]", desc="Show the welcome status + a preview, or toggle it (on|off, clean on|off)", gate=False)
async def cmd_welcome(m: Message, command: CommandObject, bot: Bot):
    await _greeting_cmd(m, command, bot, "welcome")


@command("goodbye", cat="settings", usage="/goodbye [on|off|clean on|off]", desc="Show the goodbye status + a preview, or toggle it (on|off, clean on|off)", gate=False)
async def cmd_goodbye(m: Message, command: CommandObject, bot: Bot):
    await _greeting_cmd(m, command, bot, "goodbye")


async def _reset_greeting(m, command, bot, key):
    r = await prepare(m, command, bot, right="info", bot_right=None)
    await store.save_settings(r.chat_id, lambda s: s.update({key: {"on": False, "text": "", "clean": False}}))
    await store.log_action(r.chat_id, r.actor, None, f"reset{key}")
    await reply(m, f"🧹 {key.capitalize()} reset" + (" - the bot's default greeting is back." if key == "welcome" else "."))


@command("resetwelcome", cat="settings", usage="/resetwelcome", desc="Remove the custom welcome (the default greeting returns)")
async def cmd_resetwelcome(m: Message, command: CommandObject, bot: Bot):
    await _reset_greeting(m, command, bot, "welcome")


@command("resetgoodbye", cat="settings", usage="/resetgoodbye", desc="Remove the custom goodbye")
async def cmd_resetgoodbye(m: Message, command: CommandObject, bot: Bot):
    await _reset_greeting(m, command, bot, "goodbye")


# ------------------------------------------------------------------------------------------------------------ bot permissions
_BOT_RIGHTS = (("delete", "Delete messages", "/purge /spurge /del · locks · filters · clean-up"),
               ("restrict", "Ban users", "/ban /kick /mute /warn · captcha · raid / flood punishments"),
               ("invite", "Invite users via link", "join requests: Accept / Decline buttons (/request)"),
               ("pin", "Pin messages", "/pin /unpin"),
               ("info", "Change group info", "/settitle /setdescription"),
               ("promote", "Add new admins", "/promote /demote /setadmin /title"))


@command("botperms", cat="settings", usage="/botperms", desc="What I can and can't do in this group: my admin rights and the features each one powers", gate=False)
async def cmd_botperms(m: Message, command: CommandObject, bot: Bot):
    if m.from_user and throttled(m.from_user.id, "botperms", 10):
        return
    try:
        mem = await perms.bot_member(bot, m.chat.id, force=True)
    except Exception as e:
        raise ModError(perms.explain(e))
    if perms.status_of(mem) not in ("administrator", "creator"):
        return await reply(m, "🤖 <b>My permissions</b>\n\n❌ I'm <b>not an admin</b> here, so moderation commands, clean-up and join requests can't work.\n"
                              "Make me an admin (Group settings → Administrators), then run <code>/botperms</code> again.")
    lines, missing = ["🤖 <b>My permissions in " + esc(m.chat.title) + "</b>\n"], 0
    for key, label, feats in _BOT_RIGHTS:
        ok = perms.has_right(mem, key)
        missing += 0 if ok else 1
        lines.append(f"{'✅' if ok else '❌'} <b>{label}</b> - <i>{esc(feats)}</i>")
    lines.append("\n🟢 I have every right I use." if not missing else f"\n⚠️ {missing} right(s) missing: enable them for me under Group settings → Administrators → me.")
    await reply(m, "\n".join(lines))


# ------------------------------------------------------------------------------------------------------------ group info
@command("settitle", cat="settings", usage="/settitle <new title>", desc="Rename the group (needs 'Change group info' for me and you)")
async def cmd_settitle(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="info")
    title = " ".join(r.args)[:128]
    if not title:
        raise ModError("✍️ Usage: <code>/settitle New Group Name</code>")
    try:
        await tg(bot.set_chat_title, r.chat_id, title)
    except Exception as e:
        await store.log_action(r.chat_id, r.actor, None, "settitle", result="failed", detail=str(e)[:200])
        raise ModError(perms.explain(e))
    await store.log_action(r.chat_id, r.actor, None, "settitle", reason=title)
    await reply(m, f"✅ Group renamed to <b>{esc(title)}</b>.")


@command("setdescription", "setabout", cat="settings", usage="/setdescription <text>  (alias /setabout)", desc="Set the group's description / about text (max 255)")
async def cmd_setdescription(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="info")
    desc = " ".join(r.args)[:255]
    if not desc and not m.reply_to_message:
        raise ModError("✍️ Usage: <code>/setdescription text</code> (or reply to a message).")
    if not desc and m.reply_to_message:
        desc = (m.reply_to_message.text or m.reply_to_message.caption or "")[:255]
    try:
        await tg(bot.set_chat_description, r.chat_id, desc)
    except Exception as e:
        await store.log_action(r.chat_id, r.actor, None, "setdescription", result="failed", detail=str(e)[:200])
        raise ModError(perms.explain(e))
    await store.log_action(r.chat_id, r.actor, None, "setdescription")
    await reply(m, "✅ Group description updated.")


# ------------------------------------------------------------------------------------------------------------ slow mode / flood / warnings
@command("slowmode", cat="settings", usage="/slowmode <seconds|off>", desc="Minimum delay between a member's messages (I enforce it by deleting too-fast messages)")
async def cmd_slowmode(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="info", bot_right=None)
    if not r.args:
        ch = await tg(bot.get_chat, r.chat_id)
        nat = getattr(ch, "slow_mode_delay", None)
        return await reply(m, f"🐌 Slow mode: <b>{fmt_duration(r.st['slowmode']) if r.st['slowmode'] else 'off'}</b>"
                              + (f"\nTelegram's own slow mode (set by an admin in the app): {nat}s" if nat else "")
                              + "\n<i>Telegram gives bots no way to switch ITS slow mode on, so I enforce mine by deleting messages sent too soon (needs 'Delete messages').</i>")
    a = r.args[0].lower()
    secs = 0 if a in ("off", "0", "no") else (parse_duration(a) or (int(a) if a.isdigit() else -1))
    if secs < 0 or secs > 3600:
        raise ModError("⏱ Use seconds from 1 to 3600 (e.g. <code>/slowmode 10</code>, <code>/slowmode 1m</code>) or <code>off</code>.")
    if secs:
        await perms.require_bot(bot, r.chat_id, "delete")
    await store.save_settings(r.chat_id, lambda s: s.update(slowmode=secs))
    await store.log_action(r.chat_id, r.actor, None, "slowmode", detail=str(secs))
    await reply(m, f"🐌 Slow mode <b>{'OFF' if not secs else 'ON: 1 message per ' + fmt_duration(secs)}</b> (admins and approved members are exempt).")


# ---- anti-flood: two independent rules (consecutive + timer) that share one punishment -------------------------------------------------
def _punish_text(f: dict) -> str:
    act, dur = flood_punishment(f)
    if act in ("mute", "ban", "tmute", "tban"):
        verb = "mute" if "mute" in act else "ban"
        return f"{verb} for {fmt_duration(dur)}" if dur else f"{verb} (permanent)"
    return {"delete": "delete the messages only", "warn": "delete + warn", "kick": "kick"}.get(act, act)


def describe_flood(f: dict) -> str:
    c = int(f.get("consec") or 0)
    return ("🌊 <b>Anti-flood</b>  <i>(two independent rules - either one can trigger)</i>\n"
            + (f"• 🟢 Consecutive rule: <b>{c}</b> messages IN A ROW from one member (nobody else in between, each within 30s of the last) - the {c}th one triggers\n"
               if c else "• 🔴 Consecutive rule: off  → <code>/setflood 7</code>\n")
            + (f"• 🟢 Timer rule: MORE than <b>{f['limit']}</b> messages within <b>{f['window']}s</b>\n"
               if f["on"] else f"• 🔴 Timer rule: off  → <code>/setfloodtimer {f['limit']} {f['window']}s</code>\n")
            + f"👊 Punishment: <b>{_punish_text(f)}</b>  → <code>/floodmode</code>\n"
            + f"🧹 Delete ALL the flood messages (not only the last): <b>{'yes' if f.get('clear') else 'no'}</b>  → <code>/clearflood yes|no</code>\n"
            + "<i>Admins, approved members and the bot owner are never affected.</i>")


async def _need_flood_rights(bot: Bot, chat_id: int, action: str) -> None:
    await perms.require_bot(bot, chat_id, "delete")
    if action != "delete":
        await perms.require_bot(bot, chat_id, "restrict")


@command("flood", cat="settings", usage="/flood", desc="Show the current anti-flood settings: consecutive rule, timer rule, punishment, clear-flood")
async def cmd_flood(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right=None, bot_right=None)
    await reply(m, describe_flood(r.st["flood"]) + "\n\n<code>/setflood</code> · <code>/setfloodtimer</code> · <code>/floodmode</code> · <code>/clearflood</code>")


@command("setflood", cat="settings", usage="/setflood <n|off|no>   (n messages IN A ROW)   ·   older form: /setflood <n> <seconds> [action] = timer rule",
         desc="Anti-flood, consecutive rule: n messages in a row trigger the punishment. 'off' / 'no' switches ALL anti-flood off. With extra numbers it sets the timer rule like before")
async def cmd_setflood(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="info", bot_right=None)
    if not r.args:
        return await reply(m, describe_flood(r.st["flood"]) + "\n\nSet: <code>/setflood 7</code> (7 messages in a row) · off: <code>/setflood off</code>")
    a0 = r.args[0].lower()
    if a0 in ("off", "0", "no", "false"):
        await store.save_settings(r.chat_id, lambda s: s["flood"].update(on=False, consec=0))
        await store.log_action(r.chat_id, r.actor, None, "antiflood-off")
        return await reply(m, "🌊 Anti-flood <b>OFF</b> (consecutive rule and timer rule).")
    if not a0.isdigit() or not 2 <= int(a0) <= 50:
        raise ModError("🔢 The message count must be a number from 2 to 50 (or <code>off</code>). Example: <code>/setflood 7</code>")
    n = int(a0)
    f = r.st["flood"]
    if len(r.args) == 1:                                                      # NEW: consecutive rule
        await _need_flood_rights(bot, r.chat_id, f["action"])
        await store.save_settings(r.chat_id, lambda s: s["flood"].update(consec=n))
        await store.log_action(r.chat_id, r.actor, None, "setflood", detail=f"{n} in a row")
        return await reply(m, f"🌊 Consecutive anti-flood <b>ON</b>: <b>{n}</b> messages in a row → <b>{_punish_text(f)}</b>.\n"
                              "<i>The timer rule is unchanged (/flood shows both).</i>")
    window, action = f["window"], f["action"]                                 # older form: /setflood <n> [seconds] [action] = timer rule
    for a in r.args[1:]:
        if a.isdigit() and 2 <= int(a) <= 120:
            window = int(a)
        elif a.lower() in FLOOD_ACTIONS:
            action = a.lower()
        else:
            raise ModError(f"❓ I don't understand <b>{esc(a)}</b>. Use seconds (2-120) and/or an action: {', '.join(FLOOD_ACTIONS)}.")
    await _need_flood_rights(bot, r.chat_id, action)
    await store.save_settings(r.chat_id, lambda s: s["flood"].update(on=True, limit=n, window=window, action=action))
    await store.log_action(r.chat_id, r.actor, None, "setflood", detail=f"{n}/{window}s {action}")
    await reply(m, f"🌊 Timer anti-flood <b>ON</b>: more than {n} messages in {window}s → <b>{action}</b>.")


@command("setfloodtimer", cat="settings", usage="/setfloodtimer <count> <duration>  |  off",
         desc="Anti-flood, timer rule: MORE than <count> messages within <duration> (2s-2m) trigger the punishment, e.g. /setfloodtimer 10 30s")
async def cmd_setfloodtimer(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="info", bot_right=None)
    f = r.st["flood"]
    if not r.args:
        return await reply(m, describe_flood(f) + "\n\nSet: <code>/setfloodtimer 10 30s</code> · off: <code>/setfloodtimer off</code>")
    if r.args[0].lower() in ("off", "0", "no", "false"):
        await store.save_settings(r.chat_id, lambda s: s["flood"].update(on=False))
        await store.log_action(r.chat_id, r.actor, None, "setfloodtimer-off")
        return await reply(m, "🌊 Timer rule <b>OFF</b>." + (f" (The consecutive rule - {f['consec']} in a row - is still on; <code>/setflood off</code> switches everything off.)" if f.get("consec") else ""))
    if len(r.args) < 2 or not r.args[0].isdigit() or not 2 <= int(r.args[0]) <= 50:
        raise ModError("ℹ️ Usage: <code>/setfloodtimer &lt;count 2-50&gt; &lt;duration&gt;</code>, e.g. <code>/setfloodtimer 10 30s</code> (more than 10 messages in 30 seconds).")
    secs = parse_duration(r.args[1]) or (int(r.args[1]) if r.args[1].isdigit() else None)
    if not secs or not 2 <= secs <= 120:
        raise ModError("⏱ The time window must be between 2 seconds and 2 minutes, e.g. <code>30s</code> or <code>1m</code>.")
    n = int(r.args[0])
    await _need_flood_rights(bot, r.chat_id, f["action"])
    await store.save_settings(r.chat_id, lambda s: s["flood"].update(on=True, limit=n, window=secs))
    await store.log_action(r.chat_id, r.actor, None, "setfloodtimer", detail=f"{n}/{secs}s")
    await reply(m, f"🌊 Timer anti-flood <b>ON</b>: more than <b>{n}</b> messages within <b>{fmt_duration(secs)}</b> → <b>{_punish_text(f)}</b>.")


@command("floodmode", cat="settings", usage="/floodmode <ban|mute|kick|tban|tmute|delete|warn> [duration]",
         desc="What anti-flood does (both rules): ban / mute / kick are permanent-or-instant, tban / tmute are timed (default 1h), delete only removes messages")
async def cmd_floodmode(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="info", bot_right=None)
    f = r.st["flood"]
    if not r.args:
        return await reply(m, f"🌊 Anti-flood punishment: <b>{_punish_text(f)}</b>\nChange: <code>/floodmode tmute 1h</code> · <code>/floodmode ban</code> · <code>/floodmode delete</code>\nChoices: {', '.join(FLOOD_ACTIONS)}")
    act = r.args[0].lower()
    if act not in FLOOD_ACTIONS:
        raise ModError(f"❓ Unknown mode <b>{esc(act)}</b>. Choose one of: {', '.join(FLOOD_ACTIONS)}.")
    dur = None
    if len(r.args) > 1:
        dur = parse_duration(r.args[1])
        if dur is None or dur < 30:
            raise ModError("⏱ The duration must be at least 30 seconds, like <code>30m</code>, <code>2h</code> or <code>3d</code>.")
        if act not in ("tmute", "tban"):
            raise ModError(f"ℹ️ A duration only goes with <b>tmute</b> / <b>tban</b>. For a timed punishment use <code>/floodmode t{act if act in ('mute', 'ban') else 'mute'} {esc(r.args[1])}</code>.")
    if act in ("tmute", "tban"):
        new_dur = dur or 3600                                                 # no duration given -> 1 hour, stated in the reply
    elif act in ("mute", "ban"):
        new_dur = 0                                                           # 0 = permanent
    else:
        new_dur = int(f.get("duration") or 0)                                 # irrelevant for delete / warn / kick: keep what was stored
    await _need_flood_rights(bot, r.chat_id, act)
    await store.save_settings(r.chat_id, lambda s: s["flood"].update(action=act, duration=new_dur))
    await store.log_action(r.chat_id, r.actor, None, "floodmode", detail=f"{act} {new_dur}")
    now = (await store.get_settings(r.chat_id))["flood"]
    off = "" if (now["on"] or now.get("consec")) else "\n⚠️ No flood rule is on yet: <code>/setflood 7</code> or <code>/setfloodtimer 10 30s</code>."
    await reply(m, f"🌊 Anti-flood punishment: <b>{_punish_text(now)}</b>." + (" <i>(no duration given: 1 hour)</i>" if act in ("tmute", "tban") and not dur else "") + off)


_YES, _NO = ("yes", "on", "true", "1", "y"), ("no", "off", "false", "0", "n")


@command("clearflood", cat="settings", usage="/clearflood <yes|no|on|off>",
         desc="yes = when someone floods, delete ALL the flood messages they sent (needs 'Delete messages'); no = only the message that triggered it")
async def cmd_clearflood(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="info", bot_right=None)
    cur = bool(r.st["flood"].get("clear"))
    if not r.args:
        return await reply(m, f"🧹 Clear flood messages: <b>{'ON' if cur else 'OFF'}</b>\nSet: <code>/clearflood yes</code> · <code>/clearflood no</code>")
    a = r.args[0].lower()
    if a not in _YES + _NO:
        raise ModError("ℹ️ Say <code>/clearflood yes</code> or <code>/clearflood no</code> (on / off also work).")
    val = a in _YES
    if val:
        await perms.require_bot(bot, r.chat_id, "delete")
    await store.save_settings(r.chat_id, lambda s: s["flood"].update(clear=val))
    await store.log_action(r.chat_id, r.actor, None, "clearflood", detail="on" if val else "off")
    await reply(m, "🧹 Clear flood messages <b>ON</b>: the whole burst is deleted." if val else "🧹 Clear flood messages <b>OFF</b>: only the message that triggered it is deleted.")


@command("setwarnlimit", cat="settings", usage="/setwarnlimit <1-20>", desc="How many warnings trigger the automatic punishment")
async def cmd_setwarnlimit(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="info", bot_right=None)
    if not r.args or not r.args[0].isdigit() or not 1 <= int(r.args[0]) <= 20:
        raise ModError(f"🔢 Usage: <code>/setwarnlimit 3</code> (1-20). Now: <b>{r.st['warn']['limit']}</b>")
    n = int(r.args[0])
    await store.save_settings(r.chat_id, lambda s: s["warn"].update(limit=n))
    await store.log_action(r.chat_id, r.actor, None, "setwarnlimit", detail=str(n))
    await reply(m, f"⚠️ Warn limit is now <b>{n}</b>.")


@command("setwarnmode", cat="settings", usage="/setwarnmode <ban|kick|mute|tmute|tban> [duration]", desc="What happens at the warn limit")
async def cmd_setwarnmode(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="info", bot_right=None)
    w = r.st["warn"]
    if not r.args or r.args[0].lower() not in WARN_MODES:
        raise ModError(f"ℹ️ Usage: <code>/setwarnmode tmute 1h</code>. Modes: {', '.join(WARN_MODES)}. Now: <b>{w['mode']}</b>"
                       + (f" ({fmt_duration(w['duration'])})" if w["mode"] in ("tmute", "tban") else ""))
    mode = r.args[0].lower()
    dur = parse_duration(r.args[1]) if len(r.args) > 1 else None
    if mode in ("tmute", "tban") and dur is None:
        dur = int(w.get("duration") or 3600)
    if dur is not None and dur < 30:
        raise ModError("⏱ The shortest duration is 30 seconds.")
    await perms.require_bot(bot, r.chat_id, "restrict")
    await store.save_settings(r.chat_id, lambda s: s["warn"].update(mode=mode, **({"duration": dur} if dur else {})))
    await store.log_action(r.chat_id, r.actor, None, "setwarnmode", detail=mode)
    await reply(m, f"⚠️ At {w['limit']} warnings: <b>{mode}</b>" + (f" for {fmt_duration(dur)}" if mode in ("tmute", "tban") else "") + ".")


@command("setwarnexpire", cat="settings", usage="/setwarnexpire <duration|off>", desc="Warnings older than this stop counting (e.g. 30d)")
async def cmd_setwarnexpire(m: Message, command: CommandObject, bot: Bot):
    r = await prepare(m, command, bot, right="info", bot_right=None)
    a = (r.args[0].lower() if r.args else "")
    secs = 0 if a in ("off", "0", "never") else parse_duration(a)
    if secs is None:
        raise ModError(f"ℹ️ Usage: <code>/setwarnexpire 30d</code> or <code>off</code>. Now: <b>{fmt_duration(r.st['warn']['expire']) if r.st['warn']['expire'] else 'never'}</b>")
    await store.save_settings(r.chat_id, lambda s: s["warn"].update(expire=secs))
    await store.log_action(r.chat_id, r.actor, None, "setwarnexpire", detail=str(secs))
    await reply(m, "⚠️ Warnings now " + (f"expire after <b>{fmt_duration(secs)}</b>." if secs else "<b>never</b> expire."))
