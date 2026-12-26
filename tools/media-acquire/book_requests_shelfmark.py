"""book_requests_shelfmark.py — Shelfmark source for book request ledger."""
from __future__ import annotations
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from book_requests_ledger import STATES

FORWARD = [s for s in STATES if s not in {"no_source", "parked", "rejected", "LOST"}]
_FORWARD = FORWARD
IN_FLIGHT = {"requested", "in_chaptarr", "searching", "grabbed"}
DELIVERED = {"downloaded", "imported", "available"}

class ShelfmarkEmpty(Exception):
    """Raised when Shelfmark DB has 0 rows while ledger holds > 5 open keys."""

def default_db_path() -> Path:
    """Return the explicitly configured Shelfmark users database path."""
    path = os.getenv("SHELFMARK_DB")
    if not path or not path.strip():
        raise RuntimeError("Set SHELFMARK_DB or pass --shelfmark-db to locate the Shelfmark database.")
    return Path(path).expanduser()


def media_of(content_type: Optional[str]) -> str:
    s = (content_type or "").lower()
    return "audiobook" if "audio" in s else next((m for m in ("comic", "manga", "magazine") if m in s), "ebook")

def parse_book_data(raw: Any) -> Tuple[Optional[str], Optional[str]]:
    if not raw or not isinstance(raw, str):
        return None, None
    try:
        data = json.loads(raw)
    except Exception:
        return None, None
    if not isinstance(data, dict):
        return None, None
    title, author = data.get("title"), data.get("author")
    if not author:
        authors = data.get("authors")
        if isinstance(authors, list) and authors:
            a0 = authors[0]
            author = a0.get("name") if isinstance(a0, dict) else a0
        elif isinstance(authors, str) and authors.strip():
            author = authors.split(",")[0].strip()
    if isinstance(author, dict):
        author = author.get("name")
    return (str(title) if title is not None else None, str(author) if author is not None else None)

def read_rows(db_path: Path | str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    conn = sqlite3.connect(f"file:{Path(db_path).resolve().as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.cursor()
        cols = {r[1] for r in cur.execute("PRAGMA table_info(download_requests)").fetchall()}
        fail_col = "r.last_failure_reason" if "last_failure_reason" in cols else "NULL AS last_failure_reason"
        cur.execute(
            f"SELECT r.id, r.user_id, r.status, r.delivery_state, r.content_type, r.book_data, "
            f"{fail_col}, COALESCE(NULLIF(u.username, ''), '?') AS username "
            f"FROM download_requests r LEFT JOIN users u ON r.user_id = u.id ORDER BY r.id"
        )
        requests = [dict(row) for row in cur.fetchall()]
        cur.execute(
            "SELECT h.id, h.task_id, h.user_id, h.title, h.author, h.format, h.content_type, h.final_status, "
            "COALESCE(NULLIF(h.username, ''), NULLIF(u.username, ''), '?') AS username "
            "FROM download_history h LEFT JOIN users u ON h.user_id = u.id WHERE h.request_id IS NULL ORDER BY h.id"
        )
        return requests, [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()

def shelfmark_key_count(requests: Iterable[Dict[str, Any]], direct: Iterable[Dict[str, Any]]) -> int:
    req_keys = {f"shelfmark:req:{r['id']}" for r in requests if r.get("id") is not None and r.get("status") not in {"rejected", "cancelled"}}
    dl_keys = {f"shelfmark:dl:{d['task_id']}" for d in direct if d.get("task_id") and d.get("final_status") in {"complete", "error"}}
    return len(req_keys | dl_keys)

def plan_shelfmark_events(
    requests: List[Dict[str, Any]], direct: List[Dict[str, Any]], current_rows: List[Dict[str, Any]],
) -> List[Tuple[str, str, str, Dict[str, Any]]]:
    curr_by_key = {r["request_key"]: r for r in current_rows}
    open_keys = [r for r in current_rows if r.get("request_key", "").startswith("shelfmark:") and r.get("state") in IN_FLIGHT]
    if not requests and not direct and len(open_keys) > 5:
        raise ShelfmarkEmpty("Shelfmark returned 0 rows while ledger holds > 5 open keys")

    events: List[Tuple[str, str, str, Dict[str, Any]]] = []
    items: Dict[str, Tuple[str, Dict[str, Any]]] = {}

    for r in requests:
        if r.get("id") is None:
            continue
        st, ds, note = r.get("status"), r.get("delivery_state"), None
        if st == "pending":
            target = "requested"
        elif st == "fulfilled":
            target, note = ("downloaded", None) if ds == "complete" else (("no_source", r.get("last_failure_reason") or None) if ds == "error" else ("grabbed", None))
        elif st in {"rejected", "cancelled"}:
            target, note = "rejected", ("cancelled by user" if st == "cancelled" else None)
        else:
            target = "requested"
        title, author = parse_book_data(r.get("book_data"))
        f = {"requester": r.get("username") or "?", "media": media_of(r.get("content_type")),
             "title": title, "author": author, "note": note, "payload": {"origin": "shelfmark"}}
        items[f"shelfmark:req:{r['id']}"] = (target, f)

    for d in direct:
        tid, fs = d.get("task_id"), d.get("final_status")
        if not tid or fs not in {"complete", "error", "cancelled"}:
            continue
        target = "downloaded" if fs == "complete" else ("no_source" if fs == "error" else "rejected")
        f = {"requester": d.get("username") or "?", "media": media_of(d.get("content_type")),
             "title": d.get("title"), "author": d.get("author"), "note": None, "payload": {"origin": "shelfmark"}}
        items[f"shelfmark:dl:{tid}"] = (target, f)

    for key in sorted(items):
        target, f = items[key]
        cur_st = (curr_by_key.get(key) or {}).get("state")
        if cur_st == target or cur_st == "available":
            continue
        if cur_st in DELIVERED and target in {"rejected", "no_source"}:
            continue
        if cur_st in FORWARD and target in FORWARD and FORWARD.index(cur_st) >= FORWARD.index(target):
            continue
        if cur_st in {"parked", "rejected"} or (cur_st == "no_source" and target == "requested"):
            continue
        events.append((key, target, "bridge", f))

    curr_shelf = {r["request_key"]: r for r in current_rows if r.get("request_key", "").startswith("shelfmark:")}
    for key in sorted(curr_shelf):
        row = curr_shelf[key]
        if key not in items and row.get("state") in IN_FLIGHT:
            f = {"requester": row.get("requester"), "media": row.get("media"), "title": row.get("title"),
                 "author": row.get("author"), "note": "gone from Shelfmark", "payload": {"origin": "shelfmark"}}
            events.append((key, "LOST", "bridge", f))
    return events
