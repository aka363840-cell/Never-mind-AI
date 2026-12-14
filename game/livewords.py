"""Shared state for live words (filled by services/wordlive.py; pure data, no network here)."""
from __future__ import annotations

LEARNED: set[str] = set()                 # real words an online check confirmed: every word game accepts them from then on
LONG: dict[int, tuple[str, ...]] = {}     # live everyday words of 7..14 letters (Word Drop / Crash pools); empty -> the built-in lists
