#!/usr/bin/env python3
"""book_requests_bridge.py — copy every ABR request into the request ledger (read-only)."""

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from book_requests_ledger import STATES, connect, current, default_db_path, record_if_changed

import book_requests_shelfmark

# progression order of the states the bridge may emit or must not regress
_FORWARD = book_requests_shelfmark.FORWARD
IN_FLIGHT = book_requests_shelfmark.IN_FLIGHT


class InvalidKeysFile(ValueError):
    """The keys file does not contain a JSON object."""


def requesters(item: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    for u in item.get("users") or [item.get("user")]:
        if isinstance(u, dict):
            u = u.get("username") or u.get("name")
        if u:
            out.append(str(u))
    return out


def abr_key_count(*item_lists: List[Dict[str, Any]]) -> int:
    """Distinct ledger keys ABR currently reports (independent of what is emitted)."""
    keys = set()
    for items in item_lists:
        for it in items:
            asin = (it.get("book") or {}).get("asin")
            if asin:
                for usr in requesters(it) or ["?"]:
                    keys.add(f"abr:{asin}:{usr}")
    return len(keys)


def plan_events(
    not_downloaded: List[Dict[str, Any]],
    downloaded: List[Dict[str, Any]],
    current_rows: List[Dict[str, Any]],
) -> List[Tuple[str, str, str, Dict[str, Any]]]:
    def parse_items(items: List[Dict[str, Any]]) -> Dict[str, Tuple[Dict[str, Any], str]]:
        d: Dict[str, Tuple[Dict[str, Any], str]] = {}
        for it in items:
            b = it.get("book") or {}
            asin = b.get("asin")
            if not asin:
                continue
            for usr in requesters(it) or ["?"]:
                d[f"abr:{asin}:{usr}"] = (it, usr)
        return d

    curr_by_key = {r["request_key"]: r for r in current_rows}
    not_dl, dl = parse_items(not_downloaded), parse_items(downloaded)
    all_keys = set(not_dl.keys()) | set(dl.keys())
    events: List[Tuple[str, str, str, Dict[str, Any]]] = []

    for key in sorted(all_keys):
        it, usr = dl.get(key, not_dl.get(key))
        b = it.get("book") or {}
        authors = b.get("authors") or []
        author = authors[0] if authors else b.get("author")
        if isinstance(author, dict):
            author = author.get("name")
        f = {"requester": usr, "media": "audiobook", "title": b.get("title"), "author": author, "asin": b.get("asin")}
        target = "downloaded" if key in dl else "requested"
        cur_state = (curr_by_key.get(key) or {}).get("state")
        if cur_state in _FORWARD and _FORWARD.index(cur_state) >= _FORWARD.index(target):
            continue  # ledger is already at/after what ABR reports: never regress
        if cur_state in {"parked", "no_source", "rejected"}:
            continue  # deliberate terminal-ish states are not reopened by ABR polling
        events.append((key, target, "abr", f))

    curr_abr = {r["request_key"]: r for r in current_rows if r.get("request_key", "").startswith("abr:")}
    for key in sorted(curr_abr):
        row = curr_abr[key]
        if key not in all_keys and row.get("state") in IN_FLIGHT:
            f = {
                "requester": row.get("requester"), "media": row.get("media"),
                "title": row.get("title"), "author": row.get("author"),
                "asin": row.get("asin"), "note": "gone from ABR",
            }
            events.append((key, "LOST", "bridge", f))
    return events


def _compute_stats(rows: List[Dict[str, Any]]) -> Tuple[int, int, Dict[str, int], Dict[str, Dict[str, int]]]:
    abr_open = shelf_open = 0
    by_state = {s: 0 for s in STATES}
    by_requester: Dict[str, Dict[str, int]] = {}
    for r in rows:
        st = r.get("state")
        if st in by_state:
            by_state[st] += 1
        k = r.get("request_key", "")
        if st not in {"LOST", "rejected"}:
            if k.startswith("abr:"):
                abr_open += 1
            elif k.startswith("shelfmark:"):
                shelf_open += 1
        req = r.get("requester") or "<none>"
        if req not in by_requester:
            by_requester[req] = {s: 0 for s in STATES}
        if st in by_requester[req]:
            by_requester[req][st] += 1
    return abr_open, shelf_open, by_state, by_requester


def abr_url(explicit=None) -> str:
    """Read the ABR base URL without accepting credentials in it."""
    url = (explicit if explicit is not None else os.getenv("ABR_URL", "")).strip()
    try:
        parts = urlsplit(url)
        if (
            parts.scheme in {"http", "https"} and parts.hostname
            and parts.username is None and not any(c in url for c in "?#")
            and not any(c.isspace() for c in url)
            # Accessing port also validates it when one is present.
            and (parts.port is None or parts.port > 0)
        ):
            return url.rstrip("/")
    except ValueError:
        pass
    raise ValueError("Set ABR_URL or --url to an HTTP(S) base URL without credentials, query, or fragment.")


def abr_key(keys_file: Optional[Path]) -> str:
    """Read the bearer key from the named JSON file or the environment."""
    if keys_file is None:
        key = os.getenv("ABR_API")
        setting = "ABR_API"
    else:
        with keys_file.open(encoding="utf-8") as file:
            data = json.load(file)
        if not isinstance(data, dict):
            raise InvalidKeysFile
        key = data.get("ABR_API")
        setting = "ABR_API in the keys file"
    if not isinstance(key, str) or not key.strip() or any(c in key for c in "\r\n"):
        raise ValueError(f"Set {setting} to a nonempty key.")
    return key


def abr_request(base_url, token, method, path, *, timeout):
    """Open an ABR request without forwarding credentials on redirects."""
    request = urllib.request.Request(f"{base_url}{path}", method=method)
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    return urllib.request.urlopen(request, timeout=timeout)


def fetch(base_url: str, filter_str: str, token: str) -> List[Dict[str, Any]]:
    """Get an ABR request list with bearer authentication."""
    with abr_request(base_url, token, "GET", f"/api/requests?filter={filter_str}", timeout=60) as r:
        data = json.loads(r.read())
    if not isinstance(data, list):
        raise ValueError(f"ABR returned {type(data).__name__}, expected a list")
    return data


def main(argv: Optional[List[str]] = None) -> None:
    """Run request synchronization with explicit deployment settings."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--keys-file", type=Path, help="Private JSON file containing ABR_API (overrides the environment)")
    ap.add_argument("--dry-run", action="store_true", help="Compute and print only, do not write")
    ap.add_argument("--db", type=Path, help="Path to ledger DB (overrides BOOK_REQUESTS_DB or APPS_ROOT)")
    ap.add_argument("--shelfmark-db", type=Path, help="Path to Shelfmark users.db (overrides SHELFMARK_DB)")
    ap.add_argument("--no-shelfmark", action="store_true", help="Skip Shelfmark sync")
    args = ap.parse_args(argv)

    try:
        base_url = abr_url()
        db = args.db or default_db_path()
        shelfmark_db = None
        if not args.no_shelfmark:
            shelfmark_db = args.shelfmark_db or book_requests_shelfmark.default_db_path()
    except (RuntimeError, ValueError) as error:
        ap.error(str(error))

    try:
        token = abr_key(args.keys_file)
    except FileNotFoundError:
        ap.error("The named keys file does not exist.")
    except (OSError, UnicodeError, json.JSONDecodeError, InvalidKeysFile):
        print("Error reading keys file. Expected a readable UTF-8 JSON object.", file=sys.stderr)
        sys.exit(1)
    except ValueError as error:
        ap.error(str(error))

    try:
        not_dl_items = fetch(base_url, "not_downloaded", token)
        dl_items = fetch(base_url, "downloaded", token)
    except Exception as error:
        # HTTP client errors can include the Authorization header: name the kind only.
        kind = " ".join(str(x) for x in (type(error).__name__, getattr(error, "code", None)) if x)
        print(f"ABR fetch failed ({kind}). Check ABR_URL, ABR_API, and the request API response.", file=sys.stderr)
        sys.exit(1)

    conn = connect(db)
    curr = current(conn)
    curr_map = {r["request_key"]: r for r in curr}

    open_abr = [
        r for r in curr
        if r.get("request_key", "").startswith("abr:") and r.get("state") in IN_FLIGHT
    ]
    if not not_dl_items and not dl_items and len(open_abr) > 5:
        print("ABORT-EMPTY-ABR")
        sys.exit(3)

    shelf_events: List[Tuple[str, str, str, Dict[str, Any]]] = []
    shelfmark_requests = 0
    shelfmark_ok: Optional[bool] = None
    if shelfmark_db is not None:
        sdb = shelfmark_db
        if not sdb.exists():
            print(f"SKIP-SHELFMARK {sdb} missing")
            shelfmark_ok = None
        else:
            s_reqs: Optional[List[Dict[str, Any]]] = None
            s_direct: Optional[List[Dict[str, Any]]] = None
            try:
                s_reqs, s_direct = book_requests_shelfmark.read_rows(sdb)
                shelfmark_requests = book_requests_shelfmark.shelfmark_key_count(s_reqs, s_direct)
            except Exception as e:
                print(f"WARN-SHELFMARK-UNREADABLE {e}")
                shelfmark_ok = False

            if s_reqs is not None and s_direct is not None:
                try:
                    shelf_events = book_requests_shelfmark.plan_shelfmark_events(s_reqs, s_direct, curr)
                    shelfmark_ok = True
                except book_requests_shelfmark.ShelfmarkEmpty:
                    print("ABORT-EMPTY-SHELFMARK")
                    shelfmark_ok = False
                    shelf_events = []

    events = plan_events(not_dl_items, dl_items, curr) + shelf_events
    new_cnt = changed_cnt = lost_cnt = 0
    for key, state, source, fields in events:
        old_row = curr_map.get(key)
        old_state = old_row.get("state") if old_row else None
        if state == "LOST":
            lost_cnt += 1
        if old_state is None:
            print(f"NEW {key}")
            new_cnt += 1
        elif old_state != state:
            print(f"STATE {key} {old_state}->{state}")
            changed_cnt += 1
        if not args.dry_run:
            record_if_changed(conn, key, state, source, **fields)

    abr_requests = abr_key_count(not_dl_items, dl_items)
    if not args.dry_run:
        ledger_abr_open, ledger_shelfmark_open, by_state, by_requester = _compute_stats(current(conn))
    else:
        sim_map = {r["request_key"]: dict(r) for r in curr}
        for key, state, source, fields in events:
            if key in sim_map:
                sim_map[key]["state"] = state
            else:
                sim_map[key] = {"request_key": key, "state": state, "requester": fields.get("requester")}
        ledger_abr_open, ledger_shelfmark_open, by_state, by_requester = _compute_stats(list(sim_map.values()))

    summary = {
        "abr_requests": abr_requests, "ledger_abr_open": ledger_abr_open,
        "match": abr_requests == ledger_abr_open,
        "shelfmark_requests": shelfmark_requests,
        "ledger_shelfmark_open": ledger_shelfmark_open,
        "shelfmark_match": shelfmark_requests == ledger_shelfmark_open,
        "shelfmark_ok": shelfmark_ok,
        "new": new_cnt, "changed": changed_cnt,
        "lost": lost_cnt, "by_state": by_state, "by_requester": by_requester,
    }
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
