"""Tests for request ledger synchronization."""

import json
import tempfile
from pathlib import Path

import pytest

import book_requests_bridge as mod
import book_requests_ledger as ledger


@pytest.fixture(autouse=True)
def abr_environment(monkeypatch):
    monkeypatch.setenv("ABR_URL", "https://abr.example.test")
    monkeypatch.setenv("ABR_API", "fixture-key")


def make_item(asin=None, title=None, users=None, authors=None):
    item = {}
    if asin is not None or title is not None:
        item["book"] = {}
        if asin is not None:
            item["book"]["asin"] = asin
        if title is not None:
            item["book"]["title"] = title
        if authors is not None:
            item["book"]["authors"] = authors
    if users is not None:
        item["users"] = [{"username": u} for u in users]
    return item


def test_plan_events():
    # 2 users x 3 asins across both lists; item w/o asin skipped; no user -> ?; both lists -> downloaded
    not_dl = [
        make_item("A1", "Alpha", ["u1", "u2"]),
        make_item("A2", "Beta", ["u1", "u2"]),
        {"book": {"title": "NoASIN"}, "users": [{"username": "u1"}]},  # skipped
        make_item("A4", "Delta", None, authors=["Auth"]),  # no user -> ?
    ]
    dl = [
        make_item("A2", "Beta", ["u1", "u2"]),  # both lists -> downloaded wins
        make_item("A3", "Gamma", ["u1", "u2"]),
    ]
    events = mod.plan_events(not_dl, dl, [])
    event_map = {e[0]: e for e in events}

    # Verify keys
    expected_keys = {
        "abr:A1:u1", "abr:A1:u2",
        "abr:A2:u1", "abr:A2:u2",
        "abr:A3:u1", "abr:A3:u2",
        "abr:A4:?",
    }
    assert set(event_map.keys()) == expected_keys

    # State assertions
    assert event_map["abr:A1:u1"][1] == "requested"
    assert event_map["abr:A1:u2"][1] == "requested"
    assert event_map["abr:A2:u1"][1] == "downloaded"
    assert event_map["abr:A2:u2"][1] == "downloaded"
    assert event_map["abr:A3:u1"][1] == "downloaded"
    assert event_map["abr:A3:u2"][1] == "downloaded"
    assert event_map["abr:A4:?"][1] == "requested"

    # Requester '?' assertion
    assert event_map["abr:A4:?"][3]["requester"] == "?"

    # All fields dicts must never contain 'source' or 'state'
    for e in events:
        assert "source" not in e[3], f"'source' found in fields for {e[0]}"
        assert "state" not in e[3], f"'state' found in fields for {e[0]}"


def test_lost_rules():
    # in-flight (requested, in_chaptarr, searching, grabbed) -> LOST
    # non-in-flight (downloaded, imported, available, no_source, parked, rejected, LOST) -> no event
    cur = [
        {"request_key": "abr:REQ1:u1", "state": "requested", "requester": "u1", "media": "audiobook", "title": "R1"},
        {"request_key": "abr:CHAPT1:u1", "state": "in_chaptarr", "requester": "u1", "media": "audiobook", "title": "C1"},
        {"request_key": "abr:SRCH1:u1", "state": "searching", "requester": "u1", "media": "audiobook", "title": "S1"},
        {"request_key": "abr:GRAB1:u1", "state": "grabbed", "requester": "u1", "media": "audiobook", "title": "G1"},
        {"request_key": "abr:DL1:u1", "state": "downloaded", "requester": "u1", "media": "audiobook", "title": "D1"},
        {"request_key": "abr:IMP1:u1", "state": "imported", "requester": "u1", "media": "audiobook", "title": "M1"},
        {"request_key": "abr:AVAIL1:u1", "state": "available", "requester": "u1", "media": "audiobook", "title": "A1"},
        {"request_key": "abr:NOSRC1:u1", "state": "no_source", "requester": "u1", "media": "audiobook", "title": "N1"},
        {"request_key": "abr:PARK1:u1", "state": "parked", "requester": "u1", "media": "audiobook", "title": "P1"},
        {"request_key": "abr:REJ1:u1", "state": "rejected", "requester": "u1", "media": "audiobook", "title": "J1"},
        {"request_key": "abr:LOST1:u1", "state": "LOST", "requester": "u1", "media": "audiobook", "title": "L1"},
        {"request_key": "intake:BOOK1", "state": "requested", "requester": "u1", "media": "ebook", "title": "I1"},
    ]
    events = mod.plan_events([], [], cur)
    event_map = {e[0]: e for e in events}

    # Only in-flight abr keys become LOST; downloaded key gone -> no event; requested key gone -> LOST
    assert "abr:DL1:u1" not in event_map  # downloaded key gone -> no event
    assert "abr:REQ1:u1" in event_map     # requested key gone -> LOST
    assert set(event_map.keys()) == {"abr:REQ1:u1", "abr:CHAPT1:u1", "abr:SRCH1:u1", "abr:GRAB1:u1"}
    for k in ("abr:REQ1:u1", "abr:CHAPT1:u1", "abr:SRCH1:u1", "abr:GRAB1:u1"):
        key, state, source, fields = event_map[k]
        assert state == "LOST"
        assert source == "bridge"
        assert fields.get("note") == "gone from ABR"
        assert "source" not in fields
        assert "state" not in fields


def test_end_to_end_twice(monkeypatch, capsys):
    items_not_dl = [make_item("B1", "Book 1", ["u1"])]
    items_dl = []

    def fake_fetch(base_url, filter_str, token):
        return items_not_dl if filter_str == "not_downloaded" else items_dl

    monkeypatch.setattr(mod, "fetch", fake_fetch)

    with tempfile.TemporaryDirectory() as td:
        db_path = Path(td) / "ledger.db"

        # First run: writes to DB
        mod.main(["--db", str(db_path), "--no-shelfmark"])
        out1 = capsys.readouterr().out.strip().splitlines()[-1]
        summary1 = json.loads(out1)
        assert summary1["new"] == 1
        assert summary1["match"] is True

        conn = mod.connect(db_path)
        count_after_first = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert count_after_first == 1

        # Second run: writes 0 rows and last line match: true
        mod.main(["--db", str(db_path), "--no-shelfmark"])
        out2 = capsys.readouterr().out.strip().splitlines()[-1]
        summary2 = json.loads(out2)
        assert summary2["new"] == 0
        assert summary2["changed"] == 0
        assert summary2["lost"] == 0
        assert summary2["match"] is True

        count_after_second = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert count_after_second == count_after_first, "Second run must write 0 rows"


def test_intake_key_does_not_change_ledger_abr_open(monkeypatch, capsys):
    with tempfile.TemporaryDirectory() as td:
        db_path = Path(td) / "ledger.db"
        conn = mod.connect(db_path)
        ledger.record_if_changed(
            conn, "intake:ebook-1", "requested", "intake",
            requester="reader1", media="ebook", title="Some Ebook"
        )

    def fake_fetch(base_url, filter_str, token):
        if filter_str == "not_downloaded":
            return [make_item("B1", "Book 1", ["u1"])]
        return []

    monkeypatch.setattr(mod, "fetch", fake_fetch)

    mod.main(["--db", str(db_path), "--no-shelfmark"])
    out = capsys.readouterr().out.strip().splitlines()[-1]
    summary = json.loads(out)
    assert summary["abr_requests"] == 1
    assert summary["ledger_abr_open"] == 1
    assert summary["match"] is True


def test_empty_abr_with_six_open_keys(monkeypatch):
    with tempfile.TemporaryDirectory() as td:
        db_path = Path(td) / "ledger.db"
        conn = mod.connect(db_path)
        for i in range(6):
            ledger.record(
                conn, f"abr:ASIN{i}:u", "requested", "abr",
                requester=f"u{i}", media="audiobook", title=f"Title {i}", asin=f"ASIN{i}"
            )

        rows_before = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert rows_before == 6

        monkeypatch.setattr(mod, "fetch", lambda base_url, filter_str, token: [])

        with pytest.raises(SystemExit) as exc:
            mod.main(["--db", str(db_path), "--no-shelfmark"])
        assert exc.value.code == 3

        rows_after = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert rows_after == rows_before, "Empty ABR safety abort must write 0 rows"


def test_dry_run_writes_zero_rows_same_counts(monkeypatch, capsys):
    items_not_dl = [make_item("ASIN2", "Book 2", ["u2"])]
    items_dl = [make_item("ASIN1", "Book 1", ["u1"])]  # ASIN1 requested -> downloaded

    def fake_fetch(base_url, filter_str, token):
        return items_not_dl if filter_str == "not_downloaded" else items_dl

    monkeypatch.setattr(mod, "fetch", fake_fetch)

    with tempfile.TemporaryDirectory() as td:
        db_dry = Path(td) / "dry.db"
        db_real = Path(td) / "real.db"
        for p in (db_dry, db_real):
            conn = mod.connect(p)
            ledger.record(conn, "abr:ASIN1:u1", "requested", "abr", requester="u1", media="audiobook", title="Book 1", asin="ASIN1")
            ledger.record(conn, "intake:ebook-1", "requested", "intake", requester="reader1", media="ebook", title="An Ebook")
            conn.close()

        # Run dry-run
        mod.main(["--dry-run", "--db", str(db_dry), "--no-shelfmark"])
        out_dry = capsys.readouterr().out.strip().splitlines()[-1]
        dry_summary = json.loads(out_dry)

        # Verify db_dry has 0 rows written
        conn_dry = mod.connect(db_dry)
        assert conn_dry.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 2

        # Run real run
        mod.main(["--db", str(db_real), "--no-shelfmark"])
        out_real = capsys.readouterr().out.strip().splitlines()[-1]
        real_summary = json.loads(out_real)

        # Verify db_real wrote rows
        conn_real = mod.connect(db_real)
        assert conn_real.execute("SELECT COUNT(*) FROM events").fetchone()[0] > 2

        # Verify identical summary counts
        assert dry_summary["abr_requests"] == real_summary["abr_requests"]
        assert dry_summary["ledger_abr_open"] == real_summary["ledger_abr_open"]
        assert dry_summary["match"] == real_summary["match"]
        assert dry_summary["shelfmark_requests"] == real_summary["shelfmark_requests"]
        assert dry_summary["ledger_shelfmark_open"] == real_summary["ledger_shelfmark_open"]
        assert dry_summary["shelfmark_match"] == real_summary["shelfmark_match"]
        assert dry_summary["new"] == real_summary["new"]
        assert dry_summary["changed"] == real_summary["changed"]
        assert dry_summary["lost"] == real_summary["lost"]
        assert dry_summary["by_state"] == real_summary["by_state"]
        assert dry_summary["by_requester"] == real_summary["by_requester"]


def test_plan_events_never_regresses_ledger_state():
    def item(asin):
        return {"book": {"asin": asin, "title": "T", "authors": ["A"]}, "users": ["u"]}
    rows = [
        {"request_key": "abr:A1:u", "state": "available", "requester": "u"},
        {"request_key": "abr:A2:u", "state": "grabbed", "requester": "u"},
        {"request_key": "abr:A3:u", "state": "parked", "requester": "u"},
        {"request_key": "abr:A4:u", "state": "LOST", "requester": "u"},
        {"request_key": "abr:A5:u", "state": "requested", "requester": "u"},
    ]
    ev = mod.plan_events([item("A2"), item("A3"), item("A4")], [item("A1"), item("A5")], rows)
    got = {k: s for k, s, _, _ in ev}
    assert "abr:A1:u" not in got      # available stays available
    assert "abr:A2:u" not in got      # grabbed not pushed back to requested
    assert "abr:A3:u" not in got      # parked stays parked
    assert got["abr:A4:u"] == "requested"  # LOST item reappearing reopens
    assert got["abr:A5:u"] == "downloaded"  # forward move still happens


def test_open_abr_disappears_marks_lost(monkeypatch, capsys):
    items_not_dl = [make_item("B1", "Book 1", ["u1"])]
    items_dl = []

    def fake_fetch(base_url, filter_str, token):
        return items_not_dl if filter_str == "not_downloaded" else items_dl

    monkeypatch.setattr(mod, "fetch", fake_fetch)

    with tempfile.TemporaryDirectory() as td:
        db_real = Path(td) / "real.db"
        db_dry = Path(td) / "dry.db"

        # Populate both DBs with the open abr key via initial main run
        for p in (db_real, db_dry):
            mod.main(["--db", str(p), "--no-shelfmark"])
        capsys.readouterr()

        # The open abr: key disappears from both ABR lists
        items_not_dl = []
        items_dl = []

        # Real run: JSON last line lost == 1 and ledger state is LOST
        mod.main(["--db", str(db_real), "--no-shelfmark"])
        out_real = capsys.readouterr().out.strip().splitlines()[-1]
        summary_real = json.loads(out_real)
        assert summary_real["lost"] == 1

        conn_real = mod.connect(db_real)
        latest_real = ledger.latest(conn_real, "abr:B1:u1")
        assert latest_real["state"] == "LOST"
        assert conn_real.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 2
        conn_real.close()

        # Dry run: lost == 1 and 0 rows written
        conn_dry = mod.connect(db_dry)
        rows_before = conn_dry.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert rows_before == 1
        conn_dry.close()

        mod.main(["--dry-run", "--db", str(db_dry), "--no-shelfmark"])
        out_dry = capsys.readouterr().out.strip().splitlines()[-1]
        summary_dry = json.loads(out_dry)
        assert summary_dry["lost"] == 1

        conn_dry = mod.connect(db_dry)
        rows_after = conn_dry.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert rows_after == rows_before == 1
        latest_dry = ledger.latest(conn_dry, "abr:B1:u1")
        assert latest_dry["state"] == "requested"
        conn_dry.close()


def test_no_circular_import():
    import book_requests_shelfmark as sm
    assert hasattr(sm, "FORWARD")
    assert sm.FORWARD == ["requested", "in_chaptarr", "searching", "grabbed", "downloaded", "imported", "available"]
    assert mod._FORWARD == sm.FORWARD
    src = Path(sm.__file__).read_text()
    assert "import book_requests_bridge" not in src
    assert "from book_requests_bridge" not in src
