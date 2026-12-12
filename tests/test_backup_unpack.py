"""/restoredb accepts a plain .db, a .zip or a .gz of it (a 40 MB backup does not fit Telegram's 20 MB bot download limit)."""
import gzip
import importlib.util
import os
import sqlite3
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _bk():
    spec = importlib.util.spec_from_file_location("bk_t", os.path.join(ROOT, "services", "backup.py"))
    m = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(m)
    except ModuleNotFoundError:
        pytest.skip("backup.py needs the app's dependencies")
    return m


def _db(path):
    c = sqlite3.connect(path); c.execute("create table t(x)"); c.executemany("insert into t values(?)", [(i,) for i in range(2000)]); c.commit(); c.close()


def test_plain_zip_gz_and_junk(tmp_path):
    bk = _bk()
    db = tmp_path / "a.db"; _db(db)
    # plain
    raw = tmp_path / "r1"; raw.write_bytes(db.read_bytes()); out = tmp_path / "o1.db"
    bk.unpack_upload(raw, out); assert out.read_bytes()[:15] == b"SQLite format 3"
    # zip (what /backupdb sends for a big file)
    z = bk.zip_backup(db); assert z.stat().st_size < db.stat().st_size
    out2 = tmp_path / "o2.db"; bk.unpack_upload(z, out2); assert sqlite3.connect(out2).execute("select count(*) from t").fetchone()[0] == 2000
    # gz
    g = tmp_path / "a.db.gz"; g.write_bytes(gzip.compress(db.read_bytes())); out3 = tmp_path / "o3.db"
    bk.unpack_upload(g, out3); assert out3.stat().st_size == db.stat().st_size
    # junk and a zip without a database
    j = tmp_path / "j"; j.write_bytes(b"hello world, not a db"); 
    with pytest.raises(ValueError): bk.unpack_upload(j, tmp_path / "o4.db")
    z2 = tmp_path / "n.zip"
    with zipfile.ZipFile(z2, "w") as zz: zz.writestr("note.txt", "hi")
    with pytest.raises(ValueError): bk.unpack_upload(z2, tmp_path / "o5.db")
    assert not (tmp_path / "o5.db").exists()
