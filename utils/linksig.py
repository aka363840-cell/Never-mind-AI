"""HMAC signing for the Mini App -> bot link (shared secret ELLA_LINK_SECRET). Pure, no imports from the bot."""
from __future__ import annotations

import hashlib
import hmac
import time

MAX_SKEW = 60


def sign(secret: str, uid: int, ts: int) -> str:
    return hmac.new(secret.encode(), f"{uid}.{ts}".encode(), hashlib.sha256).hexdigest()


def verify(secret: str, uid: int, ts: int, sig: str, now: float | None = None) -> bool:
    if not secret or not sig:
        return False
    if abs((now if now is not None else time.time()) - ts) > MAX_SKEW:
        return False
    return hmac.compare_digest(sign(secret, uid, ts), sig)
