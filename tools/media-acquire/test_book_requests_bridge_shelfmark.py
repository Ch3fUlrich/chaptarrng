"""Tests for request ledger synchronization."""

import json
from pathlib import Path

import pytest

import book_requests_bridge as mod
import book_requests_ledger as ledger
from book_requests_shelfmark import plan_shelfmark_events, shelfmark_key_count
from test_book_requests_bridge import make_item
from test_book_requests_shelfmark import make_users_db


@pytest.fixture(autouse=True)
def abr_environment(monkeypatch):
    monkeypatch.setenv("ABR_URL", "https://abr.example.test")
    monkeypatch.setenv("ABR_API", "fixture-key")


def _make_shelfmark_test_db(path: Path) -> None:
    conn = make_users_db(path)
    conn.execute("INSERT INTO users (id, username) VALUES (1, 'u1')")
    conn.execute(
        "INSERT INTO download_requests (id, user_id, status, delivery_state, content_type, book_data) "
        "VALUES (1, 1, 'pending', 'none', 'epub', '{\"title\": \"Shelf Book\", \"author\": \"Auth 1\"}')"
    )
    conn.execute(
        "INSERT INTO download_history (task_id, user_id, username, request_id, title, author, content_type, final_status) "
        "VALUES ('dl-task-1', 1, 'u1', NULL, 'Direct Book', 'Auth 2', 'audio', 'complete')"
    )
    conn.commit()
    conn.close()


def test_bridge_shelfmark_end_to_end_twice(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(mod, "fetch", lambda base_url, filt, tok: [make_item("B1", "Book 1", ["u1"])])
    ledger_db = tmp_path / "ledger.db"
    shelfmark_db = tmp_path / "users.db"
    _make_shelfmark_test_db(shelfmark_db)

    # First run: writes ABR + Shelfmark rows
    mod.main(["--db", str(ledger_db), "--shelfmark-db", str(shelfmark_db)])
    out1 = capsys.readouterr().out.strip().splitlines()[-1]
    summary1 = json.loads(out1)
    assert summary1["abr_requests"] == 1
    assert summary1["ledger_abr_open"] == 1
    assert summary1["match"] is True
    assert summary1["shelfmark_requests"] == 2
    assert summary1["ledger_shelfmark_open"] == 2
    assert summary1["shelfmark_match"] is True
    assert summary1["new"] == 3

    conn = mod.connect(ledger_db)
    cnt1 = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    assert cnt1 == 3
    conn.close()

    # Second run: writes 0 rows
    mod.main(["--db", str(ledger_db), "--shelfmark-db", str(shelfmark_db)])
    out2 = capsys.readouterr().out.strip().splitlines()[-1]
    summary2 = json.loads(out2)
    assert summary2["new"] == 0
    assert summary2["changed"] == 0
    assert summary2["lost"] == 0
    assert summary2["match"] is True
    assert summary2["shelfmark_match"] is True

    conn = mod.connect(ledger_db)
    cnt2 = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    assert cnt2 == cnt1
    conn.close()


def test_bridge_missing_shelfmark_db_skips(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(mod, "fetch", lambda base_url, filt, tok: [make_item("B1", "Book 1", ["u1"])])
    ledger_db = tmp_path / "ledger.db"
    missing_db = tmp_path / "missing_users.db"

    mod.main(["--db", str(ledger_db), "--shelfmark-db", str(missing_db)])
    out = capsys.readouterr().out
    assert f"SKIP-SHELFMARK {missing_db} missing" in out
    summary = json.loads(out.strip().splitlines()[-1])
    assert summary["abr_requests"] == 1
    assert summary["match"] is True
    assert summary["shelfmark_requests"] == 0
    assert summary["ledger_shelfmark_open"] == 0
    assert summary["shelfmark_match"] is True

    conn = mod.connect(ledger_db)
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
    conn.close()


def test_bridge_shelfmark_dry_run_writes_zero(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(mod, "fetch", lambda base_url, filt, tok: [make_item("B1", "Book 1", ["u1"])])
    ledger_db = tmp_path / "ledger.db"
    shelfmark_db = tmp_path / "users.db"
    _make_shelfmark_test_db(shelfmark_db)

    mod.main(["--dry-run", "--db", str(ledger_db), "--shelfmark-db", str(shelfmark_db)])
    out = capsys.readouterr().out.strip().splitlines()[-1]
    summary = json.loads(out)
    assert summary["shelfmark_requests"] == 2
    assert summary["ledger_shelfmark_open"] == 2
    assert summary["shelfmark_match"] is True

    conn = mod.connect(ledger_db)
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
    conn.close()


def test_bridge_unreadable_shelfmark_db_continues_abr(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(mod, "fetch", lambda base_url, filt, tok: [make_item("B1", "Book 1", ["u1"])])
    ledger_db = tmp_path / "ledger.db"
    bad_db = tmp_path / "bad.db"
    bad_db.write_text("not a valid sqlite database file")

    mod.main(["--db", str(ledger_db), "--shelfmark-db", str(bad_db)])
    out = capsys.readouterr().out
    assert "WARN-SHELFMARK-UNREADABLE" in out
    summary = json.loads(out.strip().splitlines()[-1])
    assert summary["shelfmark_ok"] is False
    assert summary["abr_requests"] == 1
    assert summary["ledger_abr_open"] == 1
    assert summary["match"] is True
    assert summary["new"] == 1

    conn = mod.connect(ledger_db)
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
    conn.close()


def test_bridge_shelfmark_empty_brake_applies_abr(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(mod, "fetch", lambda base_url, filt, tok: [make_item("B1", "Book 1", ["u1"])])
    ledger_db = tmp_path / "ledger.db"
    conn = mod.connect(ledger_db)
    for i in range(6):
        ledger.record(conn, f"shelfmark:req:{i}", "requested", "bridge", requester="u", media="ebook", title=f"T{i}")
    conn.close()

    empty_shelfmark_db = tmp_path / "empty_users.db"
    make_users_db(empty_shelfmark_db).close()

    mod.main(["--db", str(ledger_db), "--shelfmark-db", str(empty_shelfmark_db)])
    out = capsys.readouterr().out
    assert "ABORT-EMPTY-SHELFMARK" in out
    summary = json.loads(out.strip().splitlines()[-1])
    assert summary["shelfmark_ok"] is False
    assert summary["abr_requests"] == 1
    assert summary["ledger_abr_open"] == 1
    assert summary["match"] is True
    assert summary["new"] == 1

    conn = mod.connect(ledger_db)
    # 6 initial shelfmark keys + 1 ABR key; shelfmark keys not marked LOST
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 7
    for i in range(6):
        row = ledger.latest(conn, f"shelfmark:req:{i}")
        assert row["state"] == "requested"
    conn.close()


def test_no_shelfmark_flag(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(mod, "fetch", lambda base_url, filt, tok: [make_item("B1", "Book 1", ["u1"])])
    ledger_db = tmp_path / "ledger.db"
    mod.main(["--db", str(ledger_db), "--no-shelfmark"])
    out = capsys.readouterr().out
    summary = json.loads(out.strip().splitlines()[-1])
    assert summary["shelfmark_ok"] is None
    assert summary["abr_requests"] == 1
    assert summary["match"] is True


def test_direct_downloading_not_counted_and_no_event_match_stays_true(tmp_path, capsys, monkeypatch):
    # Requirement 1: a direct row with final_status downloading -> no event AND not counted; match stays true
    direct = [
        {"task_id": "dl-active", "final_status": "downloading", "content_type": "epub", "title": "Active Book", "author": "Author A"},
    ]
    requests = [
        {"id": 1, "status": "pending", "delivery_state": "none", "content_type": "epub", "book_data": None},
    ]

    # 1. Not counted by shelfmark_key_count
    assert shelfmark_key_count([], direct) == 0
    assert shelfmark_key_count(requests, direct) == 1

    # 2. No event emitted by plan_shelfmark_events
    events_dl_only = plan_shelfmark_events([], direct, [])
    assert events_dl_only == []

    events = plan_shelfmark_events(requests, direct, [])
    ev_keys = {e[0] for e in events}
    assert "shelfmark:dl:dl-active" not in ev_keys
    assert ev_keys == {"shelfmark:req:1"}

    # 3. Match stays true (simulated stats)
    sim_rows = [{"request_key": e[0], "state": e[1], "requester": e[3].get("requester")} for e in events]
    _, ledger_shelfmark_open, _, _ = mod._compute_stats(sim_rows)
    shelfmark_requests = shelfmark_key_count(requests, direct)
    assert shelfmark_requests == ledger_shelfmark_open == 1
    assert (shelfmark_requests == ledger_shelfmark_open) is True

    # End-to-end bridge run with SQLite db containing a downloading direct row
    monkeypatch.setattr(mod, "fetch", lambda base_url, filt, tok: [])
    shelfmark_db = tmp_path / "shelfmark.db"
    conn = make_users_db(shelfmark_db)
    conn.execute("INSERT INTO users (id, username) VALUES (1, 'alice')")
    conn.execute(
        "INSERT INTO download_history (task_id, user_id, username, request_id, title, author, content_type, final_status) "
        "VALUES ('dl-done', 1, 'alice', NULL, 'Done Book', 'Author 1', 'epub', 'complete'), "
        "       ('dl-active', 1, 'alice', NULL, 'Active Book', 'Author 2', 'epub', 'downloading')"
    )
    conn.commit()
    conn.close()

    ledger_db = tmp_path / "ledger.db"
    mod.main(["--db", str(ledger_db), "--shelfmark-db", str(shelfmark_db)])
    out = capsys.readouterr().out.strip().splitlines()[-1]
    summary = json.loads(out)
    assert summary["shelfmark_requests"] == 1
    assert summary["ledger_shelfmark_open"] == 1
    assert summary["shelfmark_match"] is True
