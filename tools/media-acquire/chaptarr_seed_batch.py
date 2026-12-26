"""Batch budgets, settling and resume records for the seed importer."""

import json
import os
import shutil
import time

from chaptarr_api import redact_key
from chaptarr_core import ToolError
from chaptarr_seed_apply import apply_adds
from chaptarr_seed_catalogue import all_books
from chaptarr_seed_io import append_metrics, load_state, print_progress, save_json, utc_now_iso


def _total_records(res):
    """Extract the count from a paged API response."""
    if isinstance(res, dict):
        v = res.get("totalRecords")
        return v if isinstance(v, int) and not isinstance(v, bool) else 0
    if isinstance(res, list):
        return len(res)
    return 0


def queue_count(client):
    """Read the download queue count."""
    return _total_records(client.req("GET", "queue?pageSize=1"))


def grab_count(client):
    """Read the download-grab history count."""
    return _total_records(client.req("GET", "history?pageSize=1&eventType=1"))


def db_bytes_of(args):
    """Read the size of the selected or detected database for metrics."""
    cands = [args.db_file] if args.db_file else [
        os.path.join(args.data_path, "chaptarr.db"),
        os.path.join(args.data_path, "readarr.db")]
    for c in cands:
        if c and os.path.isfile(c):
            try:
                return os.path.getsize(c)
            except OSError:
                return None
    return None


def settle_rows(client, interval, wait):
    """Poll until three catalogue counts agree or the wait expires."""
    prev, same, start = None, 0, time.monotonic()
    while True:
        n = len(all_books(client))
        same = same + 1 if (prev is not None and n == prev) else 0
        prev = n
        if same >= 2:
            return True, n
        if time.monotonic() - start >= wait:
            return False, n
        time.sleep(interval)


def run_batch(client, args, adds, ctx, de_tag_id, progress, apply_fn=apply_adds, *, title_aliases=None):
    """Run the batch with disk, queue, catalogue and verification guards."""
    names = {}
    for a in adds:
        names.setdefault(a["akey"], a["row"]["author"])
    authors = list(dict.fromkeys(a["row"]["author"] for a in adds))
    state = load_state(args.state)
    if state.get("halted"):
        reason = str(state.get("halt_reason") or "halted")
        if not args.clear_halt:
            raise ToolError([f"ERROR batch state HALTED ({reason}); review the metrics, "
                             f"then rerun with --clear-halt"])
        state.setdefault("history", []).append({"cleared": utc_now_iso(), "was": reason})
        state["halted"] = False
        state.pop("halt_reason", None)
        save_json(args.state, state, mode=0o600)
    min_free = int(args.min_free_gb * 1024 ** 3)
    errors0 = client.errors
    halt = {"reason": None, "stop": "", "max_rows": 0}
    v = {"book_rows_before": None, "book_rows_after": None, "queue_before": None,
         "grabs_before": None, "queue": None, "grabs": None, "free_bytes": None,
         "settled": None}
    progress.setdefault("authors_added", 0)
    progress.setdefault("rows_added_monitored", 0)
    progress.setdefault("pending_rows", [])
    progress.setdefault("verify_failed", 0)
    progress.setdefault("author_ids", {})

    def best_effort():
        """Read counters independently for reporting after an error."""
        def one(fn):
            """Make an individual failed read nullable in the metrics."""
            try:
                return fn()
            except Exception:
                return None
        return (one(lambda: len(all_books(client))),
                one(lambda: queue_count(client)),
                one(lambda: grab_count(client)),
                one(lambda: shutil.disk_usage(args.data_path).free))

    def emit():
        """Emit metrics and save batch state."""
        if None in (v["book_rows_after"], v["queue"], v["grabs"], v["free_bytes"]):
            rows_a, q, g, free = best_effort()
            v["book_rows_after"] = rows_a if v["book_rows_after"] is None else v["book_rows_after"]
            v["queue"] = q if v["queue"] is None else v["queue"]
            v["grabs"] = g if v["grabs"] is None else v["grabs"]
            v["free_bytes"] = free if v["free_bytes"] is None else v["free_bytes"]
        m = {"batch": args.batch_index, "time": utc_now_iso(), "authors": authors,
             "authors_added": progress.get("authors_added", 0),
             "rows_added_monitored": progress.get("rows_added_monitored", 0),
             "book_rows_before": v["book_rows_before"],
             "book_rows_after": v["book_rows_after"],
             "book_rows_added": (v["book_rows_after"] - v["book_rows_before"]
                                 if None not in (v["book_rows_before"], v["book_rows_after"])
                                 else None),
             "catalogue_rows": progress.get("catalogue_rows", 0),
             "max_author_rows_seen": halt["max_rows"],
             "db_bytes": db_bytes_of(args),
             "free_bytes": v["free_bytes"],
             "free_gb": (round(v["free_bytes"] / 1024 ** 3, 2)
                         if v["free_bytes"] is not None else None),
             "lookup_errors": max(0, client.errors - errors0),
             "verify_failed": progress.get("verify_failed", 0),
             "pending": progress.get("pending", 0),
             "skipped": progress.get("pending_rows", []) + progress.get("skipped_rows", []),
             "queue": v["queue"], "grabs": v["grabs"],
             "queue_before": v["queue_before"], "grabs_before": v["grabs_before"],
             "settled": v["settled"],
             "halted": bool(halt["reason"]), "halt_reason": halt["reason"]}

        print_progress({"batch": args.batch_index, "rows_done": progress.get("rows_done", 0),
                        "rows_skipped": progress.get("rows_skipped", 0), "halted": bool(halt["reason"])})
        progress["_progress_printed"] = True
        print("METRICS " + json.dumps(m))
        if args.metrics:
            append_metrics(args.metrics, m)
        state.setdefault("batches", []).append(m)
        state["done_ids"] = sorted(set(state.get("done_ids") or []) | set(progress.get("done_ids", [])))
        state["halted"] = bool(halt["reason"])
        if halt["reason"]:
            state["halt_reason"] = halt["reason"]
        else:
            state.pop("halt_reason", None)
        save_json(args.state, state, mode=0o600)
        progress["halted"] = bool(halt["reason"])

    try:
        free = shutil.disk_usage(args.data_path).free
        q0 = queue_count(client)
        g0 = grab_count(client)
        rows0 = len(all_books(client))
        v.update(book_rows_before=rows0, queue_before=q0, grabs_before=g0,
                 queue=q0, grabs=g0, free_bytes=free)
        if free < min_free:
            halt["reason"] = "free-disk"

        def after_author(row, _aid, rows_of):
            """Evaluate the batch budgets and download counters."""
            nonlocal free
            q, g = queue_count(client), grab_count(client)
            v["queue"], v["grabs"] = q, g
            if q > q0 or g > g0:
                halt["stop"] = f"downloads queue={q} grabs={g}"
                return halt["stop"]
            free = shutil.disk_usage(args.data_path).free
            v["free_bytes"] = free
            if free < min_free:
                halt["stop"] = "free-disk"
                return halt["stop"]
            n = len(rows_of or [])
            halt["max_rows"] = max(halt["max_rows"], n)
            if n > args.max_author_rows:
                halt["stop"] = (f"author-rows {row['author']} rows={n} "
                                f"> {args.max_author_rows}")
                return halt["stop"]
            halt["stop"] = ""
            return ""

        if not halt["reason"]:
            failed = apply_fn(client, args, adds, ctx, de_tag_id, progress,
                              after_author=after_author, title_aliases=title_aliases)
            if not halt["reason"]:
                halt["reason"] = halt["stop"] or ("verify failed" if failed else None)

            v["settled"], _ = settle_rows(client, args.settle_interval, args.settle_wait)
            books = all_books(client)
            q, g = queue_count(client), grab_count(client)
            free = shutil.disk_usage(args.data_path).free
            v.update(book_rows_after=len(books), queue=q, grabs=g, free_bytes=free)

            for akey, aid in progress["author_ids"].items():
                name = names.get(akey, "")
                rows_of = [x for x in books if x.get("authorId") == aid or
                           (isinstance(x.get("author"), dict)
                            and x["author"].get("id") == aid)]
                halt["max_rows"] = max(halt["max_rows"], len(rows_of))
                if len(rows_of) > args.max_author_rows and not halt["reason"]:
                    halt["reason"] = (f"author-rows {name} rows={len(rows_of)} "
                                      f"> {args.max_author_rows}")
                allowed = (progress["baseline"].get(aid, set())
                           | progress["wanted"].get(aid, set()))
                stray = [x for x in rows_of
                         if x.get("monitored") and x.get("id") not in allowed]
                if stray and not halt["reason"]:
                    halt["reason"] = "stray monitored rows after settle"
                    progress["verify_failed"] = 1
            if (q > q0 or g > g0) and not halt["reason"]:
                halt["reason"] = f"downloads queue={q} grabs={g}"
            if free < min_free and not halt["reason"]:
                halt["reason"] = "free-disk"
    except Exception as exc:
        text = ("; ".join(str(x) for x in exc.args[0])
                if isinstance(exc, ToolError) and exc.args and isinstance(exc.args[0], list)
                else f"{type(exc).__name__}: {exc}")
        halt["reason"] = f"error: {redact_key(text, client.api_key)}"
        emit()
        raise
    emit()
    return bool(halt["reason"])
