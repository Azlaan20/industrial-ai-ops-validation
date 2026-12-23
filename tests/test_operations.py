"""Migrations, backup, restore and the command line."""

import contextlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import ROUTINE

from industrial_ops import cli
from industrial_ops.database import Database


def test_migrations_run_once_and_refuse_a_newer_database(tmp_path):
    db = Database(tmp_path / "m.sqlite3")
    assert db.pending_migrations() == [
        "0001_initial.sql",
        "0002_mock_receiver.sql",
        "0003_approval_guard.sql",
        "0004_bound_approvals.sql",
        "0005_work_orders.sql",
    ]
    assert len(db.migrate()) == 5 and db.migrate() == [] and db.pending_migrations() == []
    with db.write() as c:
        c.execute("INSERT INTO schema_migrations VALUES('9999_future.sql')")
    with pytest.raises(RuntimeError, match="newer"):
        db.migrate()


def test_failed_migration_leaves_nothing_behind(tmp_path, monkeypatch):
    folder = tmp_path / "migrations"
    folder.mkdir()
    (folder / "0001_bad.sql").write_text("CREATE TABLE a(x);\nCREATE TABLE a(x);\n")
    monkeypatch.setattr("industrial_ops.database.MIGRATIONS", folder)
    db = Database(tmp_path / "bad.sqlite3")
    with pytest.raises(sqlite3.OperationalError):
        db.migrate()
    with db.read() as c:
        assert c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='a'").fetchone()[0] == 0


def test_failed_transaction_rolls_back(plant):
    with pytest.raises(RuntimeError), plant.store.db.write() as db:
        db.execute("DELETE FROM api_tokens")
        raise RuntimeError
    assert plant.call("operator", "GET", "/incidents").status_code == 200


def test_backup_and_restore_bring_back_the_exact_state(plant, tmp_path):
    incident = plant.approved()
    head = plant.store.verify_audit()["head"]
    copy = plant.store.db.backup(tmp_path / "backups" / "one.sqlite3")
    plant.worker.tick()
    assert plant.get(incident["id"])["status"] == "mock_dispatched"
    plant.store.db.restore(copy)
    assert plant.get(incident["id"])["status"] == "approved_for_mock_dispatch" and plant.receipts() == []
    assert plant.store.verify_audit() == {"intact": True, "entries": 2, "head": head}
    with pytest.raises(FileExistsError):
        plant.store.db.backup(copy)


def test_restore_refuses_a_file_that_is_not_a_backup(plant, tmp_path):
    (tmp_path / "junk").write_bytes(b"not a database" * 100)
    with pytest.raises(sqlite3.DatabaseError):
        plant.store.db.restore(tmp_path / "junk")
    with pytest.raises(FileNotFoundError):
        plant.store.db.restore(tmp_path / "missing")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("INDUSTRIAL_OPS_DB", str(tmp_path / "cli.sqlite3"))
    monkeypatch.setenv("INDUSTRIAL_OPS_RULES_ONLY", "1")
    return tmp_path


def test_setup_creates_distinct_secrets_once_and_does_not_print_them(home, capsys):
    assert cli.main(["init"]) == 0
    secrets = json.loads((home / ".local/credentials.json").read_text())
    values = [*secrets["users"].values(), *secrets["tokens"].values()]
    assert len(set(values)) == 5 and min(map(len, values)) >= 24
    assert not any(v in capsys.readouterr().out for v in values)
    before = (home / ".local/credentials.json").read_text()
    assert cli.main(["init"]) == 0 and (home / ".local/credentials.json").read_text() == before


def test_seed_audit_backup_and_redact_commands(home, capsys):
    cli.main(["init"])
    cli.main(["seed"])
    cli.main(["seed"])
    assert "Added 10" in capsys.readouterr().out
    assert cli.main(["verify-audit"]) == 0
    assert cli.main(["backup", "copy.sqlite3"]) == 0
    assert cli.main(["restore", "copy.sqlite3"]) == 2
    assert cli.main(["restore", "copy.sqlite3", "--yes"]) == 0
    assert cli.main(["redact", "--older-than-days", "1"]) == 0


def test_openapi_command_matches_the_committed_file(home, capsys):
    from pathlib import Path

    cli.main(["openapi"])
    committed = Path(__file__).parents[1] / "docs" / "openapi.json"
    assert json.loads(capsys.readouterr().out) == json.loads(committed.read_text(encoding="utf-8"))


def test_log_lines_are_json_without_report_text(plant):
    import logging

    from industrial_ops.web import JsonFormatter

    records = []
    handler = logging.Handler()
    handler.emit = lambda r: records.append(JsonFormatter().format(r))
    logger = logging.getLogger("industrial_ops")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        plant.incident()
    finally:
        logger.removeHandler(handler)
    entry = json.loads(records[-1])
    assert entry["path"] == "/api/v1/incidents" and entry["status"] == 201 and ROUTINE not in "".join(records)


def test_a_database_of_another_program_is_refused_and_left_alone(tmp_path):
    path = tmp_path / "starter.sqlite3"
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE tickets(id TEXT)")
    with pytest.raises(RuntimeError, match="starter"):
        Database(path).migrate()
    with contextlib.closing(sqlite3.connect(path)) as db:
        assert [r[0] for r in db.execute("SELECT name FROM sqlite_master")] == ["tickets"]


def test_a_busy_database_is_reported_as_such(plant, monkeypatch):
    def locked(*_, **__):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(plant.store, "search", locked)
    r = plant.call("reviewer", "GET", "/incidents")
    assert r.status_code == 503 and r.headers["Retry-After"] == "2" and r.json()["error"]["code"] == "busy"


def test_writers_wait_in_line(plant):
    """Many writers at once, longer than any of them would like: nobody fails and nothing is lost."""
    db = plant.store.db
    with db.write() as c:
        c.execute("CREATE TABLE counter(n INTEGER)")
        c.execute("INSERT INTO counter VALUES(0)")

    def add(_):
        with db.write() as c:
            n = c.execute("SELECT n FROM counter").fetchone()[0]
            c.execute("UPDATE counter SET n=?", (n + 1,))

    with ThreadPoolExecutor(16) as pool:
        list(pool.map(add, range(200)))
    with db.read() as c:
        assert c.execute("SELECT n FROM counter").fetchone()[0] == 200
