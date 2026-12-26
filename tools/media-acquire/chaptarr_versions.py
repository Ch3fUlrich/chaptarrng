#!/usr/bin/env python3
"""Request per-(media, language) versions of a work in Chaptarr and search them, within the grab budget.

For each given base book id and each (media in {ebook,audio}) x (language in {de,en}) cell:
  1. POST /book/{id}/editions/wanted {mediaType, language}  -> a wanted-version row
     (a 2xx body carrying `id` and `wantedVersion` created|existing, or 422 with a structured body
     {reason, message, bookId, mediaType, language} when the work has no edition in that language;
     the 422 is LOGGED as `NO_VERSION reason=<code>` and the cell is skipped, never retried).
  2. monitor that row and trigger BookSearch on it (never "search all missing"), but only while the
     Chaptarr grab budget (`GET /grabbudget/status`) still has room today.

Dry-run by default (reads only); --apply mutates rows and searches. The global grab-budget config is
read-only: the tool reads `grabbudget/status` only, and --apply with search refuses (rc 4,
`ERROR budget: grab budget not enabled; refusing to search`) when that endpoint is missing or the budget
is disabled. --day-cap is only a local ceiling on top of the server maxPerDay; --run-cap limits this
tool's own searches per run. --no-ensure-budget is a deprecated no-op.

Output: one `CELL ...` line per cell, then a JSON summary as the last line. API key never printed.
Exit: 0 ok (422 cells are results, not failures); 2 for startup settings; 3 when any cell or search failed (`summary.errors > 0`,
SEARCH-ERROR lines included); 4 error (bad --media/--lang, grab budget not enabled on an
apply+search run, or every cell failed). On rc 4 the second-to-last stdout line is `REASON <ExcClass>: <msg>`
(every-cell failure: `REASON CellsFailed: ...`), the last the JSON summary. A response that is not
an object, or lacks `id` or `wantedVersion`, is an ERROR cell (fail closed), never counted as created.
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chaptarr_core as core  # noqa: E402

LANGS = {"de": "deu", "en": "eng"}
MEDIA = {"ebook": "ebook", "audio": "audiobook", "audiobook": "audiobook"}
REASON_RE = re.compile(r'"reason"\s*:\s*"([a-z_]+)"')
MSG_RE = re.compile(r'"message"\s*:\s*"((?:[^"\\]|\\.)*)')


def http_status(exc):
    m = re.search(r"ERROR HTTP (\d+) ", str(exc.args[0][0]) if exc.args and exc.args[0] else "")
    return int(m.group(1)) if m else None


def exc_text(exc, api_key=""):
    t = str(exc.args[0][0]) if exc.args and exc.args[0] else str(exc)
    if api_key:
        t = core.redact_key(t, api_key)
    return re.sub(r"\s+", " ", t)[:300]


def parse_no_version(exc):
    """(reason, message) from a 422 ToolError line; tolerant of the 300-char body truncation."""
    t = exc_text(exc)
    r = REASON_RE.search(t)
    m = MSG_RE.search(t)
    return (r.group(1) if r else "unspecified"), (m.group(1) if m else t.split(": ", 1)[-1])


def budget_status(client):
    try:
        return client.req("GET", "grabbudget/status")
    except core.ToolError as exc:
        if http_status(exc) == 404:
            return None
        raise


def run(client, book_ids, medias, langs, apply, search, search_existing, day_cap, run_cap,
        pause, out=print, sleep=time.sleep):
    summary = {"action": "apply" if apply else "dry-run", "cells": 0, "created": 0, "existing": 0,
               "no_version": 0, "errors": 0, "searched": 0, "skipped_budget": 0, "skipped_run_cap": 0,
               "results": []}
    status = budget_status(client)
    if status is None:
        out("BUDGET unavailable (image has no grab-budget endpoint)")
    else:
        out(f"BUDGET status {core.redact_key(json.dumps(status, sort_keys=True), client.api_key)}")
    # never write the grab-budget config; refuse to search unless the budget is verifiably on
    if apply and search and not (isinstance(status, dict) and status.get("enabled")):
        raise core.ToolError(["ERROR budget: grab budget not enabled; refusing to search"])
    fired = 0
    for bid in book_ids:
        for media in medias:
            for lang in langs:
                summary["cells"] += 1
                rec = {"book": bid, "media": media, "lang": lang}
                label = f"CELL book={bid} media={media} lang={lang}"
                if not apply:
                    out(f"{label} PLAN POST editions/wanted")
                    rec["status"] = "plan"
                    summary["results"].append(rec)
                    continue
                try:
                    row = client.req("POST", f"book/{bid}/editions/wanted",
                                     {"mediaType": media, "language": LANGS[lang], "searchForNewBook": False})
                except core.ToolError as exc:
                    if http_status(exc) == 422:
                        reason, msg = parse_no_version(exc)
                        out(f"{label} NO_VERSION reason={reason} msg={msg[:160]}")
                        rec.update(status="no_version", reason=reason)
                        summary["no_version"] += 1
                    else:
                        out(f"{label} ERROR {exc_text(exc, client.api_key)}")
                        rec.update(status="error")
                        summary["errors"] += 1
                    summary["results"].append(rec)
                    continue
                except OSError as exc:
                    out(f"{label} ERROR {type(exc).__name__}")
                    rec.update(status="error")
                    summary["errors"] += 1
                    summary["results"].append(rec)
                    continue
                kind = row.get("wantedVersion") if isinstance(row, dict) else None
                rid = row.get("id") if isinstance(row, dict) else None
                if kind not in ("created", "existing") or not rid:
                    out(f"{label} ERROR response without id and wantedVersion created|existing")
                    rec.update(status="error")
                    summary["errors"] += 1
                    summary["results"].append(rec)
                    continue
                safe_id = core.redact_key(rid, client.api_key) if isinstance(rid, str) else rid
                rec.update(status=kind, row=safe_id)
                summary["created" if kind == "created" else "existing"] += 1
                note = ""
                if search and rid and (kind == "created" or search_existing):
                    if status is not None:
                        status = budget_status(client)
                    bs = status if isinstance(status, dict) else {}
                    used = bs.get("grabsInLastDay", 0)
                    cap = min(day_cap, bs.get("maxPerDay") or day_cap)
                    if used >= cap:
                        note = f" SKIP-BUDGET used={used} cap={cap}"
                        rec["search"] = "skipped_budget"
                        summary["skipped_budget"] += 1
                    elif fired >= run_cap:
                        note = f" SKIP-RUN-CAP fired={fired} cap={run_cap}"
                        rec["search"] = "skipped_run_cap"
                        summary["skipped_run_cap"] += 1
                    else:
                        fired += 1
                        try:
                            client.req("PUT", "book/monitor", {"bookIds": [rid], "monitored": True})
                            client.req("POST", "command", {"name": "BookSearch", "bookIds": [rid]})
                            note = f" SEARCHED used={used} cap={cap}"
                            rec["search"] = "searched"
                            summary["searched"] += 1
                            sleep(pause)
                        except (core.ToolError, OSError) as exc:
                            note = f" SEARCH-ERROR {exc_text(exc, client.api_key)[:120]}"
                            rec["search"] = "error"
                            summary["errors"] += 1
                out(f"{label} {kind.upper()} row={safe_id}{note}")
                summary["results"].append(rec)
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keys-file", type=Path, help="private JSON file with CHAPTARR_API")
    ap.add_argument("--url", help="Chaptarr base URL (overrides CHAPTARR_URL)")
    ap.add_argument("--book-id", type=int, action="append", required=True,
                    help="base book row id of the work (repeatable)")
    ap.add_argument("--media", default="ebook,audio", help="comma list of ebook,audio (default both)")
    ap.add_argument("--lang", default="de,en", help="comma list of de,en (default both)")
    ap.add_argument("--apply", action="store_true", help="mutate (default: dry-run)")
    ap.add_argument("--no-search", action="store_true", help="create the rows only")
    ap.add_argument("--search-existing", action="store_true",
                    help="also search rows that already existed (default: only newly created rows)")
    ap.add_argument("--day-cap", type=int, default=40,
                    help="local ceiling on top of the server grab budget per 24h (default 40)")
    ap.add_argument("--run-cap", type=int, default=2, help="max searches this tool fires per run (default 2)")
    ap.add_argument("--no-ensure-budget", action="store_true",
                    help="deprecated no-op (the budget config is never written)")
    ap.add_argument("--pause", type=float, default=2.0, help="seconds between searches")
    ap.add_argument("--out", type=Path, help="write the JSON summary here on apply")
    args = ap.parse_args(argv)
    try:
        client = core.configured_client(args.url, args.keys_file)
    except core.SettingsError as error:
        ap.error(str(error))
    if args.no_ensure_budget:
        print("DEPRECATED --no-ensure-budget: the grab-budget config is never written; this flag is a no-op")
    try:
        medias = [MEDIA[m.strip()] for m in args.media.split(",") if m.strip()]
        langs = [l.strip() for l in args.lang.split(",") if l.strip()]
        if not medias or any(l not in LANGS for l in langs) or not langs:
            raise KeyError("media/lang")
    except KeyError:
        print("REASON BadArgs: bad --media/--lang (media: ebook,audio; lang: de,en)")
        print(json.dumps({"error": True}))
        return 4
    try:
        summary = run(client, args.book_id, list(dict.fromkeys(medias)), list(dict.fromkeys(langs)),
                      args.apply, not args.no_search, args.search_existing, args.day_cap, args.run_cap,
                      args.pause)
    except (core.ToolError, OSError, ValueError) as exc:
        print(f"REASON {type(exc).__name__}: {exc_text(exc, client.api_key)}")
        print(json.dumps({"error": True}))
        return 4
    line = json.dumps(summary, sort_keys=True)
    if args.apply and args.out:
        args.out.write_text(line + "\n")
    failed = bool(summary["cells"] and summary["errors"] >= summary["cells"]
                  and not (summary["created"] + summary["existing"] + summary["no_version"]))
    if failed:
        print("REASON CellsFailed: every cell failed (no row created, none existing, none 422)")
    print(line)
    return 4 if failed else 3 if summary["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
