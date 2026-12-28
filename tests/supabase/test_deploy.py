"""Deployments that go wrong: a migration that fails, one that is killed half way, and a release whose functions can't be sent."""
import os
import shutil
import signal
import subprocess
import time

import pytest
from conftest import ROOT

VERSION = "29991231000000"


@pytest.fixture
def migrate(tmp_path, owner):
    """Applies one more migration to the local database, from a copy of the project."""
    shutil.copytree(ROOT / "supabase", tmp_path / "supabase", ignore=shutil.ignore_patterns(".temp", ".branches"))

    def start(sql):
        (tmp_path / f"supabase/migrations/{VERSION}_test.sql").write_text(sql)
        return subprocess.Popen([ROOT / "scripts/supabase.sh", "migration", "up", "--local", "--workdir", str(tmp_path)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    yield start
    owner.execute("drop table if exists cloud.half")
    owner.execute("delete from supabase_migrations.schema_migrations where version = %s", (VERSION,))


def left_behind(owner):
    return (owner.execute("select to_regclass('cloud.half') is not null").fetchone()[0],
            owner.execute("select count(*) from supabase_migrations.schema_migrations where version = %s", (VERSION,)).fetchone()[0])


def test_a_failing_migration_leaves_nothing_and_can_be_corrected(migrate, owner):
    p = migrate("create table cloud.half (a int);\nselect 1 / 0;\n")
    out = p.communicate(timeout=60)[0]
    assert p.returncode != 0 and "division by zero" in out, out
    assert left_behind(owner) == (False, 0)
    p = migrate("create table cloud.half (a int);\nalter table cloud.half enable row level security;\n")
    assert p.wait(60) == 0 and left_behind(owner) == (True, 1)


def test_a_migration_killed_half_way_leaves_nothing(migrate, owner, ana):
    p = migrate("create table cloud.half (a int);\nselect pg_sleep(30);\n")
    for _ in range(100):
        if owner.execute("select count(*) from pg_stat_activity where query like '%%pg_sleep(30)%%' and pid <> pg_backend_pid()").fetchone()[0]:
            break
        time.sleep(0.1)
    else:
        pytest.fail("the migration never started")
    os.killpg(p.pid, signal.SIGKILL)
    owner.execute("select pg_terminate_backend(pid) from pg_stat_activity where query like '%%pg_sleep(30)%%' and pid <> pg_backend_pid()")     # what a lost connection leads to
    time.sleep(0.5)
    assert left_behind(owner) == (False, 0)
    assert ana.rpc("me").status == 200


@pytest.mark.parametrize("broken, steps", [("db", ["link", "db"]), ("functions", ["link", "db", "config", "ssl-enforcement", "functions"])])
def test_a_failed_release_stops_and_is_reported(tmp_path, broken, steps):
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts/deploy.sh", tmp_path / "scripts")
    for path, text in {"scripts/supabase.sh": f'echo "$1" >> steps; [ "$1" != {broken} ]', "bin/curl": 'echo "$@" >> told', "bin/git": "echo v1"}.items():
        file = tmp_path / path
        file.parent.mkdir(exist_ok=True)
        file.write_text(f"#!/bin/bash\n{text}\n")
        file.chmod(0o755)
    r = subprocess.run([tmp_path / "scripts/deploy.sh", "ref"], env={**os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}", "DEPLOY_TOKEN": "t"}, capture_output=True, text=True)
    assert r.returncode != 0 and "is live" not in r.stdout
    assert (tmp_path / "steps").read_text().split() == steps                    # nothing after the step that failed
    assert '"status":"failed"' in (tmp_path / "told").read_text()
