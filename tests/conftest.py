"""The Academy sends no private messages by default (owner request 2026-12-11). The existing Academy tests exercise the DM code
paths, so they run with the switch ON; tests/test_academy_dms_off.py checks the default."""
import os

os.environ.setdefault("ACADEMY_DMS", "1")
