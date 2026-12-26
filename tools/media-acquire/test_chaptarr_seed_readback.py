"""Request-level abort and cleanup checks after a seed write."""

import json
from urllib.parse import quote

import pytest

from seed_import_test_support import (
    AUTHOR, KEY, LANGUAGE_TAG, ROW, TITLE, another, candidate, catalogue, seed_cli,
)


@pytest.mark.parametrize("problem", ["stray", "searchForNewBook", "searchForMissingBooks", "missing"])
def test_book_readback_stops_before_next_author(seed_cli, problem):
    """An unsafe read-back stops the run and retains the new author for rollback."""
    service, run, seed, backup, *_ = seed_cli
    another(service, seed)
    service.new_catalogues[AUTHOR].append(catalogue("Saffron Dynamo", "work-dynamo", 8625))

    def unsafe(fixture):
        rows = next(iter(fixture.books.values()))
        if problem == "stray":
            rows[1]["monitored"] = True
        elif problem == "missing":
            rows.pop(0)
        else:
            rows[0]["addOptions"] = {problem: True}

    service.after_monitor = unsafe
    result = run("apply", "--max-new-authors", "2", confirmed=True)
    assert result.returncode == 3, result.stdout
    expected = {"stray": "1 other row(s) of the author monitored", "missing": "book missing on read-back"}
    assert expected.get(problem, "search flags on") in result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]
    assert service.writes[0][2]["authorName"] == AUTHOR
    assert service.writes[1][2] == {"bookIds": [8301], "monitored": True}
    assert json.loads(backup.read_text())[0] == {
        "row": ROW, "title": TITLE, "author": AUTHOR,
        "authorId": next(iter(service.authors)), "authorCreated": True,
    }


def test_author_fallback_catalogue_tie_stops_before_next_post(seed_cli):
    """Two catalogue candidates after an author-fallback add halt the run."""
    service, run, seed, *_ = seed_cli
    service.lookups.clear()
    service.author_lookups[AUTHOR] = [candidate()["author"]]
    service.new_catalogues[AUTHOR].append(catalogue(TITLE, "work-glazed-dial", 8682))
    another(service, seed)
    result = run("apply", "--max-new-authors", "2", confirmed=True)
    assert "via=author" in result.stdout
    assert f"PENDING-AMBIGUOUS {ROW} n=2" in result.stdout
    assert result.returncode == 3, result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [("POST", "author")]


def test_book_monitor_failure_never_unmonitors_an_existing_author(seed_cli):
    """A failed monitor request on a pre-existing author cannot modify that author."""
    service, run, *_ = seed_cli
    service.add_author(ebookMonitored=True)
    service.reject_monitor = "Fixture declined the update"
    result = run("apply", confirmed=True)
    assert result.returncode == 4, result.stdout
    assert service.writes == [("PUT", "book/monitor", {"bookIds": [8301], "monitored": True})]
    assert next(iter(service.authors.values()))["ebookMonitored"]


def test_batch_readback_halts_when_a_stray_row_appears_during_settle(seed_cli, monkeypatch):
    """The post-settle check catches monitoring that was absent at immediate read-back."""
    service, run, _, _, state, metrics = seed_cli
    service.new_catalogues[AUTHOR].append(catalogue("A Twill Pinwheel", "work-pinwheel", 8606))
    respond = service.response
    reads = 0

    def late_stray(method, route, query, payload):
        nonlocal reads
        if method == "GET" and route == "book" and any(r == "book/monitor" for _, r, _ in service.writes):
            reads += 1
            if reads == 2:
                next(iter(service.books.values()))[1]["monitored"] = True
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", late_stray)
    result = run("apply", confirmed=True, batch=True)
    assert result.returncode == 3, result.stdout
    assert json.loads(state.read_text())["halt_reason"] == "stray monitored rows after settle"
    assert json.loads(metrics.read_text())["verify_failed"] == 1
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]


@pytest.mark.parametrize("batch", [False, True])
def test_missing_tag_after_repair_stops_and_unmonitors_author(seed_cli, monkeypatch, batch):
    """Even a successful tag PUT must be verified before touching the book."""
    service, run, seed, _, state, _ = seed_cli
    seed.write_text(seed.read_text().replace("\tfr\n", "\tde\n"))
    another(service, seed)
    service.drop_tag = service.flip_author = True
    respond = service.response
    tag = service.tags[0]["id"]

    def discard(method, route, query, payload):
        status, body = respond(method, route, query, payload)
        if method == "PUT" and route.startswith("author/") and tag in payload.get("ebookTags", []):
            service.authors[int(route.split("/")[1])] = dict(payload, ebookTags=[])
        return status, body

    monkeypatch.setattr(service, "response", discard)
    result = run("apply", "--language-tag-label", LANGUAGE_TAG, "--max-new-authors", "2",
                 confirmed=True, batch=batch)
    assert result.returncode == 3, result.stdout
    assert "language tag missing on ebookTags" in result.stdout
    aid = next(iter(service.authors))
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", f"author/{aid}"), ("PUT", f"author/{aid}"),
    ]
    assert service.writes[1][2]["ebookTags"] == [tag]
    assert service.writes[2][2]["ebookMonitored"] is False
    assert all(query == {"moveFiles": ["false"]} for method, _, query, _ in service.requests if method == "PUT")
    if batch:
        assert json.loads(state.read_text())["halt_reason"] == "verify failed"


@pytest.mark.parametrize("drop_tag", [False, True])
def test_pending_work_preserves_tag_and_only_repairs_if_needed(seed_cli, drop_tag):
    """The tag is verified even when a normal book-path author fallback will pend."""
    service, run, seed, *_ = seed_cli
    service.lookups.clear()
    service.author_lookups[AUTHOR] = [{"authorName": AUTHOR, "foreignAuthorId": "person-kite"}]
    service.new_catalogues[AUTHOR] = [catalogue("The Twisted Magpie", "work-magpie", 8129)]
    service.drop_tag = drop_tag
    seed.write_text(seed.read_text().replace("\tfr\n", "\tde\n"))
    result = run("apply", "--language-tag-label", LANGUAGE_TAG, confirmed=True)
    assert result.returncode == 0, result.stdout
    assert f"SKIP {ROW} target-not-in-catalogue" in result.stdout
    tag = service.tags[0]["id"]
    aid = next(iter(service.authors))
    expected = [("POST", "author")]
    if drop_tag:
        expected.append(("PUT", f"author/{aid}"))
        assert result.stdout.index("DETAG-PUT") < result.stdout.index(f"SKIP {ROW}")
        assert service.writes[1][2]["ebookTags"] == [tag]
    assert [(method, route) for method, route, _ in service.writes] == expected
    assert service.writes[0][2]["ebookTags"] == [tag]


def test_catalogue_title_is_redacted_in_output(seed_cli):
    """Response fields bypass the HTTP error formatter and still need redaction."""
    service, run, *_ = seed_cli
    service.new_catalogues[AUTHOR] = [catalogue(f"Ledger {KEY}", "work-secret", 8093)]
    result = run("apply", confirmed=True)
    assert result.returncode == 3, result.stdout
    assert "Ledger <redacted>" in result.stdout and KEY not in result.stdout + result.stderr
    assert [(method, route) for method, route, _ in service.writes] == [("POST", "author")]


def test_batch_uncaught_error_redacts_persisted_halt_and_prints_progress_once(seed_cli, monkeypatch):
    """An exception outside HTTP formatting reaches batch persistence only after redaction."""
    service, run, _, _, state, metrics = seed_cli
    respond = service.response

    def corrupt_readback(method, route, query, payload):
        if method == "GET" and route == "book" and any(r == "book/monitor" for _, r, _ in service.writes):
            raise RuntimeError(f"Fixture readback broke at {KEY} {quote(KEY, safe='')}")
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", corrupt_readback)
    result = run("apply", confirmed=True, batch=True)
    assert result.returncode == 4, result.stdout
    assert sum(line.startswith("PROGRESS ") for line in result.stdout.splitlines()) == 1
    assert "<redacted>" in json.loads(state.read_text())["halt_reason"]
    for output in (result.stdout, result.stderr, state.read_text(), metrics.read_text()):
        assert KEY not in output and quote(KEY, safe="") not in output
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]
