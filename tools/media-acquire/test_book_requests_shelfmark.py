"""Tests for book_requests_shelfmark.py — Shelfmark source for request ledger."""

import json
import sqlite3
from pathlib import Path
import pytest

from book_requests_shelfmark import (
    default_db_path,
    media_of,
    parse_book_data,
    read_rows,
    shelfmark_key_count,
    plan_shelfmark_events,
    ShelfmarkEmpty,
)


def make_users_db(path: Path, has_last_failure_reason: bool = True) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT)")
    fail_col = ", last_failure_reason TEXT" if has_last_failure_reason else ""
    conn.execute(
        f"""CREATE TABLE download_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            status TEXT,
            delivery_state TEXT,
            content_type TEXT,
            book_data TEXT{fail_col},
            created_at TEXT
        )"""
    )
    conn.execute(
        """CREATE TABLE download_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id TEXT UNIQUE,
            user_id INTEGER,
            username TEXT,
            request_id INTEGER,
            title TEXT,
            author TEXT,
            format TEXT,
            content_type TEXT,
            origin TEXT DEFAULT 'direct',
            final_status TEXT,
            queued_at TEXT
        )"""
    )
    conn.commit()
    return conn


def test_default_db_path(monkeypatch, tmp_path):
    path = tmp_path / "users.db"
    monkeypatch.setenv("SHELFMARK_DB", str(path))
    assert default_db_path() == path


@pytest.mark.parametrize("value", [None, ""])
def test_default_db_path_requires_shelfmark_db(monkeypatch, tmp_path, value):
    monkeypatch.setenv("APPS_ROOT", str(tmp_path))
    if value is None:
        monkeypatch.delenv("SHELFMARK_DB", raising=False)
    else:
        monkeypatch.setenv("SHELFMARK_DB", value)
    with pytest.raises(RuntimeError, match="SHELFMARK_DB"):
        default_db_path()


def test_media_mapping():
    assert media_of("Audiobook") == "audiobook"
    assert media_of("m4b-audio") == "audiobook"
    assert media_of("comic") == "comic"
    assert media_of("Manga") == "manga"
    assert media_of("tech-magazine") == "magazine"
    assert media_of("epub") == "ebook"
    assert media_of("pdf") == "ebook"
    assert media_of("") == "ebook"
    assert media_of(None) == "ebook"


def test_parse_book_data():
    # Regular title and author
    t, a = parse_book_data(json.dumps({"title": "Moss Calendar", "author": "Author Moss"}))
    assert t == "Moss Calendar" and a == "Author Moss"

    # Authors list
    t, a = parse_book_data(json.dumps({"title": "Paper Comet", "authors": ["Author Paper", "Author Comet"]}))
    assert t == "Paper Comet" and a == "Author Paper"

    # Authors comma string
    t, a = parse_book_data(json.dumps({"title": "Co-Authored", "authors": "Author One, Author Two"}))
    assert t == "Co-Authored" and a == "Author One"

    # Authors list of dicts
    t, a = parse_book_data(json.dumps({"title": "Dict Auth", "authors": [{"name": "Auth In Dict"}]}))
    assert t == "Dict Auth" and a == "Auth In Dict"

    # Bad JSON & invalid shapes
    assert parse_book_data("invalid json {") == (None, None)
    assert parse_book_data(None) == (None, None)
    assert parse_book_data(json.dumps([1, 2, 3])) == (None, None)
    assert parse_book_data(json.dumps({"author": "No Title"})) == (None, "No Title")


def test_requests_states_and_notes(tmp_path):
    db_file = tmp_path / "users.db"
    conn = make_users_db(db_file)
    conn.execute("INSERT INTO users (id, username) VALUES (1, 'alice'), (2, 'bob')")
    requests_data = [
        # (id, user_id, status, delivery_state, content_type, book_data, fail_reason)
        (1, 1, "pending", "none", "epub", json.dumps({"title": "Pending Book", "author": "Author 1"}), None),
        (2, 2, "fulfilled", "complete", "audiobook", json.dumps({"title": "Complete Audio", "author": "Author 2"}), None),
        (3, 1, "fulfilled", "downloading", "comic", json.dumps({"title": "Downloading Comic", "author": "Author 3"}), None),
        (4, 2, "fulfilled", "error", "ebook", json.dumps({"title": "Error Book", "author": "Author 4"}), "Index search timeout"),
        (5, 1, "rejected", "none", "manga", json.dumps({"title": "Rejected Manga", "author": "Author 5"}), None),
        (6, 2, "cancelled", "none", "magazine", json.dumps({"title": "Cancelled Mag", "author": "Author 6"}), None),
    ]
    for r in requests_data:
        conn.execute(
            "INSERT INTO download_requests (id, user_id, status, delivery_state, content_type, book_data, last_failure_reason) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", r
        )
    conn.commit()
    conn.close()

    reqs, direct = read_rows(db_file)
    events = plan_shelfmark_events(reqs, direct, [])
    ev_map = {e[0]: e for e in events}

    # 1. pending -> requested
    assert ev_map["shelfmark:req:1"][1] == "requested"
    assert ev_map["shelfmark:req:1"][3]["note"] is None
    assert ev_map["shelfmark:req:1"][3]["requester"] == "alice"
    assert ev_map["shelfmark:req:1"][3]["media"] == "ebook"

    # 2. fulfilled complete -> downloaded
    assert ev_map["shelfmark:req:2"][1] == "downloaded"
    assert ev_map["shelfmark:req:2"][3]["note"] is None
    assert ev_map["shelfmark:req:2"][3]["requester"] == "bob"
    assert ev_map["shelfmark:req:2"][3]["media"] == "audiobook"

    # 3. fulfilled downloading -> grabbed
    assert ev_map["shelfmark:req:3"][1] == "grabbed"
    assert ev_map["shelfmark:req:3"][3]["note"] is None
    assert ev_map["shelfmark:req:3"][3]["media"] == "comic"

    # 4. fulfilled error -> no_source with note = last_failure_reason
    assert ev_map["shelfmark:req:4"][1] == "no_source"
    assert ev_map["shelfmark:req:4"][3]["note"] == "Index search timeout"

    # 5. rejected -> rejected
    assert ev_map["shelfmark:req:5"][1] == "rejected"
    assert ev_map["shelfmark:req:5"][3]["note"] is None

    # 6. cancelled -> rejected with note 'cancelled by user'
    assert ev_map["shelfmark:req:6"][1] == "rejected"
    assert ev_map["shelfmark:req:6"][3]["note"] == "cancelled by user"

    # Verify origin payload and source
    for key, state, source, fields in events:
        assert source == "bridge"
        assert fields["payload"] == {"origin": "shelfmark"}
        assert "source" not in fields
        assert "state" not in fields


def test_direct_downloads_and_ignored_history(tmp_path):
    db_file = tmp_path / "users.db"
    conn = make_users_db(db_file)
    conn.execute("INSERT INTO users (id, username) VALUES (1, 'charlie')")
    history_data = [
        # (task_id, user_id, username, request_id, title, author, content_type, final_status)
        ("task-dl-1", 1, None, None, "Direct 1", "Auth 1", "epub", "complete"),
        ("task-dl-2", None, "david", None, "Direct 2", "Auth 2", "audio", "error"),
        ("task-dl-3", None, None, None, "Direct 3", "Auth 3", "manga", "cancelled"),
        ("task-dl-ignored", 1, "charlie", 42, "Ignored From Req", "Auth 4", "epub", "complete"),
    ]
    for h in history_data:
        conn.execute(
            "INSERT INTO download_history (task_id, user_id, username, request_id, title, author, content_type, final_status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", h
        )
    conn.commit()
    conn.close()

    reqs, direct = read_rows(db_file)
    assert len(reqs) == 0
    # Only 3 direct downloads with request_id IS NULL
    assert len(direct) == 3
    assert all(d["task_id"] != "task-dl-ignored" for d in direct)

    events = plan_shelfmark_events(reqs, direct, [])
    ev_map = {e[0]: e for e in events}

    assert ev_map["shelfmark:dl:task-dl-1"][1] == "downloaded"
    assert ev_map["shelfmark:dl:task-dl-1"][3]["requester"] == "charlie"  # from users join

    assert ev_map["shelfmark:dl:task-dl-2"][1] == "no_source"
    assert ev_map["shelfmark:dl:task-dl-2"][3]["requester"] == "david"  # from history row

    assert ev_map["shelfmark:dl:task-dl-3"][1] == "rejected"
    assert ev_map["shelfmark:dl:task-dl-3"][3]["requester"] == "?"  # fallback


def test_never_regress_ledger_state():
    reqs = [
        {"id": 1, "status": "fulfilled", "delivery_state": "complete", "content_type": "epub", "book_data": None},  # target: downloaded
        {"id": 2, "status": "pending", "delivery_state": "none", "content_type": "epub", "book_data": None},        # target: requested
        {"id": 3, "status": "fulfilled", "delivery_state": "complete", "content_type": "epub", "book_data": None},  # target: downloaded
    ]
    curr = [
        {"request_key": "shelfmark:req:1", "state": "available"},  # available > downloaded: do not regress
        {"request_key": "shelfmark:req:2", "state": "grabbed"},    # grabbed > requested: do not regress
        {"request_key": "shelfmark:req:3", "state": "requested"},  # requested -> downloaded: forward progress!
    ]
    events = plan_shelfmark_events(reqs, [], curr)
    ev_map = {e[0]: e for e in events}
    assert "shelfmark:req:1" not in ev_map
    assert "shelfmark:req:2" not in ev_map
    assert ev_map["shelfmark:req:3"][1] == "downloaded"


def test_lost_events():
    curr = [
        {"request_key": "shelfmark:req:1", "state": "requested", "requester": "u1", "media": "ebook", "title": "R1"},
        {"request_key": "shelfmark:req:in_ch", "state": "in_chaptarr", "requester": "u1", "media": "ebook", "title": "C1"},
        {"request_key": "shelfmark:req:srch", "state": "searching", "requester": "u1", "media": "ebook", "title": "S1"},
        {"request_key": "shelfmark:req:grab", "state": "grabbed", "requester": "u1", "media": "ebook", "title": "G1"},
        {"request_key": "shelfmark:dl:t1", "state": "downloaded", "requester": "u1", "media": "ebook", "title": "D1"},
        {"request_key": "shelfmark:req:imp", "state": "imported", "requester": "u1", "media": "ebook", "title": "I1"},
        {"request_key": "shelfmark:req:2", "state": "available", "requester": "u1", "media": "ebook", "title": "R2"},
        {"request_key": "shelfmark:req:nosrc", "state": "no_source", "requester": "u1", "media": "ebook", "title": "N1"},
        {"request_key": "shelfmark:req:park", "state": "parked", "requester": "u1", "media": "ebook", "title": "P1"},
        {"request_key": "shelfmark:req:3", "state": "rejected", "requester": "u1", "media": "ebook", "title": "R3"},
        {"request_key": "shelfmark:req:4", "state": "LOST", "requester": "u1", "media": "ebook", "title": "R4"},
        {"request_key": "abr:ASIN:u", "state": "requested", "requester": "u1", "media": "audiobook", "title": "A1"},
    ]
    # Shelfmark has 0 rows (len in_flight in curr is 4 <= 5, so no brake)
    events = plan_shelfmark_events([], [], curr)
    ev_map = {e[0]: e for e in events}

    # downloaded key gone -> no event; requested key gone -> LOST
    assert "shelfmark:dl:t1" not in ev_map
    assert "shelfmark:req:1" in ev_map
    in_flight_keys = {"shelfmark:req:1", "shelfmark:req:in_ch", "shelfmark:req:srch", "shelfmark:req:grab"}
    assert set(ev_map.keys()) == in_flight_keys
    for k in in_flight_keys:
        key, state, source, fields = ev_map[k]
        assert state == "LOST"
        assert source == "bridge"
        assert fields["note"] == "gone from Shelfmark"
        assert fields["payload"] == {"origin": "shelfmark"}


def test_safety_brake():
    # 6 open in-flight shelfmark keys in ledger
    curr = [
        {"request_key": f"shelfmark:req:{i}", "state": "requested", "requester": "u"}
        for i in range(6)
    ]
    with pytest.raises(ShelfmarkEmpty):
        plan_shelfmark_events([], [], curr)

    # 5 open in-flight keys: brake should NOT raise
    curr_five = curr[:5]
    events = plan_shelfmark_events([], [], curr_five)
    assert len(events) == 5
    assert all(e[1] == "LOST" for e in events)

    # 5 in-flight + 3 downloaded: brake should NOT raise, only 5 in-flight become LOST
    curr_with_dl = curr_five + [
        {"request_key": f"shelfmark:dl:{i}", "state": "downloaded", "requester": "u"}
        for i in range(3)
    ]
    events_dl = plan_shelfmark_events([], [], curr_with_dl)
    assert len(events_dl) == 5
    assert all(e[1] == "LOST" for e in events_dl)
    assert all(e[0].startswith("shelfmark:req:") for e in events_dl)


def test_no_circular_import():
    import book_requests_shelfmark as sm
    assert hasattr(sm, "FORWARD")
    assert sm.FORWARD == ["requested", "in_chaptarr", "searching", "grabbed", "downloaded", "imported", "available"]
    src = Path(sm.__file__).read_text()
    assert "import book_requests_bridge" not in src
    assert "from book_requests_bridge" not in src


def test_a_missing_database_is_not_created(tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        read_rows(tmp_path / "absent.db")
    assert list(tmp_path.iterdir()) == []


def test_read_only(tmp_path):
    db_file = tmp_path / "users.db"
    conn = make_users_db(db_file)
    conn.execute("INSERT INTO users (id, username) VALUES (1, 'u1')")
    conn.execute(
        "INSERT INTO download_requests (id, user_id, status, delivery_state, content_type, book_data) "
        "VALUES (1, 1, 'pending', 'none', 'epub', '{}')"
    )
    conn.commit()
    conn.close()

    mtime_before = db_file.stat().st_mtime_ns

    # Call read_rows
    reqs, direct = read_rows(db_file)
    assert len(reqs) == 1
    assert len(direct) == 0

    mtime_after = db_file.stat().st_mtime_ns
    assert mtime_before == mtime_after

    # Verify connection was opened read-only
    ro_conn = sqlite3.connect(f"file:{db_file.resolve().as_posix()}?mode=ro", uri=True)
    with pytest.raises(sqlite3.OperationalError, match="readonly database"):
        ro_conn.execute("INSERT INTO users (id, username) VALUES (2, 'u2')")
    ro_conn.close()


def test_old_db_without_last_failure_reason(tmp_path):
    db_file = tmp_path / "users_old.db"
    conn = make_users_db(db_file, has_last_failure_reason=False)
    conn.execute(
        "INSERT INTO download_requests (id, user_id, status, delivery_state, content_type, book_data) "
        "VALUES (1, 1, 'fulfilled', 'error', 'epub', '{}')"
    )
    conn.commit()
    conn.close()

    reqs, direct = read_rows(db_file)
    assert len(reqs) == 1
    assert reqs[0]["last_failure_reason"] is None

    events = plan_shelfmark_events(reqs, direct, [])
    assert len(events) == 1
    assert events[0][1] == "no_source"
    assert events[0][3]["note"] is None


def test_shelfmark_key_count():
    requests = [
        {"id": 1, "status": "pending"},
        {"id": 2, "status": "fulfilled"},
        {"id": 3, "status": "rejected"},
        {"id": 4, "status": "cancelled"},
    ]
    direct = [
        {"task_id": "t1", "final_status": "complete"},
        {"task_id": "t2", "final_status": "error"},
        {"task_id": "t3", "final_status": "cancelled"},
        {"task_id": "t4", "final_status": "downloading"},
    ]
    # Excludes rejected (id 3), cancelled (id 4), cancelled direct (t3), downloading (t4)
    # Count: id 1, id 2, task_id t1, task_id t2 -> 4 keys
    assert shelfmark_key_count(requests, direct) == 4
