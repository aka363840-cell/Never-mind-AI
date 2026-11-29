"""Tiny read-only HTTP API the Ella Gaming Mini App calls to show a player's bot profile.

Off unless ELLA_LINK_SECRET is set. One endpoint: POST /link/profile {"uid":..,"ts":..} + header X-Sig (HMAC, see
utils/linksig.py). It never changes anything - no diamonds are given or taken over this link."""
from __future__ import annotations

import logging
import os

from aiohttp import web

from database.models import User
from database.session import db
from game.rules import R
from services import economy
from utils import linksig

log = logging.getLogger(__name__)


async def profile_data(uid: int) -> dict | None:
    async with db.tx() as s:
        u = await s.get(User, uid)
        if u is None or u.is_banned:
            return None
        w = await economy.wallet_of(s, uid)
    try:
        streak = await economy.streak_of(uid)
    except Exception:
        streak = 0
    return {"name": u.first_name or "Player", "level": u.level, "xp": u.xp, "xp_need": u.level * R.xp_per_level,
            "diamonds": w.balance, "bank": w.bank, "kills": u.kills, "wins": u.wins, "streak": streak,
            "title": u.title or ""}


async def _profile(request: web.Request) -> web.Response:
    secret = os.getenv("ELLA_LINK_SECRET", "")
    try:
        body = await request.json()
        uid, ts = int(body["uid"]), int(body["ts"])
    except Exception:
        return web.json_response({"error": "bad_request"}, status=400)
    if not linksig.verify(secret, uid, ts, request.headers.get("X-Sig", "")):
        return web.json_response({"error": "unauthorized"}, status=401)
    d = await profile_data(uid)
    if d is None:
        return web.json_response({"linked": False})
    return web.json_response({"linked": True, **d})


async def start() -> web.AppRunner | None:
    if not os.getenv("ELLA_LINK_SECRET", "").strip():
        return None
    app = web.Application(client_max_size=1024)
    app.router.add_post("/link/profile", _profile)
    app.router.add_get("/link/health", lambda r: web.json_response({"ok": True}))
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", "8081"))
    await web.TCPSite(runner, "0.0.0.0", port).start()
    log.info("Mini App link API listening on :%s", port)
    return runner
