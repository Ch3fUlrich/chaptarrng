"""Apply book or author-only seed plans and verify resulting monitoring."""

import re
import time

from chaptarr_core import build_add_payload, find_target, known_authors
from chaptarr_seed_author import (
    detag_author, post_author, print_catalogue_titles, settle_new_author, unmonitor_new_author,
)
from chaptarr_seed_catalogue import ambiguous_candidates, author_rows, record_known, resolve_known
from chaptarr_seed_io import save_json


def initialize_progress(progress):
    """Initialize the verification sets and progress counters for a write plan."""
    baseline = {}
    wanted = {}
    progress["baseline"], progress["wanted"] = baseline, wanted
    progress.setdefault("authors_added", 0)
    progress.setdefault("rows_added_monitored", 0)
    progress.setdefault("pending_rows", [])
    progress.setdefault("pending", 0)
    progress.setdefault("verify_failed", 0)
    progress.setdefault("author_ids", {})
    progress.setdefault("rows_done", 0)
    progress.setdefault("rows_skipped", 0)
    return baseline, wanted


def halt_check(after_author, row, aid, rows_of):
    """Run the batch stop checks when applying a batch."""
    if after_author is None:
        return ""
    return (after_author(row, aid, rows_of) or "").strip()


def apply_adds(client, args, adds, ctx, de_tag_id, progress, after_author=None, *, title_aliases=None):
    """Apply and verify planned book rows, continuing past recoverable skips."""
    entries = [{"row": a["row"]["id"], "title": a["row"]["title"],
                "author": a["row"]["author"]} for a in adds]
    save_json(args.backup, entries, mode=0o600)
    failed = False
    last = None

    known = known_authors(client)
    baseline, wanted = initialize_progress(progress)
    pending = set()

    for i, a in enumerate(adds):
        if last is not None and args.sleep > 0:
            wait = args.sleep - (time.monotonic() - last)
            if wait > 0:
                time.sleep(wait)
        last = time.monotonic()
        row, match, akey = a["row"], a["match"], a["akey"]
        needs_tag = de_tag_id is not None and (row["lang"] or "").lower() == "de"
        lk_author = match.get("author") if isinstance(match.get("author"), dict) else None
        fbid = match.get("foreignBookId")
        if akey in pending:
            print(f"PENDING {row['id']}")
            print(f"SKIP {row['id']} pending-author")
            progress["pending"] += 1
            progress["pending_rows"].append(row["id"])
            progress["rows_skipped"] += 1
            continue
        aid, kvia, _lib = resolve_known(known, lk_author, row["author"])
        if kvia in ("name-collision", "xref-ambiguous"):
            print(f"SKIP {row['id']} author-{kvia}")
            progress["rows_skipped"] = progress.get("rows_skipped", 0) + 1
            progress["pending_rows"].append(row["id"])
            continue
        created = aid is None
        resp = None
        if created:
            resp, aid = post_author(client, build_add_payload(
                lk_author, ctx, de_tag_id if needs_tag else None, fbid), lk_author)
            if aid is not None:
                created = False
                known[akey] = aid
                print(f"PRESENT-AUTHOR {row['author']}")
        if created:
            aid = settle_new_author(client, args, resp, lk_author, row["id"], row["author"])
            if aid is None:
                if needs_tag:
                    faid = (lk_author or {}).get("foreignAuthorId")
                    print(f"VERIFY-FAILED {row['id']} {row['title']}: "
                          f"author not resolved (foreignAuthorId={faid})")
                    progress["verify_failed"] = 1
                    progress["written"] += 1
                    failed = True
                    reason = halt_check(after_author, row, None, None)
                    if reason:
                        print(f"STOP {reason}")
                    break

                pending.add(akey)
                print(f"PENDING {row['id']}")
                print(f"SKIP {row['id']} pending-author")
                progress["pending"] += 1
                progress["pending_rows"].append(row["id"])
                progress["rows_skipped"] += 1
                continue
            known[akey] = aid
            progress["authors_added"] += 1
            progress["author_ids"][akey] = aid
            baseline[aid] = set()
            entries[i]["authorId"] = aid
            entries[i]["authorCreated"] = True
            save_json(args.backup, entries, mode=0o600)
        else:
            progress["author_ids"][akey] = aid
        record_known(known, lk_author, row["author"], aid)
        waited = 0
        delay = args.poll_start
        prev, same = None, 0
        unmonitor_done = False
        try:
            if created and needs_tag and not detag_author(client, aid, row, de_tag_id):
                print(f"VERIFY-FAILED {row['id']} {row['title']}: language tag missing on ebookTags")
                progress["verify_failed"] = 1
                failed = True
                reason = halt_check(after_author, row, aid, None)
                if reason:
                    print(f"STOP {reason}")
                break
            # A new catalogue may appear in several polls as metadata arrives.
            while True:
                rows_of = author_rows(client, aid)
                if aid not in baseline:
                    baseline[aid] = {x["id"] for x in rows_of if x.get("monitored")}
                target = find_target(rows_of, fbid, match, row["id"], row["title"],
                                     seed_lang=row.get("lang"), title_aliases=title_aliases)
                same = same + 1 if len(rows_of) == prev else 0
                prev = len(rows_of)

                if not created or (target is not None and same >= 2) or waited >= args.catalogue_wait:
                    break
                step = min(delay, args.catalogue_wait - waited)
                time.sleep(step)
                waited += step
                delay *= 2

            unstable = created and same < 2
            if created:
                progress["written"] += 1
                n_rows = len(rows_of)
                print(f"CATALOGUE {row['author']} rows={n_rows} "
                      f"monitored={sum(1 for x in rows_of if x.get('monitored'))}")
                progress["catalogue_rows"] += n_rows
                if (args.max_catalogue_rows is not None and n_rows > args.max_catalogue_rows) or \
                        (args.max_total_catalogue_rows is not None
                         and progress["catalogue_rows"] > args.max_total_catalogue_rows):
                    print(f"STOP catalogue cap exceeded ({row['author']} rows={n_rows}, "
                          f"total={progress['catalogue_rows']})")
                    failed = True
                    break
            if unstable and target is not None:
                print(f"VERIFY-FAILED {row['id']} {row['title']}: "
                      f"catalogue count not stable after {waited:g}s (rows={len(rows_of)})")
                progress["verify_failed"] = 1
                failed = True
                break
            if target is None:
                if not rows_of:
                    print(f"NOCATALOGUE {row['id']} {row['author']}: author {aid} has 0 catalogue "
                          f"rows after {waited:g}s (metadata refresh pending or empty)")
                print_catalogue_titles(row["author"], rows_of)
                cands = ambiguous_candidates(rows_of, match, row["title"])
                if len(cands) > 1:
                    print(f"PENDING-AMBIGUOUS {row['id']} n={len(cands)}: " + " | ".join(
                        re.sub(r"\s+", " ", str(x.get("title") or "")).strip()[:80] for x in cands[:10]))
                if created and (not a.get("via") or len(cands) > 1):
                    failed = True
                    print(f"VERIFY-FAILED {row['id']} {row['title']}: "
                          f"target not in catalogue after {waited:g}s")
                    progress["verify_failed"] = 1
                    reason = halt_check(after_author, row, aid, rows_of)
                    if reason:
                        print(f"STOP {reason}")
                    break
                print(f"PENDING {row['id']}")
                print(f"SKIP {row['id']} target-not-in-catalogue")
                progress["pending"] += 1
                progress["pending_rows"].append(row["id"])
                progress["rows_skipped"] += 1
                continue
            bid = target["id"]
            if not created:
                entries[i]["authorId"] = aid
                entries[i]["authorCreated"] = False

            client.req("PUT", "book/monitor", {"bookIds": [bid], "monitored": True})
            if not created:
                progress["written"] += 1
            wanted.setdefault(aid, set()).add(bid)
            rows_of = author_rows(client, aid)
            problems = []
            bk = next((x for x in rows_of if x.get("id") == bid), None)
            if bk is None:
                problems.append("book missing on read-back")
            elif not bk.get("monitored"):
                problems.append("monitored=false")
            stray = [x for x in rows_of if x.get("monitored") and x.get("id") != bid
                     and x.get("id") not in baseline[aid] | wanted[aid]]
            if stray:
                problems.append(f"{len(stray)} other row(s) of the author monitored")
            if bk is not None:
                ao = bk.get("addOptions")
                if isinstance(ao, dict) and (ao.get("searchForNewBook") or
                                              ao.get("searchForMissingBooks")):
                    problems.append("search flags on")
            if problems:
                failed = True
                print(f"VERIFY-FAILED {row['id']} {row['title']}: {', '.join(problems)}")
                progress["verify_failed"] = 1
                reason = halt_check(after_author, row, aid, rows_of)
                if reason:
                    print(f"STOP {reason}")
                break
            if created:
                unmonitor_new_author(client, aid)
                unmonitor_done = True
            entries[i]["authorId"] = aid
            entries[i]["bookId"] = bid
            save_json(args.backup, entries, mode=0o600)
            progress["rows_added_monitored"] += 1
            progress["rows_done"] += 1
            progress.setdefault("done_ids", []).append(row["id"])
            reason = halt_check(after_author, row, aid, rows_of)
            if reason:
                print(f"STOP {reason}")
                failed = True
                break
        finally:
            if created and not unmonitor_done:
                try:
                    unmonitor_new_author(client, aid)
                    if failed:
                        print(f"WARN unmonitor-after-failure aid={aid}")
                except Exception as e:
                    print(f"WARN unmonitor-failed aid={aid} err={e}")
                    if failed:
                        print(f"WARN unmonitor-after-failure aid={aid}")
    return failed

def apply_author_adds(client, args, adds, ctx, _de_tag_id, progress, after_author=None, *, title_aliases=None):
    """Add authors without monitoring books and verify the resulting catalogues."""
    entries = [{"row": a["row"]["id"], "author": a["row"]["author"]} for a in adds]
    save_json(args.backup, entries, mode=0o600)
    failed = False
    last = None
    known = known_authors(client)
    baseline, wanted = initialize_progress(progress)

    for i, a in enumerate(adds):
        if last is not None and args.sleep > 0:
            wait = args.sleep - (time.monotonic() - last)
            if wait > 0:
                time.sleep(wait)
        last = time.monotonic()
        row, akey = a["row"], a["akey"]
        name = row["author"]
        lk_author = a["lk_author"]
        aid, kvia, _lib = resolve_known(known, lk_author, name)
        if kvia in ("name-collision", "xref-ambiguous"):
            print(f"SKIP {row['id']} author-{kvia}")
            progress["rows_skipped"] = progress.get("rows_skipped", 0) + 1
            progress["pending_rows"].append(row["id"])
            continue
        if aid is not None:
            print(f"PRESENT-AUTHOR {name}")
            continue
        resp, aid = post_author(client, build_add_payload(a["lk_author"], ctx, None, None),
                                a["lk_author"])
        if aid is not None:
            known[akey] = aid
            record_known(known, lk_author, name, aid)
            print(f"PRESENT-AUTHOR {name}")
            continue
        aid = settle_new_author(client, args, resp, a["lk_author"], row["id"], name)
        if aid is None:
            print(f"PENDING {row['id']}")
            print(f"SKIP {row['id']} pending-author")
            progress["pending"] += 1
            progress["pending_rows"].append(row["id"])
            progress["rows_skipped"] += 1
            continue
        known[akey] = aid
        record_known(known, lk_author, name, aid)
        progress["authors_added"] += 1
        progress["author_ids"][akey] = aid
        progress["written"] += 1
        baseline[aid] = set()
        wanted[aid] = set()
        entries[i]["authorId"] = aid
        entries[i]["authorCreated"] = True
        save_json(args.backup, entries, mode=0o600)
        waited = 0
        delay = args.poll_start
        prev, same = None, 0
        rows_of = []
        unmonitor_done = False
        try:
            while True:
                rows_of = author_rows(client, aid)
                same = same + 1 if len(rows_of) == prev else 0
                prev = len(rows_of)
                if (same >= 2 and len(rows_of) >= 1) or waited >= args.catalogue_wait:
                    break
                step = min(delay, args.catalogue_wait - waited)
                time.sleep(step)
                waited += step
                delay *= 2
            n_rows = len(rows_of)
            monitored = sum(1 for x in rows_of if x.get("monitored"))
            print(f"CATALOGUE {name} rows={n_rows} monitored={monitored}")
            progress["catalogue_rows"] += n_rows
            if (args.max_catalogue_rows is not None and n_rows > args.max_catalogue_rows) or \
                    (args.max_total_catalogue_rows is not None
                     and progress["catalogue_rows"] > args.max_total_catalogue_rows):
                print(f"STOP catalogue cap exceeded ({name} rows={n_rows}, "
                      f"total={progress['catalogue_rows']})")
                failed = True
                break
            problems = []
            if n_rows == 0:
                problems.append(f"catalogue empty after {waited:g}s")
            if monitored:
                problems.append(f"{monitored} row(s) monitored")
            for x in rows_of:
                ao = x.get("addOptions")
                if isinstance(ao, dict) and (ao.get("searchForNewBook") or
                                              ao.get("searchForMissingBooks")):
                    problems.append("search flags on")
                    break
            if problems:
                print(f"VERIFY-FAILED {row['id']} {name}: {', '.join(problems)}")
                progress["verify_failed"] = 1
                reason = halt_check(after_author, row, aid, rows_of)
                if reason:
                    print(f"STOP {reason}")
                failed = True
                break
            unmonitor_new_author(client, aid)
            unmonitor_done = True
            entries[i]["authorId"] = aid
            save_json(args.backup, entries, mode=0o600)
            progress["rows_done"] += 1
            reason = halt_check(after_author, row, aid, rows_of)
            if reason:
                print(f"STOP {reason}")
                failed = True
                break
        finally:
            if not unmonitor_done:
                try:
                    unmonitor_new_author(client, aid)
                    if failed:
                        print(f"WARN unmonitor-after-failure aid={aid}")
                except Exception as e:
                    print(f"WARN unmonitor-failed aid={aid} err={e}")
                    if failed:
                        print(f"WARN unmonitor-after-failure aid={aid}")
    return failed
