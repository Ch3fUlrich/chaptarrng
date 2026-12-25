#!/usr/bin/env python3
"""check-file-size.py - our own commits may not make a code file longer than 400 lines.

THE RULE
    A code file fails when it is longer than 400 lines at HEAD AND our own commits made it
    longer on balance since this check exists. Our commits are the non-merge commits in
    ADOPTION..HEAD that the upstream branch does not contain. ADOPTION is the oldest commit
    that added this script (or --since REF). The balance of a file is the sum over those
    commits of (lines after - lines before), following renames inside a commit. A file new in
    one of our commits counts with its whole length; so does a pure copy, and so does a rename
    that rewrites most of the file (git shows it as delete plus add; that is wanted). So: +1 on
    a 500 line file fails, +5 and later -5 passes, splitting a long file into short ones
    passes, a new file of 401 lines fails. A type change is judged by its new side. A code file
    with a NUL byte in its first 8 KiB is a violation (not readable as text), not a skip.

    Merges never count: what upstream does (longer, deleted, renamed, criss-cross merges) cannot
    fail the check. Known limit: lines added inside a merge commit itself (a conflict
    resolution) are not seen.

WHAT IS A CODE FILE (suffix compared without case)
    .cs .ts .tsx .js .jsx .mjs .cjs .py .sh .ps1 .css .less .scss, minus: vendor/, third_party/,
    node_modules/; *.min.*, *.generated.*, *.g.cs, *.Designer.cs, *.d.ts; the database migration
    directories src/NzbDrone.Core/Datastore/Migration and .../BookshelfMigration (frozen history,
    one file per schema version). Data, documents and lock files are not code. Lines are counted
    like an editor does (a last line without a newline counts).

.filesize-allow (repository root, read from HEAD): one `path<TAB>reason` per line, reason required.

USAGE   python3 scripts/check-file-size.py [--upstream REF] [--since REF] [--head REF]
EXIT    0 ok, 1 violations or malformed config, 2 cannot decide (shallow clone, no upstream ref,
        ADOPTION not found).
"""
import argparse
import os
import subprocess
import sys

LIMIT = 400
SCRIPT_PATH = "scripts/check-file-size.py"
ALLOW_NAME = ".filesize-allow"
SUFFIXES = (".cs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py", ".sh", ".ps1", ".css", ".less", ".scss")
EXCLUDED_DIRS = {"vendor", "third_party", "node_modules"}
EXCLUDED_TREES = ("src/nzbdrone.core/datastore/migration/", "src/nzbdrone.core/datastore/bookshelfmigration/")
EXCLUDED_ENDS = (".g.cs", ".designer.cs", ".d.ts")
EXCLUDED_PARTS = (".min.", ".generated.")
LINKS = ("120000", "160000")


class Undecided(Exception):
    """No verdict is possible: exit 2, never a pass."""


def is_code(path):
    low = path.lower()
    parts = low.split("/")
    return (low.endswith(SUFFIXES) and not EXCLUDED_DIRS.intersection(parts[:-1])
            and not low.startswith(EXCLUDED_TREES) and not low.endswith(EXCLUDED_ENDS)
            and not any(bit in parts[-1] for bit in EXCLUDED_PARTS))


def esc(path):
    """Printable form: control characters and undecodable bytes escaped."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape", "backslashreplace").decode() for c in path)


def git(*args, input=None, check=True):
    run = subprocess.run(["git", "--no-replace-objects", *args], input=input, capture_output=True)
    if check and run.returncode:
        raise Undecided("git %s failed: %s" % (args[0], run.stderr.decode(errors="replace").strip()))
    return run


def commit_of(ref, what):
    run = git("rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}", check=False)
    if run.returncode:
        raise Undecided("%s %r does not resolve to a commit (fetch it first)" % (what, ref))
    return run.stdout.decode().strip()


def lines_of(data):
    """Lines by newline, a last line without one counts too; None when the content is not text."""
    return None if b"\0" in data[:8192] else data.count(b"\n") + (data[-1:] not in (b"", b"\n"))


def blobs(oids):
    """{oid: bytes} through one cat-file --batch."""
    wanted = sorted(set(oids))
    out = git("cat-file", "--batch", input=b"".join(o.encode() + b"\n" for o in wanted)).stdout if wanted else b""
    found, at = {}, 0
    for oid in wanted:
        end = out.index(b"\n", at)
        head = out[at:end].split()
        if len(head) != 3 or head[1] != b"blob":
            raise Undecided("object %s is not a readable blob" % oid)
        found[oid] = out[end + 1:end + 1 + int(head[2])]
        at = end + 2 + int(head[2])
    return found


def commit_changes(commit):
    """[(status, old path, new path, old mode, new mode, old oid, new oid)] of one commit."""
    tokens = git("diff-tree", "--root", "--no-commit-id", "-r", "-z", "-M", "--raw", "--no-abbrev",
                 commit).stdout.split(b"\0")
    result, i = [], 0
    while i < len(tokens) and tokens[i]:
        omode, nmode, ooid, noid, status = tokens[i].decode().lstrip(":").split()
        width = 2 if status[0] in "RC" else 1
        names = [os.fsdecode(t) for t in tokens[i + 1:i + 1 + width]]
        result.append((status[0], names[0], names[-1], omode, nmode, ooid, noid))
        i += 1 + width
    return result


def adoption(since, head):
    if since:
        return commit_of(since, "--since")
    found = git("log", "--diff-filter=A", "--format=%H", "--reverse", head, "--", SCRIPT_PATH).stdout.split()
    if not found:
        raise Undecided("cannot find the commit that added %s (pass --since REF)" % SCRIPT_PATH)
    return found[0].decode()


def balances(commits):
    """{path: lines gained by our commits} over the non-merge commits, oldest first."""
    changes = [commit_changes(c) for c in commits]
    data = blobs(e[6] for c in changes for e in c if e[0] != "D" and e[4] not in LINKS)
    data.update(blobs(e[5] for c in changes for e in c if e[0] in "DMRT" and e[3] not in LINKS))
    balance = {}
    for change in changes:
        for status, old, new, omode, nmode, ooid, noid in change:
            was_code = status in "DMRT" and omode not in LINKS and is_code(old)
            before = (lines_of(data[ooid]) or 0) if was_code else 0
            if status == "D" or nmode in LINKS or not is_code(new):  # leaves the code: its lines go, and count when it is back
                if was_code:
                    balance[old] = balance.get(old, 0) - before
                continue
            carried = balance.get(new, 0) + (balance.pop(old, 0) if status == "R" else 0)
            balance[new] = carried + (lines_of(data[noid]) or 0) - before
    return balance


def parse_allow(text):
    allowed, errors = set(), []
    for number, raw in enumerate(text.splitlines(), 1):
        if raw.strip() and not raw.startswith("#"):
            path, _, reason = raw.partition("\t")
            if not path or not reason.strip():
                errors.append("%s:%d: want `path<TAB>reason`, got: %s" % (ALLOW_NAME, number, esc(raw)))
            allowed.add(path)
    return allowed, errors


def check(upstream, since, head_ref):
    if git("rev-parse", "--is-shallow-repository").stdout.strip() == b"true":
        raise Undecided("shallow clone: our commits cannot be told from upstream's "
                        "(fetch the full history, e.g. actions/checkout fetch-depth: 0)")
    up, head = commit_of(upstream, "--upstream"), commit_of(head_ref, "--head")
    start = adoption(since, head)
    ours = git("rev-list", "--no-merges", "--reverse", "%s..%s" % (start, head), "^" + up).stdout.decode().split()
    allow = git("cat-file", "blob", "%s:%s" % (head, ALLOW_NAME), check=False)
    allowed, errors = parse_allow(allow.stdout.decode("utf-8", "replace") if allow.returncode == 0 else "")
    balance = balances(ours)
    entries = (e.split(b"\t", 1) for e in git("ls-tree", "-r", "-z", "--full-tree", head).stdout.split(b"\0") if e)
    tree = {os.fsdecode(raw): meta.split()[2].decode() for meta, raw in entries if meta.split()[0].decode() not in LINKS}
    judged = {p: o for p, o in tree.items() if p in balance and p not in allowed}
    data, failures = blobs(judged.values()), []
    for path, oid in sorted(judged.items()):
        length = lines_of(data[oid])
        if length is None:
            failures.append("FAIL %s: not readable as text (a code file with a NUL byte)" % esc(path))
        elif length > LIMIT and balance[path] > 0:
            failures.append("FAIL %s: %d lines > %d, our commits made it %d longer (split it, or add a "
                            "reasoned %s entry)" % (esc(path), length, LIMIT, balance[path], ALLOW_NAME))
    return failures, errors, "%d commit(s) of ours since %s, %d code file(s) judged" % (len(ours), start[:10], len(judged))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="check-file-size", description="our commits may not grow a code file past 400 lines")
    ap.add_argument("--upstream", default="upstream/main", help="the upstream branch (default %(default)s)")
    ap.add_argument("--since", help="the commit to count from (default: the commit that added this script)")
    ap.add_argument("--head", default="HEAD")
    args = ap.parse_args(argv)
    try:
        failures, errors, summary = check(args.upstream, args.since, args.head)
    except Undecided as exc:
        print("check-file-size: cannot decide - %s" % exc)
        return 2
    for line in failures + errors:
        print(line)
    verdict = "%d violation(s), %d config error(s)" % (len(failures), len(errors)) if failures or errors else "ok"
    print("check-file-size: %s - %s" % (verdict, summary))
    return 1 if failures or errors else 0


if __name__ == "__main__":
    sys.exit(main())
