#!/usr/bin/env python3
"""Plan or apply a TSV list of ebook seeds against Chaptarr."""

import argparse
import os
import sys
from contextlib import redirect_stderr, redirect_stdout

from chaptarr_api import (
    Client, SettingsError, ToolError, check_guard, connection_settings, redact_key, resolve_ctx,
)
from chaptarr_core import AliasTableError, load_title_aliases
from chaptarr_seed_apply import apply_adds, apply_author_adds
from chaptarr_seed_batch import run_batch
from chaptarr_seed_io import (
    is_ebook_seed, load_author_aliases, load_state, print_progress, read_seed, summary_json,
)
from chaptarr_seed_plan import plan, plan_author_lookup, select_batch


def parse_args(argv):
    """Accept shared options before or after either subcommand."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    diff = commands.add_parser("diff")
    apply = commands.add_parser("apply")
    apply.add_argument("--yes", action="store_true")
    apply.add_argument("--backup", metavar="FILE")

    def option(name, default=None, **settings):
        if settings.get("action") == "store_true":
            default = False
        parser.add_argument(name, default=default, **settings)
        for command in (diff, apply):
            command.add_argument(name, default=argparse.SUPPRESS, **settings)

    option("--url", help="HTTP(S) API base URL (or CHAPTARR_URL)")
    option("--keys-file", help="JSON file containing CHAPTARR_API (otherwise use the environment)")
    option("--seed", help="TSV file with id, title, author, type, language and optional ISBN")
    option("--sleep", 1.0, type=float, help="seconds between adds")
    option("--limit", type=int, help="plan only the first N ADD rows")
    option("--max-new-authors", type=int, help="maximum new authors (default 1 or the batch size)")
    option("--catalogue-wait", 60, type=float, help="maximum seconds for catalogue polling")
    option("--poll-start", 1.0, type=float, help=argparse.SUPPRESS)
    option("--author-wait", 30, type=float, help="maximum seconds to resolve a new author ID")
    option("--max-catalogue-rows", type=int, help="stop above this new catalogue size")
    option("--max-total-catalogue-rows", type=int, help="stop above this total new catalogue size")
    option("--quality-profile", help="exact ebook quality profile name")
    option("--metadata-profile", help="exact ebook metadata profile name")
    option("--refuse-metadata-profile-word",
           help="refuse batch metadata profile names containing this substring (case-insensitive)")
    option("--no-metadata-profile-refusal", action="store_true", help="disable batch metadata profile refusal")
    option("--language-tag-label", help="exact live tag label to enforce for lang=de ebook rows")
    option("--no-language-tag", action="store_true", help="disable the German ebook tag guard")
    option("--root-folder", help="exact ebook root folder path")
    option("--author-batch", type=int, nargs="?", const=10, help="work in groups of N authors (bare: 10)")
    option("--skip-ids", "", help="comma-separated seed IDs to skip")
    option("--author-lookup", action="store_true", help="add only authors without a matched seed row")
    option("--author-aliases", help="author alias JSON file (or CHAPTARR_AUTHOR_ALIASES)")
    option("--title-aliases", help="title alias JSON file (or CHAPTARR_TITLE_ALIASES)")
    option("--no-aliases", action="store_true", help="disable both alias tables")
    option("--batch-index", 0, type=int, help="zero-based author batch index")
    option("--state", help="batch resume and halt marker JSON file")
    option("--metrics", help="append batch metrics to this JSONL file")
    option("--max-author-rows", 2000, type=int, help="batch per-author catalogue ceiling")
    option("--min-free-gb", 20.0, type=float, help="batch minimum free disk space in GiB")
    option("--data-path", help="batch disk-check directory (or CHAPTARR_DATA_PATH)")
    option("--db-file", help="database file measured in batch metrics")
    option("--settle-interval", 5.0, type=float, help="seconds between batch settle polls")
    option("--settle-wait", 120.0, type=float, help="maximum seconds to wait for batch settling")
    option("--clear-halt", action="store_true", help="clear a batch halt and continue")

    args = parser.parse_args(argv)
    if not args.seed:
        parser.error("--seed is required")
    if args.author_lookup and args.author_batch is None:
        parser.error("--author-lookup requires --author-batch")
    if args.author_lookup and args.limit is not None:
        parser.error("--author-lookup does not use --limit")
    args.data_path = args.data_path or os.getenv("CHAPTARR_DATA_PATH")
    if args.action == "apply" and args.yes:
        if not args.backup:
            parser.error("--backup FILE is required when --yes is specified")
        if args.author_batch is not None:
            if not args.state:
                parser.error("--state FILE is required with --author-batch and --yes")
            if not args.data_path:
                parser.error("Set CHAPTARR_DATA_PATH or --data-path for confirmed batch apply.")
    return args


def alias_settings(args):
    """Load explicitly selected alias files or disable both tables."""
    if args.no_aliases:
        return {}, {}
    author_path = args.author_aliases or os.getenv("CHAPTARR_AUTHOR_ALIASES")
    title_path = args.title_aliases or os.getenv("CHAPTARR_TITLE_ALIASES")
    if not author_path or not title_path:
        raise SettingsError("Set --author-aliases and --title-aliases (or the corresponding "
                            "CHAPTARR_AUTHOR_ALIASES and CHAPTARR_TITLE_ALIASES variables), "
                            "or pass --no-aliases.")
    return load_author_aliases(author_path), load_title_aliases(title_path, required=True)


class RedactedOutput:
    """Filter the API key from diagnostics, including API-supplied values."""

    def __init__(self, stream, key):
        self.stream, self.key = stream, key

    def write(self, value):
        """Forward a redacted write to the original stream."""
        return self.stream.write(redact_key(value, self.key))


def main(argv=None):
    """Validate local inputs before reading from Chaptarr."""
    args = parse_args(argv)
    disabled = []
    if args.no_language_tag:
        disabled.append("--no-language-tag")
        args.language_tag_label = None
    if args.no_metadata_profile_refusal:
        disabled.append("--no-metadata-profile-refusal")
        args.refuse_metadata_profile_word = None
    if disabled:
        print("GUARDS OFF " + " ".join(disabled), flush=True)
    try:
        url, key, _ = connection_settings(args.url, args.keys_file)
    except SettingsError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    with redirect_stdout(RedactedOutput(sys.stdout, key)), redirect_stderr(RedactedOutput(sys.stderr, key)):
        try:
            author_aliases, title_aliases = alias_settings(args)
            seed_rows = read_seed(args.seed)
        except (AliasTableError, SettingsError, OSError, UnicodeError) as error:
            print(f"ERROR seed settings: {error}", file=sys.stderr)
            return 2
        except ToolError as error:
            for line in error.args[0]:
                print(line)
            summary = initial_summary(args)
            print_progress(summary)
            print(summary_json(summary))
            return 4
        return run(Client(url, key), args, seed_rows, author_aliases, title_aliases)


def initial_summary(args):
    """Create the stable counters returned even if the run fails."""
    return {"action": args.action, "add": 0, "present": 0, "unmatched": 0,
            "skip_type": 0, "deferred": 0, "new_authors": 0, "catalogue_rows": 0,
            "pending": 0, "written": 0,
            "batch": args.batch_index if args.author_batch is not None else None, "halted": False}


def validate_policies(args, rows):
    """Require a policy or explicit opt-out before the planner can make requests."""
    if args.author_batch is not None and not args.no_metadata_profile_refusal \
            and not (args.refuse_metadata_profile_word or "").strip():
        raise SettingsError("Batch mode requires --refuse-metadata-profile-word WORD "
                            "or --no-metadata-profile-refusal.")
    if args.no_language_tag:
        return
    if not (args.language_tag_label or "").strip() and any(
        is_ebook_seed(row) and row["lang"].lower() == "de" for row in rows
    ):
        raise SettingsError("German ebook seed rows require --language-tag-label LABEL "
                            "or --no-language-tag.")


def run(client, args, seed_rows, author_aliases, title_aliases):
    """Plan the requested seed scope and apply only after explicit confirmation."""
    batch_mode = args.author_batch is not None
    summary = initial_summary(args)
    max_new = args.max_new_authors if args.max_new_authors is not None else (
        args.author_batch if batch_mode else 1)
    failed = False
    try:
        if args.author_batch is not None and args.author_batch < 1:
            raise ToolError(["ERROR --author-batch must be >= 1"])
        local_lines = []
        skip = {x.strip() for x in (args.skip_ids or "").split(",") if x.strip()}
        if skip:
            summary["skipped_rows"] = [r["id"] for r in seed_rows if r["id"] in skip]
            seed_rows = [r for r in seed_rows if r["id"] not in skip]
            if summary["skipped_rows"]:
                local_lines.append("SKIP-LIST " + ",".join(summary["skipped_rows"]))
        if batch_mode and args.state and not args.author_lookup:
            done = set(load_state(args.state).get("done_ids") or [])
            if done & {r["id"] for r in seed_rows}:
                local_lines.append(f"DONE-SKIP {len(done & {r['id'] for r in seed_rows})}")
                seed_rows = [r for r in seed_rows if r["id"] not in done]
        validate_policies(args, seed_rows)
        check_guard(client, args.action)
        for line in local_lines:
            print(line)
        lines, adds, counts = plan(client, seed_rows, args.limit,
                                   author_fallback=not args.author_lookup,
                                   author_aliases=author_aliases, title_aliases=title_aliases)
        scope = dict(counts)
        lookup_names = list(counts.get("unmatched_only_names") or [])
        lookup_langs = dict(counts.get("unmatched_only_langs") or {})
        lookup_counts = None
        if args.author_lookup:
            lines, adds, counts = plan_author_lookup(client, lookup_names, lookup_langs)
            counts.update(new_authors=len(adds), skip_type=0, deferred=0)
            lookup_counts = dict(counts)
        work, rest = adds, []
        batch_head = []
        if batch_mode:
            work, rest, pending_total, batches_total = select_batch(
                adds, args.author_batch, args.batch_index)
            if not work:
                counts = {"add": 0, "present": counts["present"],
                          "unmatched": counts["unmatched"], "skip_type": counts["skip_type"],
                          "deferred": counts["deferred"] + len(adds), "new_authors": 0,
                          "pending": counts["pending"]}

                keep_prefixes = (("LOOKUP-AMBIGUOUS ", "LOOKUP-NOMATCH ") if args.author_lookup
                                 else ("PENDING ", "PENDING-AMBIGUOUS "))
                lines = [line for line in lines if line.startswith(keep_prefixes)]
                batch_head = ["BATCH none"]
            else:
                counts["add"] = len(work)
                counts["deferred"] += len(rest)
                counts["new_authors"] = sum(1 for a in work if a["new"])
                per = {}
                for a in work:
                    per.setdefault(a["akey"], []).append(a)
                batch_head = [f"BATCH index={args.batch_index} size={args.author_batch} "
                              f"authors={len(per)} pending_authors={pending_total} "
                              f"batches_total={batches_total} rows={len(work)}"]
                for akey in per:
                    batch_head.append(f"BATCHAUTHOR {per[akey][0]['row']['author']} "
                                      f"rows={len(per[akey])}")

                rest_ids = {a["row"]["id"] for a in rest}
                work_authors = {a["row"]["author"] for a in work}
                keep = []
                for ln in lines:
                    if ln.startswith("ADD ") and (ln[4:].split(" ")[0] in rest_ids):
                        continue
                    if ln.startswith("NEWAUTHOR ") and (ln[len("NEWAUTHOR "):].strip() not in work_authors):
                        continue
                    keep.append(ln)
                lines = keep
            batch_head.append(
                f"SCOPE ebook_rows={scope['ebook_rows']} seed_authors={scope['seed_authors']} "
                f"matched_authors={scope['matched_authors']} "
                f"unmatched_only_authors={scope['unmatched_only_authors']} "
                f"unmatched_rows={scope['unmatched']} pending_authors={pending_total}")
            if args.author_lookup:
                batch_head.append(
                    f"LOOKUP authors={len(lookup_names)} add={lookup_counts['add']} "
                    f"present={lookup_counts['present']} "
                    f"ambiguous={lookup_counts['ambiguous']} nomatch={lookup_counts['nomatch']}")
        if args.author_lookup and args.language_tag_label:
            de_rows = [a["row"]["id"] for a in adds
                       if (a["row"].get("lang") or "").lower() == "de"]
            if de_rows:
                raise ToolError([f"ERROR --author-lookup refuses de rows ({','.join(de_rows)}): "
                                 f"author-only adds do not set the configured language tag; "
                                 f"use the normal book path"])
        ctx, de_tag_id, ctx_line = resolve_ctx(
            client, work, args.root_folder, args.quality_profile, args.metadata_profile,
            language_tag_label=args.language_tag_label)
        refused = (args.refuse_metadata_profile_word or "").casefold()
        profile_name = str(ctx.get("metadataProfileName") or "")
        if batch_mode and refused and refused in profile_name.casefold():
            raise ToolError([f"ERROR batch mode imports FULL catalogues: refuse metadata "
                             f"profile '{ctx['metadataProfileName']}'; pass a full ebook profile"])
        summary.update(add=counts["add"], present=counts["present"],
                       unmatched=counts["unmatched"], skip_type=counts["skip_type"],
                       deferred=counts["deferred"], new_authors=counts["new_authors"],
                       pending=counts["pending"])
        print(ctx_line)
        for l in batch_head:
            print(l)
        if batch_mode and args.action == "diff" and args.state:
            _st = load_state(args.state)
            if _st.get("halted"):
                print(f"HALTED ({_st.get('halt_reason')}); apply --yes refuses "
                      f"until --clear-halt")
        for l in lines:
            print(l)
        if batch_mode and work:
            for a in rest:
                print(f"DEFER-BATCH {a['row']['id']}")
        over = counts["new_authors"] > max_new
        cap_msg = f"new authors {counts['new_authors']} > --max-new-authors {max_new}"
        writing = args.action == "apply" and args.yes
        if over and writing:
            raise ToolError([f"ERROR {cap_msg}"])
        if over:
            print(f"WARN {cap_msg}")
        if writing and work:
            if batch_mode:
                apply_fn = apply_author_adds if args.author_lookup else apply_adds
                failed = run_batch(client, args, work, ctx, de_tag_id, summary, apply_fn,
                                   title_aliases=title_aliases)
            else:
                failed = apply_adds(client, args, adds, ctx, de_tag_id, summary,
                                    title_aliases=title_aliases)
    except SettingsError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    except ToolError as exc:
        for l in exc.args[0]:
            print(l)
        if not summary.get("_progress_printed"):
            print_progress(summary)
        print(summary_json(summary))
        return 4
    except Exception as exc:
        print(f"ERROR {type(exc).__name__}: {exc}")
        if not summary.get("_progress_printed"):
            print_progress(summary)
        print(summary_json(summary))
        return 4
    if not batch_mode or not work:
        print_progress(summary, failed=failed)
    print(summary_json(summary))
    if failed or summary.get("halted"):
        return 3
    if not writing:
        return 1 if work else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
