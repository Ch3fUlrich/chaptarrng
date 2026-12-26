"""Optional side-by-side replay against operator-supplied legacy source files."""

import ast
import importlib.util
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

import pytest

import abr_add_kids
from abr_kids_series import belongs
import dedupe_books_by_content
from chaptarr_test_http import invoke
from test_abr_add_kids import acquisition, book, install_responses, Reply
from test_dedupe_books_by_content import recovery
from test_abr_kids_series import MEMBERSHIP_CASES


def legacy_source(filename):
    """Use a supplied source tree only when explicitly selected for offline replay."""
    root = os.getenv("MEDIA_ACQUIRE_LEGACY_DIR")
    if not root:
        pytest.skip("set MEDIA_ACQUIRE_LEGACY_DIR for side-by-side legacy replay")
    path = Path(root) / filename
    assert path.is_file(), f"legacy tool not found: {filename}"
    return path


def load_abr():
    """Import the operator's legacy entry point without executing its CLI."""
    source = legacy_source("abr_add_kids.py")
    spec = importlib.util.spec_from_file_location("legacy_abr_seed", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def configure_abr(old, args, monkeypatch):
    """Inject synthetic source and paths before running the old CLI."""
    monkeypatch.setattr(old, "ABR_ROOT", args[1])
    monkeypatch.setattr(old, "ABR_API", "synthetic-bearer")
    if "--library" in args:
        lib = args[args.index("--library") + 1]
        monkeypatch.setattr(old, "ABS_LIBS", {"en": [lib]})
    keep = {"--seed", "--lang", "--region", "--pages", "--limit", "--per-series", "--sleep",
            "--added-log", "--abr-log", "--kids-titles"}
    options = dict(zip(args[::2], args[1::2]))
    forwarded = [part for key, value in options.items() if key in keep for part in (key, value)]
    return forwarded


@pytest.mark.parametrize("apply,retry", [(False, None), (True, 409), (True, 201)])
def test_legacy_and_public_abrs_have_same_trace(acquisition, monkeypatch, apply, retry):
    old = load_abr()
    args, log, _ = acquisition

    def statuses():
        return {"write-one": [409], "write-two": [500, retry], "write-three": [403]} if apply else None

    legacy_args = configure_abr(old, args, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["legacy", *legacy_args, *([] if apply else ["--dry-run"])])
    old_trace = install_responses(monkeypatch, statuses=statuses())
    before = invoke(lambda _: old.main(), [])
    assert before.returncode is None
    data = log.read_bytes()
    log.unlink()
    new_trace = install_responses(monkeypatch, statuses=statuses())
    after = invoke(abr_add_kids.main, [*args, *(["--apply"] if apply else [])])
    assert after.returncode == 0
    assert old_trace == new_trace and before.stdout == after.stdout
    if apply:
        assert data == log.read_bytes()
    else:
        assert data == b"" and not log.exists()


@pytest.mark.parametrize("series,title,subtitle,lang,author,extra,expected", MEMBERSHIP_CASES)
def test_audible_membership_refusals_match_legacy(series, title, subtitle, lang, author, extra, expected):
    old = load_abr()
    row = {**book("aa", title, subtitle), **extra}
    assert old.belongs(series, row, lang, author) == belongs(
        series, row, lang, author, min_runtime=5
    ) == expected


def test_log_rebuild_and_routing_match_legacy(acquisition, monkeypatch):
    old = load_abr()
    args, log, seed = acquisition
    args = args[:args.index("--library")] + ["--lang", "en", "--abr-log", str(log)]
    calls = []

    def respond(request, timeout):
        calls.append((request.get_method(), urlsplit(request.full_url).path, timeout))
        return Reply([
            {"book": book("aa", "Lantern Drift")},
            {"book": book("bb", "Lantern Rift", "Copper Cometscape")},
            {"book": book("cc", "Nickel Dust", authors=["Mina Sedge"])},
            {"book": book("dd", "Quartz Riddle", "Velvet Rockets")},
        ])

    monkeypatch.setattr("urllib.request.urlopen", respond)
    legacy_args = configure_abr(old, args, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["legacy", *legacy_args])
    before = invoke(lambda _: old.main(), [])
    data = log.read_bytes()
    log.unlink()
    after = invoke(abr_add_kids.main, [*args, "--apply"])
    assert calls == [("GET", "/api/requests", 120)] * 2
    assert "wrote 2 rows" in before.stdout and "wrote 2 rows" in after.stdout
    assert data == log.read_bytes()
    for options in (["--kids-titles", str(log)], ["--kids-regex"], ["--kids-authors"]):
        flags = ["--seed", str(seed), *options]
        monkeypatch.setattr(sys, "argv", ["legacy", *flags])
        assert invoke(lambda _: old.main(), []).stdout == invoke(abr_add_kids.main, flags).stdout


def test_recovery_keeps_legacy_ranking_and_moves_legacy_drop_set(recovery, monkeypatch):
    legacy = legacy_source("dedupe_books_by_content.py")
    root, _, args, book_file = recovery
    keep = book_file("illustrated/de/01-09/Atlas Deutsch.cbz")
    drops = {book_file("illustrated/en/01-99/Atlas Deutsch.cbz"),
             book_file("legacy/de/01-09/Atlas Deutsch.cbz"),
             book_file("illustrated/de/01-02/Atlas Deutsch.cbz")}
    book_file("arrivals/pending.cbz")
    # Replace only deployment constants. Capture its deletion intent in memory.
    replacements = {"ROOT": str(root), "SKIP": {"arrivals", "quarantine"}, "MIN": 2}
    source = ast.parse(legacy.read_text(encoding="utf-8"))
    for item in source.body:
        if isinstance(item, ast.Assign) and isinstance(item.targets[0], ast.Name):
            name = item.targets[0].id
            if name in replacements:
                item.value = ast.parse(repr(replacements[name]), mode="eval").body
    canonical = next(item for item in source.body
                     if isinstance(item, ast.FunctionDef) and item.name == "canonical")
    directories = next(item for item in ast.walk(canonical) if isinstance(item, ast.Tuple))
    directories.elts = [ast.Constant("illustrated")]
    intent = set()
    monkeypatch.setattr(sys, "argv", ["legacy", "--apply"])
    with monkeypatch.context() as patch:
        patch.setattr(os, "remove", lambda path: intent.add(Path(path)))
        invoke(lambda _: exec(compile(ast.fix_missing_locations(source), "<legacy>", "exec"), {}), [])
    assert intent == drops
    result = invoke(dedupe_books_by_content.main, [*args, "--apply"])
    assert result.returncode == 0 and keep.exists()
    assert {root / path.relative_to(root / "quarantine")
            for path in (root / "quarantine").rglob("*.cbz")} == intent
