"""NSFW Guard - listed in /modhelp, but NOT active on this bot: every use of it only answers "contact the owner".
Nothing is scanned or deleted and no setting is stored. (The real scanner needs a heavy image engine this host does not run.)"""
from __future__ import annotations

from aiogram.types import Message

from .base import command, reply

UNAVAILABLE = ("🔞 <b>NSFW Guard</b> is not available right now.\n"
               "This feature is currently disabled on this bot. Please contact the bot owner to get it enabled.")


@command("nsfw", "nsfwguard", cat="guard", prefix="/!.", gate=False,
         usage="/nsfw [on|off | delete on|off | mode none|warn|mute|ban | level low|normal|high | safe|safepack (reply) | ban|banpack (reply) | test (reply) | clear]",
         desc="NSFW Guard - detects and deletes explicit photos, stickers, GIFs and videos using dual AI models (NudeNet + GantMan ONNX); "
              "normal stickers, cartoons and selfies stay safe; 3 NSFW media in 10 seconds = auto mute. "
              "Status: not available right now - contact the bot owner")
async def cmd_nsfw(m: Message):
    await reply(m, UNAVAILABLE)
