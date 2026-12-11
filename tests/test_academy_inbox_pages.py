"""Academy inbox paging (pure: the database and sqlalchemy are stubbed)."""
import importlib.util
import os
import sys
import types
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load():
    names = ("sqlalchemy", "database", "database.models", "database.session", "utils", "utils.telegram")
    saved = {k: sys.modules.get(k) for k in names}
    sa = types.ModuleType("sqlalchemy"); sa.delete = sa.func = sa.select = None
    dm = types.ModuleType("database.models"); dm.AcademyInbox = object
    dm.aware = lambda d: d if d.tzinfo else d.replace(tzinfo=timezone.utc); dm.utcnow = lambda: datetime.now(timezone.utc)
    ds = types.ModuleType("database.session"); ds.db = None
    ut = types.ModuleType("utils.telegram"); ut.split_text = lambda t, n: [t]
    sys.modules.update({"sqlalchemy": sa, "database": types.ModuleType("database"), "database.models": dm,
                        "database.session": ds, "utils.telegram": ut})
    try:
        spec = importlib.util.spec_from_file_location("inbox_t", os.path.join(ROOT, "services", "academy_inbox.py"))
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    finally:
        for k, v in saved.items():
            if v is None: sys.modules.pop(k, None)
            else: sys.modules[k] = v
    return mod


class R:
    def __init__(self, text, at): self.text, self.created_at = text, at


def test_pages_pack_messages_and_never_exceed_telegram_limit():
    m = _load(); now = datetime.now(timezone.utc)
    rows = [R("x" * 1000, now - timedelta(minutes=i)) for i in range(10)]
    pages = m.build_pages(rows, now)
    assert len(pages) >= 3 and all(len(p) < 4096 for p in pages)
    assert "(1/%d)" % len(pages) in pages[0] and "(%d/%d)" % (len(pages), len(pages)) in pages[-1]


def test_empty_and_single_page():
    m = _load(); now = datetime.now(timezone.utc)
    assert m.build_pages([], now) == []
    assert len(m.build_pages([R("hi", now)], now)) == 1


def test_storage_is_bounded():
    m = _load()
    assert m.KEEP <= 10 and m.MAX_TEXT <= 1200 and m.KEEP_DAYS <= 7
