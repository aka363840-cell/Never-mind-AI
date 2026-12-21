"""/getsong <song> - music search + audio delivery (see services/getsong.py). Also inline: type @<bot> song name in any chat."""
import hashlib
import html
import logging

from aiogram import Router
from aiogram.types import InlineQuery, InlineQueryResultArticle, InlineQueryResultAudio, InputTextMessageContent

from services import getsong as G
from services.getsong import router as _cmd_router

log = logging.getLogger(__name__)
router = Router(name="getsong_all")
router.include_router(_cmd_router)


@router.inline_query()
async def inline_songs(iq: InlineQuery):
    """@bot kesariya -> the songs right in the chat's search bar; picking one posts it as audio."""
    q = (iq.query or "").strip()[:100]
    if len(q) < 2:
        hint = InlineQueryResultArticle(id="hint", title="🎵 Type a song name",
                                        description="@bot kesariya  ·  pick a result and it is sent as audio",
                                        input_message_content=InputTextMessageContent(message_text="🎵 Type @bot and a song name in any chat to search songs."))
        return await iq.answer([hint], cache_time=5, is_personal=True)
    songs = await G.search(q)
    if not songs:
        none = InlineQueryResultArticle(id="none", title="❌ Nothing found", description="Check the spelling or add the artist name",
                                        input_message_content=InputTextMessageContent(message_text=f"❌ No song found for: {q}"))
        return await iq.answer([none], cache_time=10, is_personal=True)
    who = f'<a href="tg://user?id={int(iq.from_user.id)}">{html.escape((iq.from_user.full_name or "User")[:40])}</a>'
    out = []
    for sg in songs:
        rid = hashlib.sha1(sg["url"].encode()).hexdigest()[:32]
        out.append(InlineQueryResultAudio(id=rid, audio_url=sg["url"], title=sg["title"], performer=sg["artist"],
                                          audio_duration=sg["duration"] or None, caption=f"🎧 Requested by {who}", parse_mode="HTML"))
    await iq.answer(out, cache_time=300, is_personal=True)
