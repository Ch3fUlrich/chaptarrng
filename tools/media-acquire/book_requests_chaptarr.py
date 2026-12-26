#!/usr/bin/env python3
"""Hand Shelfmark requests from the request ledger over to Chaptarr.

Selects the ledger's current rows whose key is `shelfmark:*`, state `requested`, media
ebook|audiobook, and resolves each against Chaptarr with chaptarr_core.lookup_match
(exactly one normalised title+author hit, never a guess). Dry-run by default; --apply mutates.

- no / ambiguous match -> `no_source` (note; payload.handoff.tries). A no_source row of this
  tool is retried once --retry-hours (24) have passed since its last event, up to
  --max-retries (7) retries, then `parked`. No_source rows Shelfmark itself set (no
  handoff payload) are never touched.
- One action per (foreignBookId, media); all ledger rows of that key are recorded together
  (rows are first grouped by (norm title, norm author, media) so a duplicate costs no lookup).
- Authors are re-read by foreignAuthorId before EVERY POST /author (no duplicate POST, also
  after a crashed run). New author -> POST /author via build_add_payload(media=...): only
  that media's lane (ebook* XOR audiobook*), root/profiles resolved per media (per-media pins
  --{ebook,audiobook}-{metadata,quality}-profile / -root-folder, empty = auto). POST uses
  searchForNewBook=false because addOptions monitor=specificBook is only a hint and live
  Chaptarr may ignore it: after the hand-off creates an author we read its lane, unmonitor any
  row but the target and every book the ledger already records for this author
  (`UNMONITOR author=<id> n=<k>`), then monitor + BookSearch the target explicitly. The same
  happens on the later run that finds a still-pending created author's target; a pre-existing
  author's other rows are never touched.
  Existing author -> fresh GET book?authorId=: book present -> PUT book/monitor + BookSearch;
  absent -> POST /book then monitor + search; a refused POST /book -> RefreshAuthor, the row
  stays `requested` with a note and is retried next run.
- `in_chaptarr` (note "chaptarr author=<id> book=<id> media=<m>") is recorded right after
  each action; a new author whose book is not in the catalogue yet stays `requested`
  (note "... added; book pending catalogue ...", summary "pending") and is retried next
  run. The "added;" mark is written when THIS run created the author and kept by every later
  pending run of that author; a pre-existing author whose POST /book returned no id gets
  "... book pending catalogue ..." without it.
  An existing author whose <media>RootFolderPath != the media root is refused
  (lane guard). Chaptarr 5xx / timeout -> the row stays `requested`, nothing recorded.
- --max-adds N (default 5) limits mutating actions only; dry-run prints
  `planned=N cap=M would_apply=min(N,M)` and makes no mutating call and no ledger write.

Exit: 0 ok, 2 startup settings error, 4 error (guard, unresolvable root/profile). On rc 4 the
second-to-last line is `REASON <ExcClass>: <msg>` (redacted) and the last line is JSON.
"""
import argparse
import http.client
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_requests_ledger as ledger  # noqa: E402
import chaptarr_core as core  # noqa: E402

from book_requests_chaptarr_actions import (  # noqa: E402
    SOURCE, build_actions, ctx_for, execute, has_added_mark, iso, note_changed, parse_ts,
    redact_msg, select_rows, toolerror_line, transient,
)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--keys-file", type=Path, help="private JSON file with CHAPTARR_API")
    ap.add_argument("--url", help="Chaptarr base URL (overrides CHAPTARR_URL)")
    ap.add_argument("--db", type=Path, help="ledger path (overrides BOOK_REQUESTS_DB or APPS_ROOT)")
    ap.add_argument("--apply", action="store_true", help="mutate (default: dry-run)")
    ap.add_argument("--max-adds", type=int, default=5)
    ap.add_argument("--retry-hours", type=float, default=24)
    ap.add_argument("--max-retries", type=int, default=7)
    ap.add_argument("--now", help="ISO timestamp (tests)")
    for media in ("ebook", "audiobook"):
        for setting in ("metadata-profile", "quality-profile", "root-folder"):
            env_name = f"CHAPTARR_{media}_{setting.replace('-', '_')}".upper()
            ap.add_argument(f"--{media}-{setting}", default=os.getenv(env_name),
                            help=f"exact name or path (overrides {env_name})")
    args = ap.parse_args(argv)
    try:
        db = args.db or ledger.default_db_path()
        client = core.configured_client(args.url, args.keys_file)
        title_aliases = core.load_title_aliases()
    except (RuntimeError, core.SettingsError, core.AliasTableError) as error:
        ap.error(str(error))
    try:
        rows = ledger.read_current(db)
    except FileNotFoundError:
        ap.error("Request ledger file does not exist.")
    except (OSError, sqlite3.Error):
        ap.error("Request ledger is unusable. Supply a readable ledger database.")
    if args.apply and not os.access(db, os.W_OK):
        ap.error("Request ledger is unusable with --apply: the file is write-protected.")
    now = parse_ts(args.now) if args.now else datetime.now(timezone.utc)
    pins = {
        media: {setting: getattr(args, f"{media}_{setting}") or None
                for setting in ("metadata_profile", "quality_profile", "root_folder")}
        for media in ("ebook", "audiobook")
    }
    summary = {"action": "apply" if args.apply else "dry-run", "selected": 0, "planned": 0,
               "cap": args.max_adds, "applied": 0, "no_source": 0, "parked": 0,
               "deferred": 0, "stayed": 0, "pending": 0, "unmonitored": 0,
               "author_books": 0, "monitored_before": 0, "monitored_after": 0}
    api_key = client.api_key
    conn = None
    try:
        core.check_guard(client, "apply" if args.apply else "diff")  # a dry run writes nothing: only names it
        if args.apply:
            conn = ledger.connect(db, create=False)
            rows = ledger.current(conn)
        selected = select_rows(rows, now, args.retry_hours)
        summary["selected"] = len(selected)
        actions, failures = build_actions(client, selected) if selected else ([], [])
        ctx_cache = {}
        for media in sorted({a["media"] for a in actions}):
            ctx_for(client, media, ctx_cache, pins)      # fail before any mutation
        planned = len(actions)
        would = min(planned, args.max_adds)
        summary["planned"] = planned
        print(f"planned={planned} cap={args.max_adds} would_apply={would}")
        for a in actions:
            m = a["match"]
            print(core.redact_key(f"PLAN {a['media']} {m.get('title')} - {core.author_name_of(m)} "
                                  f"rows={len(a['rows'])}", api_key))
        for r, tries, why in failures:
            tries += 1
            parked = tries > args.max_retries
            why = core.redact_key(why, api_key)
            print(core.redact_key(
                f"{'PARK' if parked else 'NO-SOURCE'} {r['request_key']}: {why} (try {tries})",
                api_key))
            if not args.apply:
                continue
            if has_added_mark(conn, r["request_key"]):
                continue     # keep the creator mark; the completion run needs it to prune
            kw = {"note": why + f" (try {tries}/{args.max_retries + 1})", "ts": iso(now),
                  "payload": {"origin": "shelfmark", "handoff": {"tries": tries}}}
            if parked:
                ledger.record_if_changed(conn, r["request_key"], "parked", SOURCE, **kw)
                summary["parked"] += 1
            else:
                if r["state"] == "no_source":
                    ledger.record(conn, r["request_key"], "no_source", SOURCE, **kw)
                else:
                    ledger.record_if_changed(conn, r["request_key"], "no_source", SOURCE, **kw)
                summary["no_source"] += 1
        if args.apply:
            for i, a in enumerate(actions):
                if i >= args.max_adds:
                    summary["deferred"] += 1
                    print(core.redact_key(f"DEFER {a['media']} {a['match'].get('title')}", api_key))
                    continue
                try:
                    aid, bid, stats, created = execute(
                        client, a, ctx_cache, pins, conn, title_aliases=title_aliases)
                    summary["unmonitored"] += stats["unmonitored"]
                    summary["author_books"] += stats["author_books"]
                    summary["monitored_before"] += stats["monitored_before"]
                    summary["monitored_after"] += stats["monitored_after"]
                except (core.ToolError, OSError, ValueError,
                        http.client.HTTPException) as exc:
                    msg = str(exc.args[0][0] if isinstance(exc, core.ToolError) and exc.args
                              else exc)
                    summary["stayed"] += len(a["rows"])
                    request_key = core.redact_key(a["rows"][0]["request_key"], api_key)
                    print(f"STAYS-REQUESTED {request_key}: "
                          f"{redact_msg(msg, api_key=api_key, max_len=200)}")
                    if not transient(exc):
                        for r in a["rows"]:
                            if has_added_mark(conn, r["request_key"]):
                                continue     # the error note would hide the hand-off creator
                                             # mark and make the completion run skip the prune
                            note = redact_msg(msg, api_key=api_key)
                            if note_changed(conn, r["request_key"], note):
                                ledger.record(conn, r["request_key"], "requested", SOURCE,
                                              note=note, ts=iso(now),
                                              payload={"origin": "shelfmark"})
                    continue
                if bid is None:         # book not in the catalogue yet: retry next run
                    # only an author THIS run created may be marked "added;" (the hand-off
                    # creator mark); a pre-existing author's pending book must not wear it.
                    # A still-pending author a PREVIOUS run created keeps its mark: overwriting
                    # it would make the completion run forget the author was hand-off-created.
                    added_prefix = f"chaptarr author={aid} added; book pending catalogue"
                    keep_added = created or any(
                        str((ledger.latest(conn, r["request_key"]) or {}).get("note", ""))
                        .startswith(added_prefix) for r in a["rows"])
                    if keep_added:
                        note = f"chaptarr author={aid} added; book pending catalogue " \
                               f"media={a['media']}"
                    else:
                        note = f"chaptarr author={aid} book pending catalogue " \
                               f"media={a['media']}"
                    for r in a["rows"]:
                        if note_changed(conn, r["request_key"], note):
                            ledger.record(conn, r["request_key"], "requested", SOURCE,
                                          note=note, ts=iso(now),
                                          payload={"origin": "shelfmark"})
                    summary["pending"] += len(a["rows"])
                    print(core.redact_key(f"PENDING {note}", api_key))
                    continue
                note = f"chaptarr author={aid} book={bid} media={a['media']}"
                for r in a["rows"]:
                    ledger.record_if_changed(conn, r["request_key"], "in_chaptarr", SOURCE,
                                             note=note, ts=iso(now),
                                             payload={"origin": "shelfmark"})
                summary["applied"] += 1
                print(core.redact_key(f"IN-CHAPTARR {note}", api_key))
    except core.ToolError as exc:
        for l in exc.args[0]:
            print(redact_msg(l, api_key=api_key))
        print(f"REASON ToolError: {redact_msg(toolerror_line(exc), api_key=api_key)}")
        print(json.dumps(summary))
        return 4
    except Exception as exc:
        print(f"REASON {type(exc).__name__}: {redact_msg(exc, api_key=api_key)}")
        print(json.dumps(summary))
        return 4
    finally:
        if conn is not None:
            conn.close()
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
