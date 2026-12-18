"""Live web / news search through the `ddgs` package (DuckDuckGo, no API key). It scrapes DuckDuckGo, so from a server it can be
rate-limited now and then: every call returns None on any problem and never raises."""
from __future__ import annotations

import asyncio
import logging

log = logging.getLogger(__name__)
TIMEOUT = 10.0


def _run(kind: str, query: str, n: int) -> list[dict]:
    from ddgs import DDGS                                  # imported late: the bot still starts if the package is missing
    d = DDGS(timeout=8)
    rows = d.news(query, max_results=n) if kind == "news" else d.text(query, max_results=n)
    return list(rows or [])


async def _search(kind: str, query: str, n: int) -> list[dict] | None:
    try:
        return await asyncio.wait_for(asyncio.to_thread(_run, kind, query, n), TIMEOUT)
    except Exception:
        log.info("ddgs %s search failed", kind, exc_info=True)
        return None


async def web(query: str, n: int = 6) -> list[dict] | None:
    return await _search("text", query, n)


async def news(query: str, n: int = 6) -> list[dict] | None:
    return await _search("news", query, n)
