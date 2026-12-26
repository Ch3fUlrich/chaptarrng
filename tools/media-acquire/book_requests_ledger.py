"""Ledger for book/audiobook requests.

Every book/audiobook request is copied here first, so none is ever lost.
Written by the bridge and the ebook intake form; append‑only.
"""

from __future__ import annotations

import json
import os
from contextlib import closing
import sqlite3
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

STATES = (
    "requested",
    "in_chaptarr",
    "searching",
    "grabbed",
    "downloaded",
    "imported",
    "available",
    "no_source",
    "parked",
    "rejected",
    "LOST",
)

MEDIA = ("audiobook", "ebook", "comic", "manga", "magazine")

SOURCES = ("abr", "intake", "bridge", "manual")

# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def default_db_path() -> Path:
    """Return the default SQLite DB path.

    Set BOOK_REQUESTS_DB to the database path, or set APPS_ROOT to use
    ``book-requests/ledger.db`` under that directory. Empty values are unset.
    """
    book_db = os.getenv("BOOK_REQUESTS_DB")
    if book_db:
        return Path(book_db).expanduser()
    apps_root = os.getenv("APPS_ROOT")
    if not apps_root:
        raise RuntimeError("Set BOOK_REQUESTS_DB or APPS_ROOT to locate the ledger database.")
    return Path(apps_root) / "book-requests" / "ledger.db"


def _execute_schema(conn: sqlite3.Connection) -> None:
    """Create tables, indexes, triggers and view if they do not exist.
    """
    cur = conn.cursor()
    # events table
    cur.execute(
        f"""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_key TEXT NOT NULL,
            ts TEXT NOT NULL,
            source TEXT NOT NULL CHECK (source IN ({', '.join(repr(s) for s in SOURCES)})),
            state TEXT NOT NULL CHECK (state IN ({', '.join(repr(s) for s in STATES)})),
            requester TEXT,
            media TEXT CHECK (media IS NULL OR media IN ({', '.join(repr(m) for m in MEDIA)})),
            title TEXT,
            author TEXT,
            asin TEXT,
            isbn TEXT,
            language TEXT,
            note TEXT,
            payload TEXT
        )
        """
    )
    # index for fast lookup per key
    cur.execute("CREATE INDEX IF NOT EXISTS idx_events_key_id ON events (request_key, id)")
    # append‑only triggers
    cur.execute(
        """
        CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
        BEGIN
            SELECT RAISE(ABORT, 'ledger is append-only');
        END;
        """
    )
    cur.execute(
        """
        CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
        BEGIN
            SELECT RAISE(ABORT, 'ledger is append-only');
        END;
        """
    )
    # view for current state per request_key
    # Only rebuild the view when an old one lacks the current columns: an
    # unconditional DROP+CREATE on every connect() races concurrent readers.
    try:
        conn.execute("SELECT request_key, state, requester, title, first_ts FROM current LIMIT 0")
        conn.commit()
        return
    except sqlite3.OperationalError:
        cur.execute("DROP VIEW IF EXISTS current")
    cur.execute(
        """
        CREATE VIEW current AS
        WITH first_evt AS (
            SELECT request_key,
                   MIN(id) AS first_id
            FROM events
            GROUP BY request_key
        ), latest_evt AS (
            SELECT request_key,
                   MAX(id) AS latest_id
            FROM events
            GROUP BY request_key
        )
        SELECT e.request_key,
               e.id,
               e.ts,
               e.source,
               e.state,
               f.requester,
               f.media,
               f.title,
               f.author,
               f.asin,
               f.isbn,
               f.language,
               e.note,
               e.payload,
               f.ts AS first_ts
        FROM events e
        JOIN latest_evt l ON e.request_key = l.request_key AND e.id = l.latest_id
        JOIN first_evt fe ON e.request_key = fe.request_key
        JOIN events f ON f.id = fe.first_id;
        """
    )
    conn.commit()


def _require_events(conn: sqlite3.Connection) -> None:
    """Verify that the database has the event table used by the ledger."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'").fetchone() is None:
        raise sqlite3.DatabaseError("Missing ledger event table.")
    conn.execute(
        "SELECT id, request_key, ts, source, state, requester, media, title, author, "
        "asin, isbn, language, note, payload FROM events LIMIT 0"
    )


def connect(path: Optional[Path] = None, *, create: bool = True) -> sqlite3.Connection:
    """Open a connection to the ledger DB.

    By default, create the database and schema if needed.
    """
    db_path = Path(path) if path else default_db_path()
    if create:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path))
    else:
        conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=rw", uri=True)
    try:
        if not create:
            _require_events(conn)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
        conn.row_factory = sqlite3.Row
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        _execute_schema(conn)
        if version == 0:
            conn.execute("PRAGMA user_version = 1")
    except Exception:
        conn.close()
        raise
    return conn

# ---------------------------------------------------------------------------
# Core API
# ---------------------------------------------------------------------------

def _validate(state: str, source: str, media: Optional[str]) -> None:
    if state not in STATES:
        raise ValueError(state)
    if source not in SOURCES:
        raise ValueError(source)
    if media is not None and media not in MEDIA:
        raise ValueError(media)


def record(
    conn: sqlite3.Connection,
    request_key: str,
    state: str,
    source: str,
    *,
    requester: Optional[str] = None,
    media: Optional[str] = None,
    title: Optional[str] = None,
    author: Optional[str] = None,
    asin: Optional[str] = None,
    isbn: Optional[str] = None,
    language: Optional[str] = None,
    note: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
    ts: Optional[str] = None,
) -> int:
    """Insert a new event row.

    Returns the ``id`` of the inserted row.
    """
    _validate(state, source, media)
    payload_str = json.dumps(payload, sort_keys=True) if payload is not None else None
    if ts is None:
        ts = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO events (
            request_key, ts, source, state,
            requester, media, title, author, asin, isbn, language, note, payload
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            request_key,
            ts,
            source,
            state,
            requester,
            media,
            title,
            author,
            asin,
            isbn,
            language,
            note,
            payload_str,
        ),
    )
    conn.commit()
    return cur.lastrowid


def record_if_changed(
    conn: sqlite3.Connection,
    request_key: str,
    state: str,
    source: str,
    **kw: Any,
) -> Optional[int]:
    """Insert only when the newest state for *request_key* differs.

    Returns the new row id or ``None`` if no insertion took place.
    """
    cur = conn.cursor()
    cur.execute(
        "SELECT state FROM events WHERE request_key = ? ORDER BY id DESC LIMIT 1",
        (request_key,),
    )
    row = cur.fetchone()
    if row is not None and row[0] == state:
        return None
    return record(conn, request_key, state, source, **kw)


def latest(conn: sqlite3.Connection, request_key: str) -> Optional[Dict[str, Any]]:
    """Return the latest row for *request_key* from the ``current`` view.
    """
    cur = conn.execute("SELECT * FROM current WHERE request_key = ?", (request_key,))
    row = cur.fetchone()
    return dict(row) if row else None


def current(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Return all rows from the ``current`` view ordered by the first timestamp.
    """
    cur = conn.execute("SELECT * FROM current ORDER BY first_ts")
    return [dict(r) for r in cur.fetchall()]


def _file_version(stat: os.stat_result) -> tuple:
    """Identify a database revision without comparing its access time."""
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def read_current(path: Path) -> List[Dict[str, Any]]:
    """Read an existing ledger for planning without creating or migrating it."""
    path = Path(path).resolve()
    before = path.stat()
    if not stat.S_ISREG(before.st_mode):
        raise sqlite3.DatabaseError("Expected a regular ledger file.")
    wal = path.with_name(path.name + "-wal")
    uri = path.as_uri() + "?mode=ro"

    def read_at(uri: str) -> List[Dict[str, Any]]:
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            _require_events(conn)
            try:
                conn.execute("SELECT request_key, state, requester, title, first_ts FROM current LIMIT 0")
            except sqlite3.OperationalError:
                # The apply path repairs old views. Do that on a memory copy for a plan.
                with closing(sqlite3.connect(":memory:")) as snapshot:
                    conn.backup(snapshot)
                    snapshot.row_factory = sqlite3.Row
                    _execute_schema(snapshot)
                    return current(snapshot)
            return current(conn)

    if not wal.exists():
        # A quiescent WAL-mode database needs no sidecars. Retry with SQLite's
        # normal locking if a writer starts or checkpoints during the read.
        try:
            rows = read_at(uri + "&immutable=1")
            if not wal.exists() and _file_version(path.stat()) == _file_version(before):
                return rows
        except sqlite3.DatabaseError:
            pass
    return read_at(uri)


def counts(conn: sqlite3.Connection) -> Dict[str, int]:
    """Return a mapping of state → count for the current view.
    Guarantees every state in ``STATES`` appears, defaulting to ``0``.
    """
    cur = conn.execute("SELECT state, COUNT(*) AS c FROM current GROUP BY state")
    result = {row["state"]: row["c"] for row in cur.fetchall()}
    for s in STATES:
        result.setdefault(s, 0)
    return result


def counts_by_requester(conn: sqlite3.Connection) -> Dict[str, Dict[str, int]]:
    """Return ``requester → {state → count}`` for the current view.
    Every requester includes all states with a default of ``0``.
    """
    cur = conn.execute(
        "SELECT requester, state, COUNT(*) AS c FROM current GROUP BY requester, state"
    )
    tmp: Dict[str, Dict[str, int]] = {}
    for row in cur.fetchall():
        req = row["requester"] or "<none>"
        st = row["state"]
        cnt = row["c"]
        tmp.setdefault(req, {})[st] = cnt
    # ensure every requester has all states
    for req_dict in tmp.values():
        for s in STATES:
            req_dict.setdefault(s, 0)
    return tmp

# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def _cli_report(db_path: Path) -> None:
    conn = connect(db_path)
    total = len(current(conn))
    by_state = counts(conn)
    by_requester = counts_by_requester(conn)
    out = {"total": total, "by_state": by_state, "by_requester": by_requester}
    json.dump(out, sys.stdout, indent=2)
    sys.stdout.write("\n")


def main(argv: Optional[Iterable[str]] = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        type=Path,
        help="Ledger database path (defaults to BOOK_REQUESTS_DB or APPS_ROOT)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("report", help="Print JSON ledger summary")
    args = parser.parse_args(argv)
    if args.cmd == "report":
        try:
            db_path = args.db or default_db_path()
        except RuntimeError as error:
            parser.error(str(error))
        _cli_report(db_path)

if __name__ == "__main__":
    main()
