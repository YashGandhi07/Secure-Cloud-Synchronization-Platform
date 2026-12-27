"""python -m pytest tests/test_expire.py: old copies go, the newest archive never does. Needs no Supabase."""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backup"))
from cloud_backup import expire


def test_old_copies_go_but_never_the_newest(tmp_path):
    (tmp_path / "files/a").mkdir(parents=True)
    for name, days in {"supabase-1.pcbak": 40, "supabase-2.pcbak": 10, "files/a/old.pcbak": 40, "files/a/new.pcbak": 1, "other.txt": 400}.items():
        (tmp_path / name).write_text("x")
        os.utime(tmp_path / name, (time.time() - days * 86400,) * 2)
    expire(tmp_path, 30)
    assert {p.name for p in tmp_path.rglob("*") if p.is_file()} == {"supabase-2.pcbak", "new.pcbak", "other.txt"}
    os.utime(tmp_path / "supabase-2.pcbak", (0, 0))
    expire(tmp_path, 30)
    assert (tmp_path / "supabase-2.pcbak").exists()
