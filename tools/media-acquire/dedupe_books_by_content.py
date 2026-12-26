#!/usr/bin/env python3
"""Find byte-identical books and quarantine the lower-ranked copies."""

import argparse
from collections import defaultdict
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys


EXTENSIONS = {".cbz", ".cbr", ".cb7", ".epub", ".mobi", ".azw3", ".pdf", ".djvu", ".fb2"}
VOLUME_RANGE = re.compile(r"(\d{1,3})\s*[-–]{1,2}\s*(\d{1,3})")
CHUNK = 1024 * 1024
QUARANTINE_MARKER = ".dedupe-quarantine"
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
RENAME_NOREPLACE = 1
RENAME_AT = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
if RENAME_AT is not None:
    RENAME_AT.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    RENAME_AT.restype = ctypes.c_int


def component(name):
    """Recognize a single ordinary directory name."""
    return isinstance(name, str) and bool(name.strip()) and name not in {".", ".."} and not (
        "/" in name or "\x00" in name
    )


@dataclass(frozen=True)
class Rules:
    """Deployment-specific ranking and scan rules."""

    excluded: list
    canonical: list
    languages: list
    primary: re.Pattern
    secondary: re.Pattern

    @classmethod
    def read(cls, path):
        """Require every policy field, including explicitly empty directory lists."""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ValueError("--rules must be readable UTF-8 JSON") from None
        if not isinstance(data, dict):
            raise ValueError("--rules must be a JSON object")

        def directories(key):
            values = data.get(key)
            if not isinstance(values, list) or not all(component(v) for v in values):
                raise ValueError(f"--rules {key} must list directory names")
            return values

        def pattern(key):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                try:
                    return re.compile(value)
                except re.error:
                    pass
            raise ValueError(f"--rules {key} must be a nonempty regular expression")

        languages = directories("languages")
        if len(languages) != 2 or len(set(languages)) != 2:
            raise ValueError("--rules languages must list two distinct folder names")
        return cls(directories("skip_directories"), directories("canonical_directories"),
                   languages, pattern("primary_language_pattern"), pattern("secondary_language_pattern"))

    def score(self, path, root):
        """Prefer language agreement, a wider range, a canonical shelf and a shorter path."""
        parent_name = (root / path).parent.name
        label = f"{path.name} {parent_name}"
        language = next((p for p in path.parts[:3] if p in self.languages), None)
        first, second = self.languages
        primary, secondary = self.primary.search(label), self.secondary.search(label)
        agreement = int(bool((language == first and primary) or
                             (language == second and secondary and not primary)))
        mismatch = int(bool(language == second and primary))
        match = VOLUME_RANGE.search(parent_name)
        span = max(0, int(match[2]) - int(match[1])) if match else 0
        return agreement - mismatch, span, path.parts[0] in self.canonical, -len(str(root / path))


@contextmanager
def directory(parent, parts, *, create=False):
    """Walk relative to an open directory without ever following symlinks."""
    fd = os.dup(parent)
    try:
        for part in parts:
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def regular_file(fd, name):
    """Open an ordinary file without following a symlink or blocking on a FIFO."""
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise OSError("not a regular file")
        yield f


def mark_quarantine(fd):
    """Mark the quarantine persistently before any move."""
    try:
        marker = os.open(QUARANTINE_MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                         0o600, dir_fd=fd)
    except FileExistsError:
        info = os.stat(QUARANTINE_MARKER, dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise OSError("invalid quarantine marker")
    else:
        os.close(marker)


def format_report(line, stream):
    """Prepare a report string using escapes for characters outside the output encoding."""
    encoding = stream.encoding or "utf-8"
    return line.encode(encoding, "backslashreplace").decode(encoding)


def report(line, *, prepared=False):
    """Write a report line, falling back to stderr if stdout cannot write it."""
    for stream in (sys.stdout, sys.stderr):
        try:
            text = line if prepared and stream is sys.stdout else format_report(line, stream)
            stream.write(text + "\n")
            stream.flush()
            return True
        except (OSError, ValueError):
            continue
    return False


def files_by_size(root, excluded, min_bytes):
    """Find eligible files in the tree, excluding quarantine and symlinks."""
    sizes = defaultdict(list)
    for base, dirs, names, fd in os.fwalk(".", dir_fd=root, follow_symlinks=False):
        if QUARANTINE_MARKER in names or QUARANTINE_MARKER in dirs:
            dirs.clear()
            continue
        dirs[:] = [name for name in dirs if name not in excluded]
        for name in names:
            if Path(name).suffix.lower() not in EXTENSIONS:
                continue
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode) and info.st_size >= min_bytes:
                sizes[info.st_size].append(Path(base) / name)
    return sizes


def duplicate_groups(root, excluded, min_bytes):
    """Use whole-file digests only for sets with matching sizes."""
    for size, paths in sorted(files_by_size(root, excluded, min_bytes).items(), reverse=True):
        if len(paths) < 2:
            continue
        groups = defaultdict(list)
        for path in paths:
            try:
                with directory(root, path.parent.parts) as fd, regular_file(fd, path.name) as f:
                    digest = hashlib.sha256()
                    for block in iter(lambda: f.read(CHUNK), b""):
                        digest.update(block)
                groups[digest.digest()].append(path)
            except OSError as error:
                report(f"SKIP {path}: {error}")
        for group in groups.values():
            if len(group) > 1:
                yield size, group


def same_bytes(first, second):
    """Compare every byte, including the end of both files."""
    while True:
        chunk = first.read(CHUNK)
        if chunk != second.read(CHUNK):
            return False
        if not chunk:
            return True


def identity(info):
    """Identify a file and the contents observed during comparison."""
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def check_entry(fd, name, expected):
    """Refuse an entry that changed during comparison."""
    if identity(os.stat(name, dir_fd=fd, follow_symlinks=False)) != expected:
        raise OSError("file changed during comparison")


def rename_no_replace(src_fd, dst_fd, name):
    """Atomically rename one file on Linux, refusing collisions and cross-device moves."""
    encoded = os.fsencode(name)
    if RENAME_AT(src_fd, encoded, dst_fd, encoded, RENAME_NOREPLACE) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def aliases_keeper_folder(root, keep_fd, keeper, source):
    """Detect an alias of the keeper folder anywhere along the source path."""
    keep_info = os.fstat(keep_fd)
    for parent in source.parents:
        if parent == keeper.parent or not parent.parts:
            break
        with directory(root, parent.parts) as fd:
            if os.path.samestat(keep_info, os.fstat(fd)):
                return True
    return False


def move_duplicate(root, quarantine, keeper, source, apply=True):
    """Return false for links, or verify and move a distinct copy on apply."""
    with ExitStack() as stack:
        keep_fd = stack.enter_context(directory(root, keeper.parent.parts))
        if aliases_keeper_folder(root, keep_fd, keeper, source):
            return False
        src_fd = stack.enter_context(directory(root, source.parent.parts))
        first = stack.enter_context(regular_file(keep_fd, keeper.name))
        second = stack.enter_context(regular_file(src_fd, source.name))
        keep_id = identity(os.fstat(first.fileno()))
        src_id = identity(os.fstat(second.fileno()))
        if keep_id[:2] == src_id[:2]:
            return False
        if not apply:
            return True
        if not same_bytes(first, second):
            raise OSError("contents no longer match keeper")
        dst_fd = stack.enter_context(directory(quarantine, source.parent.parts, create=True))
        check_entry(keep_fd, keeper.name, keep_id)
        check_entry(src_fd, source.name, src_id)
        rename_no_replace(src_fd, dst_fd, source.name)
        return True


def run(root, quarantine, args, rules):
    """Report the plan, and move qualifying duplicates only on explicit apply."""
    excluded = {*rules.excluded, args.quarantine}
    groups = moved = total_bytes = errors = 0
    for size, paths in duplicate_groups(root, excluded, args.min_bytes):
        keeper, *extras = sorted(paths, key=lambda p: rules.score(p, args.root), reverse=True)
        groups += 1
        errors += not report(f"KEEP {keeper}")
        for path in extras:
            action = "MOVED" if args.apply else "WOULD-MOVE"
            line = format_report(f"{action} {path}", sys.stdout)
            try:
                distinct = move_duplicate(root, quarantine, keeper, path, args.apply)
            except OSError as error:
                report(f"SKIP {path}: {error}")
                errors += 1
                continue
            if not distinct:
                errors += not report(f"LINK {path}")
                continue
            errors += not report(line, prepared=True)
            moved += 1
            total_bytes += size
    errors += not report(f"duplicate content groups: {groups}")
    errors += not report(f"{'MOVED' if args.apply else 'would move'} {moved} files ({total_bytes} bytes)")
    return int(bool(errors))


def main(argv=None):
    """Validate all settings before scanning, then preview or apply."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--quarantine", required=True, help="existing direct child of --root")
    parser.add_argument("--rules", required=True, type=Path)
    parser.add_argument("--min-bytes", required=True, type=int)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    if args.apply and RENAME_AT is None:
        parser.error("--apply requires the Linux renameat2 operation")
    if not component(args.quarantine):
        parser.error("--quarantine must name a direct child of --root")
    if args.min_bytes < 0:
        parser.error("--min-bytes must be nonnegative")
    try:
        rules = Rules.read(args.rules)
    except ValueError as error:
        parser.error(str(error))

    if not args.root.strip() or "\x00" in args.root:
        parser.error("--root must name a nonblank collection directory")
    args.root = Path(args.root).absolute()
    if ".." in args.root.parts or len(args.root.parts) == 1:
        parser.error("--root must name a collection directory without '..'")
    with ExitStack() as stack:
        anchor = os.open(args.root.anchor, DIRECTORY)
        stack.callback(os.close, anchor)
        try:
            root = stack.enter_context(directory(anchor, args.root.parts[1:]))
        except (OSError, ValueError):
            parser.error("--root must be an existing directory without symlinks")
        try:
            quarantine = stack.enter_context(directory(root, [args.quarantine]))
            if os.fstat(quarantine).st_dev != os.fstat(root).st_dev:
                parser.error("--quarantine must be on the same filesystem as --root")
        except OSError:
            parser.error("--quarantine must be an existing direct child without symlinks")
        if args.apply:
            fcntl.flock(root, fcntl.LOCK_EX)
            try:
                mark_quarantine(quarantine)
            except OSError:
                parser.error("--quarantine must accept a regular quarantine marker file")
        return run(root, quarantine, args, rules)


if __name__ == "__main__":
    raise SystemExit(main())
