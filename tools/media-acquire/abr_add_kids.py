#!/usr/bin/env python3
"""Preview or submit ABR audiobook series requests and export routing expressions."""

import argparse
from contextlib import nullcontext
import math
import os
from pathlib import Path
import stat
import sys
from tempfile import NamedTemporaryFile

from abr_kids_requests import REQUEST_ERRORS, Requests, describe, run_series
from abr_kids_routing import NEVER_MATCH, kids_authors_regex, kids_regex, kids_titles_regex, request_log_rows
from abr_kids_series import read_seed, tokens
from book_requests_bridge import abr_key, abr_url


def path_argument(value):
    """Reject an empty path before pathlib can interpret it as the working directory."""
    if not value.strip() or "\x00" in value:
        raise argparse.ArgumentTypeError("expected a nonblank path")
    return Path(value)


def parser_for_cli():
    """Expose deployment settings and the local output modes."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=path_argument)
    parser.add_argument("--series", default="", help="select by series name substring")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--kids-regex", action="store_true")
    modes.add_argument("--kids-authors", action="store_true")
    modes.add_argument("--kids-titles", type=path_argument)
    modes.add_argument("--apply", action="store_true")
    modes.add_argument("--dry-run", action="store_true", help="preview (the default)")
    parser.add_argument("--url")
    parser.add_argument("--keys-file", type=path_argument)
    parser.add_argument("--library", type=path_argument, action="append", help="existing shelf, repeatable")
    parser.add_argument("--lang", choices=["de", "en"])
    parser.add_argument("--region")
    parser.add_argument("--pages", type=int)
    parser.add_argument("--limit", type=int, help="run cap, 0 for no run cap")
    parser.add_argument("--per-series", type=int, help="override each series cap, 0 to use seed caps")
    parser.add_argument("--default-per-series", type=int, help="fallback for a seed row without a cap")
    parser.add_argument("--min-runtime", type=int)
    parser.add_argument("--sleep", type=float, default=0.3)
    parser.add_argument("--abr-log", type=path_argument, help="rebuild a log from existing requests")
    parser.add_argument("--added-log", type=path_argument, help="append successful requests during apply")
    return parser


def connection(parser, args):
    """Validate the endpoint and bearer settings before calling ABR."""
    try:
        url = abr_url(args.url)
    except ValueError as error:
        parser.error(str(error))
    try:
        key = abr_key(args.keys_file)
    except (OSError, ValueError):
        setting = "--keys-file containing ABR_API" if args.keys_file is not None else "ABR_API"
        parser.error(f"Set {setting} to provide a usable bearer key")
    return Requests(url, key)


def resolve_lane(parser, args):
    """Apply the legacy marketplace mapping after an explicit lane choice."""
    if args.region is not None and (len(args.region) != 2 or not args.region.isascii()
                                    or not args.region.islower() or not args.region.isalpha()):
        parser.error("--region must be a lowercase two-letter marketplace code")
    if args.lang is None and args.region is None:
        parser.error("--lang or --region is required")
    args.lang = args.lang or ("en" if args.region in ("us", "uk", "ca", "au") else "de")
    args.region = args.region or ("us" if args.lang == "en" else "de")


def validate_caps(parser, args):
    """Require explicit acquisition budgets and validate pacing."""
    for setting, minimum in (("pages", 1), ("limit", 0), ("per_series", 0), ("min_runtime", 1)):
        value = getattr(args, setting)
        if value is None or value < minimum:
            name = "--" + setting.replace("_", "-")
            parser.error(f"{name} must be supplied and at least {minimum}")
    if args.per_series == 0 and args.default_per_series is None:
        parser.error("--default-per-series is required when using seed caps")
    if args.default_per_series is not None and args.default_per_series < 0:
        parser.error("--default-per-series must be nonnegative")
    if not math.isfinite(args.sleep) or args.sleep < 0:
        parser.error("--sleep must be finite and nonnegative")


def signatures(parser, libraries):
    """Read every configured library before any ABR request."""
    if not libraries:
        parser.error("--library is required")
    present = []
    for path in libraries:
        try:
            present.extend(tokens(name) for name in os.listdir(path))
        except (OSError, ValueError):
            parser.error(f"--library is not a readable directory: {path}")
    return present


def validate_log(parser, path, setting, args):
    """Check that the requested log can be written without opening or creating it."""
    if path is None:
        return
    if (
        not path.parent.is_dir() or not os.access(path.parent, os.W_OK | os.X_OK)
        or path.is_symlink() or
        (path.exists() and (not path.is_file() or not os.access(path, os.W_OK)))
    ):
        parser.error(f"{setting} must name a writable file with an existing parent")
    if path.exists() and any(
        item is not None and item.exists() and path.samefile(item)
        for item in (args.seed, args.keys_file)
    ):
        parser.error(f"{setting} must differ from --seed and --keys-file")


def print_export(option, expression):
    """Keep the expression on stdout and diagnose empty exports on stderr."""
    if expression == NEVER_MATCH:
        print(f"{option}: empty export, emitting a never-matching expression", file=sys.stderr)
    print(expression)


def rebuild_log(client, rows, args):
    """Preview or atomically replace a local log with matching request rows."""
    lines = list(request_log_rows(rows, client.existing(timeout=120), args.lang))
    if args.apply:
        try:
            previous = args.abr_log.stat(follow_symlinks=False)
        except FileNotFoundError:
            previous = None
        if previous is not None and not stat.S_ISREG(previous.st_mode):
            raise OSError("--abr-log is no longer a regular file")
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.abr_log.parent,
                                    delete=False) as file:
                temporary = Path(file.name)
                file.writelines(lines)
                if previous is not None:
                    file.flush()
                    current = os.fstat(file.fileno())
                    if (current.st_uid, current.st_gid) != (previous.st_uid, previous.st_gid):
                        os.fchown(file.fileno(), previous.st_uid, previous.st_gid)
                    os.fchmod(file.fileno(), stat.S_IMODE(previous.st_mode))
            temporary.replace(args.abr_log)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    label = "wrote" if args.apply else "would write"
    print(f"{label} {len(lines)} rows to {args.abr_log} ({args.lang} lane)", flush=True)


def main(argv=None):
    """Validate the selected mode and run it without write side effects by default."""
    parser = parser_for_cli()
    args = parser.parse_args(argv)
    if args.kids_titles is not None:
        try:
            print_export("--kids-titles", kids_titles_regex(args.kids_titles))
        except (OSError, ValueError):
            parser.error("--kids-titles must name a readable UTF-8 request log")
        return 0
    if args.seed is None:
        parser.error("--seed is required")
    local = args.kids_regex or args.kids_authors
    if not local:
        resolve_lane(parser, args)
        if args.abr_log is None:
            validate_caps(parser, args)
    try:
        rows = read_seed(args.seed, default_cap=args.default_per_series or 0, filter_text=args.series)
    except (OSError, UnicodeError):
        parser.error("--seed must name a readable UTF-8 TSV file")
    except ValueError as error:
        parser.error(str(error))
    if local:
        if args.kids_regex:
            print_export("--kids-regex", kids_regex(rows))
        else:
            print_export("--kids-authors", kids_authors_regex(rows))
        return 0

    client = connection(parser, args)
    if args.abr_log is not None:
        validate_log(parser, args.abr_log, "--abr-log", args)
        try:
            rebuild_log(client, rows, args)
        except REQUEST_ERRORS as error:
            print(f"ABR log rebuild failed ({describe(error)})", file=sys.stderr)
            return 1
        return 0
    present = signatures(parser, args.library)
    validate_log(parser, args.added_log, "--added-log", args)
    print(f"seed series: {len(rows)} | lang={args.lang} region={args.region} pages<={args.pages}", flush=True)
    try:
        existing = client.existing()
        context = args.added_log.open("a", encoding="utf-8") if args.apply and args.added_log else nullcontext()
        with context as log:
            run_series(client, rows, args, present, existing, log)
    except REQUEST_ERRORS as error:
        print(f"ABR acquisition failed ({describe(error)})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
