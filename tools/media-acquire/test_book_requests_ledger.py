"""Tests for book_requests_ledger module."""

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

APP_DIR = Path(__file__).resolve().parent

def load_module():
    spec = importlib.util.spec_from_file_location(
        "book_requests_ledger", APP_DIR / "book_requests_ledger.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

@pytest.fixture
def db_path(tmp_path, monkeypatch):
    # Ensure default env variables do not interfere
    monkeypatch.delenv("BOOK_REQUESTS_DB", raising=False)
    monkeypatch.delenv("APPS_ROOT", raising=False)
    # Use a temporary directory for APPS_ROOT
    apps_root = tmp_path / "apps"
    apps_root.mkdir()
    monkeypatch.setenv("APPS_ROOT", str(apps_root))
    return apps_root / "book-requests" / "ledger.db"

def test_connect_without_a_path_uses_the_configured_place(db_path):
    load_module().connect().close()
    assert db_path.exists()

def test_connect_twice_schema(db_path):
    mod = load_module()
    conn1 = mod.connect(db_path)
    # first connection should set user_version to 1
    user_version = conn1.execute("PRAGMA user_version").fetchone()[0]
    assert user_version == 1
    conn2 = mod.connect(db_path)  # second connection on same DB
    user_version2 = conn2.execute("PRAGMA user_version").fetchone()[0]
    assert user_version2 == 1
    # both connections should be usable without error
    conn1.execute("SELECT 1").fetchone()
    conn2.execute("SELECT 1").fetchone()
    conn1.close()
    conn2.close()

def test_record_and_latest_roundtrip(db_path):
    mod = load_module()
    conn = mod.connect(db_path)
    payload = {"foo": 1, "bar": [2, 3]}
    row_id = mod.record(
        conn,
        request_key="key1",
        state="requested",
        source="bridge",
        requester="fixture-requester-a",
        media="ebook",
        title="Fixture Title A",
        author="Author",
        asin="ASIN123",
        isbn="ISBN123",
        language="en",
        note="note",
        payload=payload,
    )
    assert isinstance(row_id, int)
    latest = mod.latest(conn, "key1")
    assert latest is not None
    # fields from latest row match inserted values (except timestamps)
    for field, expected in [
        ("request_key", "key1"),
        ("state", "requested"),
        ("source", "bridge"),
        ("requester", "fixture-requester-a"),
        ("media", "ebook"),
        ("title", "Fixture Title A"),
        ("author", "Author"),
        ("asin", "ASIN123"),
        ("isbn", "ISBN123"),
        ("language", "en"),
        ("note", "note"),
        ("payload", json.dumps(payload, sort_keys=True)),
    ]:
        assert latest[field] == expected
    conn.close()

def test_invalid_values_raise(db_path):
    mod = load_module()
    conn = mod.connect(db_path)
    with pytest.raises(ValueError) as e_state:
        mod.record(conn, "k", "badstate", "bridge")
    assert "badstate" in str(e_state.value)
    with pytest.raises(ValueError) as e_source:
        mod.record(conn, "k", "requested", "badsource")
    assert "badsource" in str(e_source.value)
    with pytest.raises(ValueError) as e_media:
        mod.record(conn, "k", "requested", "bridge", media="badmedia")
    assert "badmedia" in str(e_media.value)
    # ensure no rows were inserted
    count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    assert count == 0
    conn.close()

def test_append_only_triggers(db_path):
    mod = load_module()
    conn = mod.connect(db_path)
    row_id = mod.record(conn, "k", "requested", "bridge")
    # Attempt UPDATE -> should raise DatabaseError
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE events SET state='in_chaptarr' WHERE id=?", (row_id,))
    # Verify state unchanged
    state = conn.execute("SELECT state FROM events WHERE id=?", (row_id,)).fetchone()[0]
    assert state == "requested"
    # Attempt DELETE -> should raise DatabaseError
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM events WHERE id=?", (row_id,))
    # Row still exists
    still = conn.execute("SELECT COUNT(*) FROM events WHERE id=?", (row_id,)).fetchone()[0]
    assert still == 1
    conn.close()

def test_record_if_changed_behavior(db_path):
    mod = load_module()
    conn = mod.connect(db_path)
    # first insert
    rid1 = mod.record_if_changed(conn, "k2", "requested", "bridge")
    assert isinstance(rid1, int)
    # same state again -> None
    rid2 = mod.record_if_changed(conn, "k2", "requested", "bridge")
    assert rid2 is None
    # different state -> insert
    rid3 = mod.record_if_changed(conn, "k2", "searching", "bridge")
    assert isinstance(rid3, int)
    # back to an earlier state -> insert: the newest row counts, not the oldest
    assert isinstance(mod.record_if_changed(conn, "k2", "requested", "bridge"), int)
    # confirm three rows total
    total = conn.execute("SELECT COUNT(*) FROM events WHERE request_key='k2'").fetchone()[0]
    assert total == 3
    conn.close()

def test_current_view_and_counts(db_path):
    mod = load_module()
    conn = mod.connect(db_path)
    # create two keys with multiple events
    # key A first event with requester and title, later event changes state and nulls title
    ts1 = "2023-01-01T00:00:00Z"
    ts2 = "2023-01-02T00:00:00Z"
    conn.execute(
        "INSERT INTO events (request_key, ts, source, state, requester, title) VALUES (?,?,?,?,?,?)",
        ("A", ts1, "bridge", "requested", "fixture-requester-a", "Fixture Title B"),
    )
    conn.execute(
        "INSERT INTO events (request_key, ts, source, state, title) VALUES (?,?,?,?,?)",
        ("A", ts2, "bridge", "downloaded", None),
    )
    # key B with single event
    conn.execute(
        "INSERT INTO events (request_key, ts, source, state, requester, title) VALUES (?,?,?,?,?,?)",
        ("B", ts1, "abr", "requested", "fixture-requester-b", "Fixture Title C"),
    )
    conn.commit()
    cur = mod.current(conn)
    # Should have two rows (latest per key)
    assert len(cur) == 2
    # Verify that for key A, requester and title come from the first event
    a_row = next(r for r in cur if r["request_key"] == "A")
    assert a_row["requester"] == "fixture-requester-a"
    assert a_row["title"] == "Fixture Title B"
    # latest state for A should be 'downloaded'
    assert a_row["state"] == "downloaded"
    # Counts per state
    counts = mod.counts(conn)
    assert counts["downloaded"] == 1
    assert counts["requested"] == 1
    # Ensure every state key present
    for s in mod.STATES:
        assert s in counts
    # Counts by requester
    by_req = mod.counts_by_requester(conn)
    assert by_req["fixture-requester-a"]["downloaded"] == 1
    assert by_req["fixture-requester-b"]["requested"] == 1
    # Ensure all states present for each requester
    for req_dict in by_req.values():
        for s in mod.STATES:
            assert s in req_dict
    conn.close()

def test_cli_report(tmp_path, monkeypatch):
    mod = load_module()
    monkeypatch.delenv("BOOK_REQUESTS_DB", raising=False)
    monkeypatch.delenv("APPS_ROOT", raising=False)
    # create a DB with a few rows
    db_file = tmp_path / "ledger.db"
    conn = mod.connect(db_file)
    mod.record(conn, "X", "requested", "bridge")
    mod.record(conn, "Y", "downloaded", "abr")
    conn.close()
    # Run CLI via subprocess
    result = subprocess.run(
        [sys.executable, str(APP_DIR / "book_requests_ledger.py"), "--db", str(db_file), "report"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    data = json.loads(result.stdout)
    assert data["total"] == 2
    assert data["by_state"]["requested"] == data["by_state"]["downloaded"] == 1
    assert data["by_requester"]["<none>"]["requested"] == 1

def test_cli_report_requires_db_configuration(tmp_path, monkeypatch):
    monkeypatch.setenv("BOOK_REQUESTS_DB", "")
    monkeypatch.setenv("APPS_ROOT", "")
    result = subprocess.run(
        [sys.executable, str(APP_DIR / "book_requests_ledger.py"), "report"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert "BOOK_REQUESTS_DB" in result.stderr
    assert "APPS_ROOT" in result.stderr
    assert result.stdout == ""
    assert not list(tmp_path.iterdir())


def test_default_db_path_respects_env(monkeypatch, tmp_path):
    mod = load_module()
    monkeypatch.setenv("APPS_ROOT", str(tmp_path / "apps_root"))
    # Set BOOK_REQUESTS_DB directly
    custom = tmp_path / "custom.db"
    monkeypatch.setenv("BOOK_REQUESTS_DB", str(custom))
    path = mod.default_db_path()
    assert path == custom
    # Unset BOOK_REQUESTS_DB to use APPS_ROOT
    monkeypatch.delenv("BOOK_REQUESTS_DB", raising=False)
    expected = Path(os.environ["APPS_ROOT"]) / "book-requests" / "ledger.db"
    assert mod.default_db_path() == expected


@pytest.mark.parametrize("env_value", [None, ""], ids=["unset", "empty"])
def test_default_db_path_requires_configuration(monkeypatch, env_value):
    for name in ("BOOK_REQUESTS_DB", "APPS_ROOT"):
        if env_value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, env_value)
    with pytest.raises(RuntimeError, match="BOOK_REQUESTS_DB or APPS_ROOT"):
        load_module().default_db_path()


def test_current_takes_request_fields_from_first_event(db_path):
    mod = load_module()
    conn = mod.connect(db_path)
    mod.record(conn, "k", "requested", "bridge", requester="fixture-requester-a", title="Fixture Title D", media="ebook")
    mod.record(conn, "k", "searching", "bridge", requester=None, title="Fixture Title E")
    mod.record(conn, "k", "grabbed", "bridge", requester="fixture-requester-b", title="Fixture Title F")
    for row in (mod.latest(conn, "k"), mod.current(conn)[0]):
        assert row["requester"] == "fixture-requester-a"
        assert row["title"] == "Fixture Title D"
        assert row["state"] == "grabbed"
    conn.close()


def test_first_ts_and_requester_from_lowest_id(db_path):
    mod = load_module()
    conn = mod.connect(db_path)
    mod.record(conn, "k", "requested", "bridge", requester="fixture-requester-a", ts="2026-10-02T00:00:00Z")
    mod.record(conn, "k", "searching", "bridge", requester="fixture-requester-b", ts="2026-10-01T00:00:00Z")
    row = mod.latest(conn, "k")
    assert row["first_ts"] == "2026-10-02T00:00:00Z"
    assert row["requester"] == "fixture-requester-a"
    conn.close()


def test_empty_book_requests_db_falls_back_to_apps_root(db_path, monkeypatch):
    mod = load_module()
    monkeypatch.setenv("BOOK_REQUESTS_DB", "")
    assert mod.default_db_path() == db_path


def test_connect_migrates_old_current_view(db_path):
    mod = load_module()
    mod.connect(db_path).close()
    raw = sqlite3.connect(str(db_path))
    raw.execute("DROP VIEW current")
    raw.execute("CREATE VIEW current AS SELECT 1 AS x FROM events")
    raw.commit()
    raw.close()
    conn = mod.connect(db_path)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(current)")]
    assert {"request_key", "state", "first_ts"} <= set(cols)
    conn.close()


def test_two_connections_both_record(db_path):
    mod = load_module()
    c1 = mod.connect(db_path)
    c2 = mod.connect(db_path)
    i1 = mod.record(c1, "a", "requested", "bridge")
    i2 = mod.record(c2, "b", "requested", "bridge")
    assert i1 != i2
    assert c1.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 2
    c1.close()
    c2.close()


def test_empty_db_counts_and_counts_by_requester_after_one_request(db_path):
    mod = load_module()
    conn = mod.connect(db_path)

    # fresh empty DB -> counts() has every state in STATES with 0
    cnts = mod.counts(conn)
    assert set(cnts.keys()) == set(mod.STATES)
    for s in mod.STATES:
        assert cnts[s] == 0

    # counts_by_requester() == {}
    assert mod.counts_by_requester(conn) == {}

    # after one fixture request, the requester dict has all STATES keys
    mod.record(conn, "key1", "requested", "intake", requester="fixture-requester-c", title="Fixture Title G")
    by_req = mod.counts_by_requester(conn)
    assert set(by_req.keys()) == {"fixture-requester-c"}
    assert set(by_req["fixture-requester-c"].keys()) == set(mod.STATES)
    assert by_req["fixture-requester-c"]["requested"] == 1
    for s in mod.STATES:
        if s != "requested":
            assert by_req["fixture-requester-c"][s] == 0

    conn.close()
