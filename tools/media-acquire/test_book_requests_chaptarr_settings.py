"""Public handoff configuration and dry-run mutation guards."""
import json
import os
import sqlite3
import urllib.request

import pytest

import book_requests_ledger as ledger
from book_requests_chaptarr_test_support import (
    API_KEY, AUDIO_ROOT, EBOOK_ROOT, NOW, add_request, env, events_of, fake, hit, mutations, run, term,
)
from chaptarr_test_http import invoke


@pytest.mark.parametrize("missing", ["CHAPTARR_URL", "CHAPTARR_API", "BOOK_REQUESTS_DB"])
def test_missing_settings_exit_2(tmp_path, monkeypatch, missing):
    from book_requests_chaptarr import main

    for name in ("CHAPTARR_URL", "CHAPTARR_API", "BOOK_REQUESTS_DB", "APPS_ROOT"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"CHAPTARR_URL": "http://example.test", "CHAPTARR_API": API_KEY,
                        "BOOK_REQUESTS_DB": str(tmp_path / "ledger.db")}.items():
        if name != missing:
            monkeypatch.setenv(name, value)
    result = invoke(main, [])
    assert result.returncode == 2, result.stderr
    assert missing in result.stderr
    assert API_KEY not in result.stderr


@pytest.mark.parametrize(("media", "root"), [("ebook", EBOOK_ROOT), ("audiobook", AUDIO_ROOT)])
@pytest.mark.parametrize("setting", ["root_folder", "quality_profile", "metadata_profile"])
def test_environment_settings_include_lane_pins(monkeypatch, fake, env, media, root, setting):
    from book_requests_chaptarr import main

    title, author = "Amber Spindle", "Mira Tern"
    add_request(env, "shelfmark:req:fixture-settings", title, author, media=media)
    state = fake({term(title, author): [hit(title, author, 1)]})
    pin = {
        "root_folder": "/fixture/selected",
        "quality_profile": "Fixture Quality",
        "metadata_profile": "Fixture Metadata",
    }[setting]
    if setting == "root_folder":
        state.roots = [{"id": 61, "path": root, "mediaType": media},
                       {"id": 62, "path": pin, "mediaType": media}]
    else:
        profiles = [{"id": 61, "name": "Fixture Alternate", "profileType": media},
                    {"id": 62, "name": pin, "profileType": media}]
        if setting == "quality_profile":
            state.qprofs = profiles
        else:
            state.mprofs = profiles
    monkeypatch.setenv("CHAPTARR_URL", state.url)
    monkeypatch.setenv("CHAPTARR_API", API_KEY)
    monkeypatch.setenv("BOOK_REQUESTS_DB", os.fspath(env["db"]))
    monkeypatch.setenv(f"CHAPTARR_{media}_{setting}".upper(), pin)
    p = invoke(main, ["--now", NOW])
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(line.startswith(f"CTX media={media} ") and pin in line
               for line in p.stdout.splitlines())
    assert mutations(state) == []


@pytest.mark.parametrize("apply", [False, True])
@pytest.mark.parametrize("path_source", ["--db", "BOOK_REQUESTS_DB"])
def test_missing_ledger_exits_before_any_request(
    fake, env, tmp_path, monkeypatch, path_source, apply,
):
    state = fake({})
    db = tmp_path / "new" / "ledger.db"
    if path_source == "BOOK_REQUESTS_DB":
        monkeypatch.setenv(path_source, str(db))
    args = ["--db", str(db)] if path_source == "--db" else []
    if apply:
        args.append("--apply")

    from book_requests_chaptarr import main

    p = invoke(main, ["--keys-file", env["keys"], "--url", state.url, *args])
    assert p.returncode == 2, p.stdout + p.stderr
    assert "ledger file does not exist" in p.stderr.lower()
    assert not db.parent.exists()
    assert state.log == []


@pytest.mark.parametrize("apply", [False, True])
@pytest.mark.parametrize("kind", ["empty", "unrelated", "corrupt", "directory"])
def test_invalid_ledger_exits_without_requests_or_file_changes(fake, env, apply, kind):
    state = fake({})
    db = env["db"]
    if kind == "unrelated":
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE events (id INTEGER PRIMARY KEY)")
        conn.close()
    elif kind == "directory":
        db.mkdir()
    else:
        db.write_bytes(b"invalid database" if kind == "corrupt" else b"")
    files = set(db.parent.iterdir())
    before = db.read_bytes() if db.is_file() else None

    p, _ = run(state, env, *(["--apply"] if apply else []))

    assert p.returncode == 2, p.stdout + p.stderr
    assert "request ledger" in p.stderr.lower()
    assert "unusable" in p.stderr.lower()
    assert state.log == []
    assert set(db.parent.iterdir()) == files
    if before is not None:
        assert db.read_bytes() == before


def test_apply_refuses_a_write_protected_ledger_before_any_request(fake, env, monkeypatch):
    add_request(env, "shelfmark:req:fixture-protected", "Amber Spindle", "Mira Tern")
    state = fake({})
    monkeypatch.setattr("os.access", lambda path, mode: False)
    p, _ = run(state, env, "--apply")
    assert p.returncode == 2, p.stdout + p.stderr
    assert "write-protected" in p.stderr
    assert state.log == []


@pytest.mark.parametrize("apply", [False, True])
def test_invalid_alias_table_exits_before_any_request(fake, env, tmp_path, monkeypatch, apply):
    title, author = "Amber Spindle", "Mira Tern"
    key = "shelfmark:req:fixture-alias"
    add_request(env, key, title, author)
    before = events_of(env, key)
    state = fake({term(title, author): [hit(title, author, 1)]})
    state.build_catalogue = False
    alias_file = tmp_path / "aliases.json"
    alias_file.write_text("{", encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(alias_file))

    p, _ = run(state, env, *(["--apply"] if apply else []))

    assert state.log == []
    assert events_of(env, key) == before
    assert p.returncode == 2, p.stdout + p.stderr
    assert "Title alias table is unusable" in p.stderr


def test_apply_keeps_validated_aliases_if_file_changes(fake, env, tmp_path, monkeypatch):
    title, author = "Amber Spindle", "Mira Tern"
    key = "shelfmark:req:fixture-alias"
    add_request(env, key, title, author)
    state = fake({term(title, author): [hit(title, author, 1)]})
    state.build_catalogue = False
    alias_file = tmp_path / "aliases.json"
    alias_file.write_text('{"aliases": []}', encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(alias_file))

    open_request = urllib.request.urlopen

    def replace_alias_file(request, timeout=None):
        if request.get_method() == "POST" and request.full_url.endswith("/author"):
            alias_file.write_text("{", encoding="utf-8")
        return open_request(request, timeout=timeout)

    monkeypatch.setattr(urllib.request, "urlopen", replace_alias_file)

    p, lines = run(state, env, "--apply")

    assert p.returncode == 0, p.stdout + p.stderr
    assert json.loads(lines[-1])["pending"] == 1
    assert "added; book pending catalogue" in events_of(env, key)[-1]["note"]


@pytest.mark.parametrize("action", ["create-author", "add-book", "monitor-search",
                                   "prune", "refresh", "no-source", "park"])
def test_dry_run_never_executes_planned_actions(fake, env, action):
    title, author = "Amber Spindle", "Mira Tern"
    key = "shelfmark:req:fixture-dry"
    add_request(env, key, title, author)
    match = hit(title, author, 1, "a1")
    state = fake({term(title, author): [match]})
    if action not in ("create-author", "no-source", "park"):
        state.authors = [{"id": 40, "authorName": author, "foreignAuthorId": "a1",
                          "ebookRootFolderPath": EBOOK_ROOT}]
    if action in ("monitor-search", "prune"):
        state.books = [{"id": 41, "title": title, "foreignBookId": 1,
                        "authorId": 40, "mediaType": "ebook", "monitored": False},
                       {"id": 42, "title": "Quartz Hinge", "foreignBookId": 2,
                        "authorId": 40, "mediaType": "ebook", "monitored": True}]
    if action == "refresh":
        state.fail = {"POST /api/v1/book": 400}
    if action in ("no-source", "park"):
        state.lookups = {}
    if action in ("prune", "park"):
        conn = ledger.connect(env["db"])
        if action == "prune":
            ledger.record(conn, key, "requested", "bridge", ts=NOW,
                          note="chaptarr author=40 added; book pending catalogue")
        else:
            ledger.record(conn, key, "no_source", "bridge", ts="2026-10-10T09:00:00Z",
                          payload={"handoff": {"tries": 7}})
        conn.close()
    before = events_of(env, key)
    original = env["db"].read_bytes()
    p, lines = run(state, env)
    assert p.returncode == 0, p.stdout + p.stderr
    assert mutations(state) == []
    assert env["db"].read_bytes() == original
    assert events_of(env, key) == before
    if action in ("no-source", "park"):
        assert any(line.startswith("PARK " if action == "park" else "NO-SOURCE ") for line in lines)
    else:
        assert json.loads(lines[-1])["planned"] == 1


def test_dry_run_reads_committed_rows_in_the_active_wal(fake, env):
    title, author = "Amber Spindle", "Mira Tern"
    state = fake({term(title, author): [hit(title, author, 1)]})
    conn = ledger.connect(env["db"])
    try:
        conn.execute("PRAGMA wal_autocheckpoint=0")
        ledger.record(conn, "shelfmark:req:fixture-wal", "requested", "bridge", title=title,
                      author=author, media="ebook", ts=NOW)
        wal = env["db"].with_name(env["db"].name + "-wal")
        before = wal.read_bytes()
        p, lines = run(state, env)
        assert p.returncode == 0, p.stdout + p.stderr
        assert json.loads(lines[-1])["planned"] == 1
        assert wal.read_bytes() == before
        assert mutations(state) == []
    finally:
        conn.close()


def test_dry_run_reads_old_schema_without_repairing_disk(fake, env):
    title, author = "Amber Spindle", "Mira Tern"
    state = fake({term(title, author): [hit(title, author, 1)]})
    add_request(env, "shelfmark:req:fixture-old", title, author)
    conn = ledger.connect(env["db"])
    try:
        conn.execute("DROP VIEW current")
        conn.commit()
    finally:
        conn.close()
    original = env["db"].read_bytes()
    files = set(env["db"].parent.iterdir())
    p, lines = run(state, env)
    assert p.returncode == 0, p.stdout + p.stderr
    assert json.loads(lines[-1])["planned"] == 1
    assert env["db"].read_bytes() == original
    assert set(env["db"].parent.iterdir()) == files
    assert mutations(state) == []


def test_catalogue_tiebreak_diagnostic_redacts_the_key(fake, env):
    title, author = f"Amber Spindle {API_KEY}", "Mira Tern"
    state = fake({term(title, author): [hit(title, author, 1, "a1")]})
    state.authors = [{"id": 40, "authorName": author, "foreignAuthorId": "a1",
                      "ebookRootFolderPath": EBOOK_ROOT}]
    state.books = [{"id": bid, "title": title, "foreignBookId": bid, "authorId": 40,
                    "mediaType": "ebook", "ratings": {"votes": votes}}
                   for bid, votes in ((41, 500), (42, 100))]
    add_request(env, "shelfmark:req:fixture-tiebreak", title, author)
    p, lines = run(state, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    assert json.loads(lines[-1])["applied"] == 1
    assert "TIEBREAK" in p.stdout
    assert API_KEY not in p.stdout + p.stderr


def test_apply_monitors_catalogue_match_from_request_alias(fake, env, tmp_path, monkeypatch):
    title, author = "Amber Spindle", "Mira Tern"
    lookup_title, catalogue_title = f"{title}: Roman", "The Amber Bobbin"
    key = "shelfmark:req:fixture-alias"
    add_request(env, key, title, author)
    state = fake({term(title, author): [hit(lookup_title, author, 1, "a1")]},
                 authors=[{"id": 40, "authorName": author, "foreignAuthorId": "a1",
                           "ebookRootFolderPath": EBOOK_ROOT}],
                 books=[{"id": 41, "title": catalogue_title, "foreignBookId": 2,
                         "authorId": 40, "mediaType": "ebook", "monitored": False}])
    alias_file = tmp_path / "aliases.json"
    alias_file.write_text(json.dumps({"aliases": [
        {"row": key, "seed": title, "catalogue": catalogue_title, "foreignBookId": "2"},
    ]}), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(alias_file))

    p, lines = run(state, env, "--apply")

    assert p.returncode == 0, p.stdout + p.stderr
    assert json.loads(lines[-1])["applied"] == 1
    assert "TITLE-ALIAS" in p.stdout
    assert mutations(state) == [("PUT", "/api/v1/book/monitor"), ("POST", "/api/v1/command")]
    assert "book=41" in events_of(env, key)[-1]["note"]


def test_apply_stops_when_accepted_author_is_not_visible(fake, env):
    title, author = "Amber Spindle", "Mira Tern"
    key = "shelfmark:req:fixture-parked"
    add_request(env, key, title, author)
    before = events_of(env, key)
    state = fake({term(title, author): [hit(title, author, 1)]})
    state.author_post_parked = True

    p, lines = run(state, env, "--apply")

    assert p.returncode == 0, p.stdout + p.stderr
    assert "author add parked (202), not visible yet" in p.stdout
    assert json.loads(lines[-1])["stayed"] == 1
    assert events_of(env, key) == before
    assert state.log[-1][:2] == ("GET", "/api/v1/author")
    assert mutations(state) == [("POST", "/api/v1/author")]


def test_apply_keeps_joined_catalogue_title_pending(fake, env):
    title, author = "Flußfarn und Zinngrund", "Mira Tern"
    key = "shelfmark:req:fixture-joined-title"
    add_request(env, key, title, author)
    state = fake({term(title, author): [hit(title, author, 1)]})

    p, lines = run(state, env, "--apply")

    assert p.returncode == 0, p.stdout + p.stderr
    assert json.loads(lines[-1])["pending"] == 1
    assert mutations(state) == [("POST", "/api/v1/author")]
    assert "added; book pending catalogue" in events_of(env, key)[-1]["note"]
