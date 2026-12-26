"""Offline recovery tests through the CLI."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, redirect_stdout
import errno
import io
import json
import os
from threading import Event

import pytest

import dedupe_books_by_content as tool
from chaptarr_test_http import invoke


@pytest.fixture
def recovery(tmp_path):
    root = tmp_path / "collection"
    root.mkdir()
    (root / "quarantine").mkdir()
    config = tmp_path / "settings.json"
    rules = {
        "skip_directories": ["arrivals"],
        "canonical_directories": ["illustrated"],
        "languages": ["de", "en"],
        "primary_language_pattern": r"(?i)deutsch",
        "secondary_language_pattern": r"(?i)english",
    }
    config.write_text(json.dumps(rules))
    args = ["--root", str(root), "--quarantine", "quarantine",
            "--rules", str(config), "--min-bytes", "2"]

    def book(name, content=b"identical book"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    return root, config, args, book


@pytest.mark.parametrize("option", ["--root", "--quarantine", "--rules", "--min-bytes"])
def test_missing_setting_stops_before_scan(recovery, monkeypatch, option):
    _, _, args, _ = recovery
    index = args.index(option)
    monkeypatch.setattr(os, "fwalk", lambda *a, **k: pytest.fail("unexpected scan"))
    result = invoke(tool.main, [*args[:index], *args[index + 2:], "--apply"])
    assert result.returncode == 2 and option in result.stderr


@pytest.mark.parametrize("field", [
    "skip_directories", "canonical_directories", "languages",
    "primary_language_pattern", "secondary_language_pattern",
])
def test_missing_rule_stops_before_scan(recovery, monkeypatch, field):
    _, config, args, _ = recovery
    rules = json.loads(config.read_text())
    del rules[field]
    config.write_text(json.dumps(rules))
    monkeypatch.setattr(os, "fwalk", lambda *a, **k: pytest.fail("unexpected scan"))
    result = invoke(tool.main, [*args, "--apply"])
    assert result.returncode == 2 and field in result.stderr


def test_preview_then_move_preserves_ranked_keeper_and_contents(recovery):
    root, _, args, book = recovery
    keeper = book("illustrated/de/01-09/Atlas Deutsch.cbz")
    drops = [
        book("illustrated/en/01-99/Atlas Deutsch.cbz"),
        book("illustrated/de/01-02/Atlas Deutsch.cbz"),
        book("legacy/de/01-09/Atlas Deutsch.cbz"),
        book("illustrated/de/01-09/Longer Atlas Deutsch.cbz"),
    ]
    ignored = [book("arrivals/pending.cbz"), book("notes.txt"),
               book("thin.cbz", b"x"), book("slim.cbz", b"x"),
               book("quarantine/previous.cbz")]
    preview = invoke(tool.main, args)
    assert preview.returncode == 0
    assert "would move 4 files" in preview.stdout
    assert all(p.exists() for p in [keeper, *drops, *ignored])
    assert invoke(tool.main, [*args, "--apply"]).returncode == 0
    assert all(p.exists() for p in [keeper, *ignored])
    for drop in drops:
        assert not drop.exists()
        assert (root / "quarantine" / drop.relative_to(root)).read_bytes() == keeper.read_bytes()


def test_same_size_and_prefix_are_insufficient(recovery):
    _, _, args, book = recovery
    prefix = b"x" * (4 * 1024 * 1024)
    one = book("first.epub", prefix + b"a")
    two = book("second.epub", prefix + b"b")
    preview = invoke(tool.main, args)
    assert "duplicate content groups: 0" in preview.stdout
    assert "MOVED 0 files" in invoke(tool.main, [*args, "--apply"]).stdout
    assert one.exists() and two.exists()


def test_symlinks_are_excluded_and_quarantine_cannot_be_a_symlink(recovery):
    root, _, args, book = recovery
    outside = root.parent / "outside.epub"
    outside.write_bytes(b"identical book")
    keeper = book("ordinary.epub")
    (root / "alias.epub").symlink_to(outside)
    (root / "alias-dir").symlink_to(root.parent, target_is_directory=True)
    assert "duplicate content groups: 0" in invoke(tool.main, args).stdout
    assert "MOVED 0 files" in invoke(tool.main, [*args, "--apply"]).stdout
    assert outside.exists() and keeper.exists()
    quarantine = root / "quarantine"
    (quarantine / ".dedupe-quarantine").unlink()
    quarantine.rmdir()
    quarantine.symlink_to(root.parent, target_is_directory=True)
    result = invoke(tool.main, [*args, "--apply"])
    assert result.returncode == 2 and "--quarantine" in result.stderr


@pytest.mark.parametrize("destination", ["../outside", "/example/outside", ".", "a/b"])
def test_quarantine_stays_below_root(recovery, destination):
    _, _, args, _ = recovery
    args[3] = destination
    result = invoke(tool.main, [*args, "--apply"])
    assert result.returncode == 2 and "--quarantine" in result.stderr


@pytest.mark.parametrize("fault", ["keeper vanished", "source changed", "collision"])
def test_apply_refuses_unsafe_move(recovery, monkeypatch, fault):
    root, _, args, book = recovery
    keeper = book("a.epub")
    extra = book("extra.epub")
    original = tool.move_duplicate
    target = root / "quarantine" / extra.name

    def inject(*args):
        if fault == "keeper vanished":
            keeper.unlink()
        elif fault == "source changed":
            extra.write_bytes(b"different book")
        return original(*args)

    if fault == "collision":
        target.write_bytes(b"occupied")
    monkeypatch.setattr(tool, "move_duplicate", inject)
    result = invoke(tool.main, [*args, "--apply"])
    assert result.returncode == 1 and "MOVED 0 files" in result.stdout
    assert extra.is_file()
    if fault == "collision":
        assert target.read_bytes() == b"occupied"
    else:
        assert not target.exists()


def test_blank_root_is_rejected_before_opening_a_directory(recovery, monkeypatch):
    _, _, args, _ = recovery
    args[1] = ""
    monkeypatch.setattr(os, "open", lambda *a, **k: pytest.fail("unexpected directory open"))
    result = invoke(tool.main, [*args, "--apply"])
    assert result.returncode == 2 and "--root" in result.stderr.splitlines()[-1]


def test_nested_quarantine_cannot_be_a_symlink(recovery):
    root, _, args, book = recovery
    keeper = book("a.epub")
    source = book("legacy/extra.epub")
    outside = root.parent / "elsewhere"
    outside.mkdir()
    (root / "quarantine" / "legacy").symlink_to(outside, target_is_directory=True)
    result = invoke(tool.main, [*args, "--apply"])
    assert result.returncode == 1
    assert keeper.exists() and source.exists() and not list(outside.iterdir())


def test_recovery_refuses_apply_without_atomic_rename(recovery, monkeypatch):
    _, _, args, book = recovery
    keeper = book("a.epub")
    source = book("legacy/extra.epub")
    monkeypatch.setattr(tool, "RENAME_AT", None)
    monkeypatch.setattr(os, "fwalk", lambda *a, **k: pytest.fail("unexpected scan"))
    result = invoke(tool.main, [*args, "--apply"])
    assert result.returncode == 2 and "--apply" in result.stderr.splitlines()[-1]
    assert keeper.exists() and source.exists()


def test_root_level_book_uses_its_parent_volume_range(recovery):
    root, _, args, book = recovery
    top = book("Collection Atlas.epub").relative_to(root)
    nested = book("illustrated/01-08/Atlas.epub").relative_to(root)
    renamed = root.with_name("collection 01-18")
    root.rename(renamed)
    args[1] = str(renamed)
    preview = invoke(tool.main, args)
    assert f"KEEP {top}" in preview.stdout
    assert f"WOULD-MOVE {nested}" in preview.stdout


@pytest.mark.parametrize("encoding", ["utf-8", "ascii"])
def test_apply_escapes_unprintable_paths(recovery, monkeypatch, encoding):
    root, _, args, book = recovery
    keeper = book("a.epub")
    odd = book(os.fsdecode(b"extra-\xff.epub"))
    accented = book("extra-é.epub")
    raw = io.BytesIO()
    prepared = []
    format_report, native = tool.format_report, tool.rename_no_replace

    def track_report(line, stream):
        text = format_report(line, stream)
        if line.startswith("MOVED "):
            prepared.append(text)
        return text

    def verify_prepared(src_fd, dst_fd, name):
        assert prepared[-1] == format_report(f"MOVED {name}", output)
        return native(src_fd, dst_fd, name)

    monkeypatch.setattr(tool, "format_report", track_report)
    monkeypatch.setattr(tool, "rename_no_replace", verify_prepared)
    with io.TextIOWrapper(raw, encoding=encoding, errors="strict", write_through=True) as output:
        with redirect_stdout(output):
            assert tool.main([*args, "--apply"]) == 0
        report = raw.getvalue().decode(encoding)
    assert r"MOVED extra-\udcff.epub" in report
    escaped = r"extra-\xe9.epub" if encoding == "ascii" else "extra-é.epub"
    assert f"MOVED {escaped}" in report
    for extra in (odd, accented):
        assert not extra.exists()
        assert (root / "quarantine" / extra.name).read_bytes() == keeper.read_bytes()


def test_write_failure_for_one_report_line_uses_stderr_and_continues(recovery, capsys):
    _, _, args, book = recovery
    book("a.epub")
    book("extra.epub")
    book("b.epub", b"another book")
    book("second.epub", b"another book")

    class RejectMoveLine(io.StringIO):
        def write(self, text):
            if text.rstrip("\n") == "MOVED extra.epub":
                raise OSError("output unavailable")
            return super().write(text)

    with redirect_stdout(RejectMoveLine()) as output:
        assert tool.main([*args, "--apply"]) == 0

    assert "MOVED extra.epub" in capsys.readouterr().err
    assert "MOVED second.epub" in output.getvalue()


@pytest.mark.parametrize("entry", ["keeper", "source"])
def test_replace_entry_after_comparison_is_refused(recovery, monkeypatch, entry):
    root, _, args, book = recovery
    keeper = book("a.epub")
    source = book("extra.epub")
    replace = keeper if entry == "keeper" else source
    original = tool.same_bytes

    def change_after_compare(first, second):
        equal = original(first, second)
        replacement = book("replacement.txt", b"replacement")
        replacement.replace(replace)
        return equal

    monkeypatch.setattr(tool, "same_bytes", change_after_compare)
    result = invoke(tool.main, [*args, "--apply"])
    assert result.returncode == 1 and "file changed during comparison" in result.stdout
    assert replace.read_bytes() == b"replacement"
    assert keeper.exists() and source.exists() and not (root / "quarantine" / source.name).exists()


def test_second_apply_waits_for_the_first_collection_lock(recovery, monkeypatch):
    _, _, args, book = recovery
    book("a.epub")
    book("extra.epub")
    first_inside, release_first = Event(), Event()
    second_checked = Event()
    contention = []
    actual_flock, actual_run = tool.fcntl.flock, tool.run

    def probe_lock(fd, op):
        if first_inside.is_set():
            try:
                actual_flock(fd, op | tool.fcntl.LOCK_NB)
            except BlockingIOError:
                contention.append(True)
            else:
                contention.append(False)
            second_checked.set()
        actual_flock(fd, op)

    def hold_first(*args):
        if not first_inside.is_set():
            first_inside.set()
            assert release_first.wait(5)
        else:
            second_checked.set()
        return actual_run(*args)

    monkeypatch.setattr(tool.fcntl, "flock", probe_lock)
    monkeypatch.setattr(tool, "run", hold_first)
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(tool.main, [*args, "--apply"])
        try:
            assert first_inside.wait(5)
            second = workers.submit(tool.main, [*args, "--apply"])
            assert second_checked.wait(5)
            assert contention == [True] and not second.done()
        finally:
            release_first.set()
        assert first.result(timeout=5) == second.result(timeout=5) == 0


def test_native_rename_cross_device_never_moves_the_source(recovery, monkeypatch):
    root, _, args, book = recovery
    keeper = book("a.epub")
    source = book("extra.epub")
    native = tool.RENAME_AT
    if native is None or os.stat("/proc").st_dev == root.stat().st_dev:
        pytest.skip("requires Linux renameat2 and a distinct proc filesystem")
    seen = []

    def across_devices(src_fd, old, dst_fd, new, flags):
        # The kernel rejects the two distinct mounts before modifying either directory.
        fd = os.open("/proc", tool.DIRECTORY)
        try:
            result = native(src_fd, old, fd, new, flags)
            seen.append((result, tool.ctypes.get_errno()))
            return result
        finally:
            os.close(fd)

    monkeypatch.setattr(tool, "RENAME_AT", across_devices)
    result = invoke(tool.main, [*args, "--apply"])
    assert seen == [(-1, errno.EXDEV)]
    assert result.returncode == 1 and os.strerror(errno.EXDEV) in result.stdout
    assert keeper.exists() and source.exists() and not (root / "quarantine" / source.name).exists()


def test_apply_marks_quarantine_and_later_run_skips_it(recovery):
    root, _, args, book = recovery
    keeper = book("a.epub")
    book("spare.epub")
    old = root / "quarantine"
    assert invoke(tool.main, args).returncode == 0
    marker = old / ".dedupe-quarantine"
    assert not marker.exists() and invoke(tool.main, [*args, "--apply"]).returncode == 0
    assert marker.is_file()
    nested = root / "archive" / "old"
    nested.parent.mkdir()
    old.rename(nested)
    keeper.rename(root / "much-longer-library-copy.epub")
    (root / "next").mkdir()
    args[3] = "next"
    result = invoke(tool.main, [*args, "--apply"])
    assert result.returncode == 0 and "MOVED 0 files" in result.stdout
    assert (nested / "spare.epub").exists() and (root / "much-longer-library-copy.epub").exists()


@pytest.mark.parametrize("apply", [False, True])
def test_linked_files_are_reported_without_counting_a_move(recovery, apply):
    root, _, args, book = recovery
    keeper = book("a.epub")
    source = root / "extra.epub"
    source.hardlink_to(keeper)
    result = invoke(tool.main, [*args, "--apply"] if apply else args)
    assert result.returncode == 0 and "LINK extra.epub" in result.stdout
    assert "0 files (0 bytes)" in result.stdout
    assert source.samefile(keeper)


@pytest.mark.parametrize("source_relative", ["alias/a.epub", "alias/nested/b.epub"])
def test_bind_alias_of_keeper_folder_is_refused(recovery, monkeypatch, source_relative):
    root, _, args, book = recovery
    keeper = book("illustrated/a.epub")
    source = book(source_relative)
    if "nested" in source_relative:
        book("illustrated/nested/b.epub")
    original = tool.directory

    @contextmanager
    def open_alias(parent, parts, *, create=False):
        if parts and parts[0] == "alias" and os.fstat(parent).st_ino == root.stat().st_ino:
            parts = ("illustrated", *parts[1:])
        with original(parent, parts, create=create) as fd:
            yield fd

    monkeypatch.setattr(tool, "directory", open_alias)
    result = invoke(tool.main, [*args, "--apply"])
    assert result.returncode == 0 and f"LINK {source_relative}" in result.stdout
    assert keeper.exists() and source.exists() and not (root / "quarantine" / source_relative).exists()


def test_invalid_quarantine_marker_blocks_apply(recovery):
    root, _, args, book = recovery
    keeper = book("a.epub")
    source = book("extra.epub")
    marker = root / "quarantine" / ".dedupe-quarantine"
    marker.symlink_to(keeper)
    result = invoke(tool.main, [*args, "--apply"])
    assert result.returncode == 2 and "--quarantine" in result.stderr
    assert marker.is_symlink() and source.exists()
