#!/usr/bin/env python3
"""Compare committed source lengths with the last upstream tree merged into HEAD."""
import os
import subprocess
import sys

LIMIT = 400
ALLOW = ".filesize-allow"
SUFFIXES = (".cs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py", ".sh", ".ps1", ".css", ".less", ".scss")
EXCLUDED_DIRS = {"vendor", "third_party", "node_modules"}
EXCLUDED_TREES = ("src/nzbdrone.core/datastore/migration/", "src/nzbdrone.core/datastore/bookshelfmigration/")


def git(*args, input=None):
    return subprocess.run(["git", "--no-replace-objects", *args], input=input, capture_output=True, check=True).stdout


def is_code(path):
    name = path.lower().split("/")[-1]
    return (name.endswith(SUFFIXES) and not EXCLUDED_DIRS.intersection(path.lower().split("/")[:-1])
            and not path.lower().startswith(EXCLUDED_TREES)
            and not name.endswith((".g.cs", ".designer.cs", ".d.ts"))
            and ".min." not in name and ".generated." not in name)


def tree(ref):
    files = {}
    for entry in filter(None, git("ls-tree", "-rz", "--full-tree", ref).split(b"\0")):
        meta, raw_path = entry.split(b"\t", 1)
        mode, _, oid = meta.split()
        path = os.fsdecode(raw_path)
        if mode in (b"100644", b"100755") and (path == ALLOW or is_code(path)):
            files[path] = oid
    return files


def lengths(oids):
    """Count LF-delimited lines, including a final line without LF."""
    wanted = sorted(set(oids))
    data = git("cat-file", "--batch", input=b"\n".join(wanted) + b"\n") if wanted else b""
    counts, pos = {}, 0
    for oid in wanted:
        end = data.index(b"\n", pos)
        actual, kind, size = data[pos:end].split()
        if (actual, kind) != (oid, b"blob"):
            raise ValueError(f"unreadable blob {oid.decode()}")
        blob = data[end + 1:end + 1 + int(size)]
        counts[oid] = blob.count(b"\n") + (blob[-1:] not in (b"", b"\n"))
        pos = end + len(blob) + 2
    return counts


def grants(oid):
    entries = {}
    contents = git("cat-file", "blob", oid.decode()) if oid else b""
    for number, line in enumerate(os.fsdecode(contents).split("\n"), 1):
        if line.strip() and not line.startswith("#"):
            path, _, rest = line.partition("\t")
            amount, _, reason = rest.partition("\t")
            if not path or path in entries or not amount.isdecimal() or not reason.strip():
                raise ValueError(f"{ALLOW}:{number}: expected unique path<TAB>line allowance<TAB>reason")
            entries[path] = int(amount)
    return entries


def main(upstream):
    if git("rev-parse", "--is-shallow-repository").strip() == b"true":
        raise RuntimeError("fetch full history before comparing trees")
    base = git("merge-base", "HEAD", upstream).decode().strip()
    head, previous = tree("HEAD"), tree(base)
    allowed = grants(head.pop(ALLOW, None))
    counts = lengths(head.values())
    large = {path: counts[oid] for path, oid in head.items() if counts[oid] > LIMIT}
    counts = lengths(previous[path] for path in large if path in previous)
    failures = []
    for path, count in sorted(large.items()):
        cap = max(LIMIT, counts.get(previous.get(path), 0) + allowed.get(path, 0))
        if count > cap:
            failures.append((path, count, cap))
    if failures:
        renamed = git("diff", "--name-status", "-z", "--diff-filter=R", "-M", base, "HEAD")
        tokens = iter(os.fsdecode(renamed).split("\0"))
        renames = {new: old for _, old, new in zip(tokens, tokens, tokens)}
        for path, count, cap in failures:
            note = f" (Git rename from {renames[path]!r})" if path in renames else ""
            print(f"{path!r}: {count} lines > {cap}{note}")
        print("Use merge commits for upstream syncs so the gate can recognize upstream history.")
    print(f"Compared with {base[:12]}: {len(large)} files over {LIMIT}, {len(failures)} violations")
    return int(bool(failures))


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "upstream/main"))
    except ValueError as exc:
        sys.exit(str(exc))
    except (RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Cannot compare file sizes: {exc}", file=sys.stderr)
        sys.exit(2)
