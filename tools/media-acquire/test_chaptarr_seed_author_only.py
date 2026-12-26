"""Write request and catalogue guards for author-only batches."""

import json

import pytest

from seed_import_test_support import AUTHOR, SECOND_AUTHOR, TITLE, another, candidate, catalogue, seed_cli


def author_only(service, seed):
    """Prepare two author-only additions to expose accidental continuation."""
    another(service, seed)
    service.lookups.clear()
    service.author_lookups.update({
        AUTHOR: [{"authorName": AUTHOR, "foreignAuthorId": "author-quartz-weir"}],
        SECOND_AUTHOR: [{"authorName": SECOND_AUTHOR, "foreignAuthorId": "author-fir-basin"}],
    })


def post_names(service):
    """Return the author names in actual create requests."""
    return [payload["authorName"] for method, route, payload in service.writes
            if (method, route) == ("POST", "author")]


def test_author_only_saves_backup_before_any_post(seed_cli, monkeypatch):
    """The first POST sees the complete author-only backup on disk."""
    service, run, seed, backup, *_ = seed_cli
    author_only(service, seed)
    respond = service.response
    inspected = []

    def inspect(method, route, query, payload):
        if method == "POST" and not inspected:
            inspected.extend(json.loads(backup.read_text()))
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", inspect)
    result = run("apply", "--author-lookup", confirmed=True, batch=True)
    assert result.returncode == 0, result.stdout
    assert inspected == [
        {"row": "au-nerissa-vell", "author": AUTHOR},
        {"row": "au-elowen-skarn", "author": SECOND_AUTHOR},
    ]
    assert post_names(service) == [AUTHOR, SECOND_AUTHOR]
    assert len(service.writes) == 2
    assert all(record["authorCreated"] for record in json.loads(backup.read_text()))


@pytest.mark.parametrize(("flag", "limit", "expected"), [
    ("--max-catalogue-rows", "1", [AUTHOR]),
    ("--max-total-catalogue-rows", "2", [AUTHOR, SECOND_AUTHOR]),
])
def test_author_only_catalogue_caps_stop_next_post(seed_cli, flag, limit, expected):
    """Each cap halts independently before the next author can be created."""
    service, run, seed, _, state, _ = seed_cli
    author_only(service, seed)
    with seed.open("a", encoding="utf-8") as file:
        file.write("eb-press\tA Copper Letterpress\tWilla Orpin\tebook\tnl\n")
    service.author_lookups["Willa Orpin"] = [
        {"authorName": "Willa Orpin", "foreignAuthorId": "author-letterpress"},
    ]
    service.new_catalogues["Willa Orpin"] = [catalogue("A Copper Letterpress", "work-press", 8621)]
    service.new_catalogues[AUTHOR].append(catalogue("A Cedar Hourglass", "work-cedar", 8603))
    result = run("apply", "--author-lookup", flag, limit, confirmed=True, batch=True)
    assert "STOP catalogue cap exceeded" in result.stdout
    assert result.returncode == 3 and json.loads(state.read_text())["halted"]
    assert post_names(service) == expected
    assert len(service.writes) == len(expected)


@pytest.mark.parametrize("problem", ["monitored", "searchForNewBook", "searchForMissingBooks"])
def test_author_only_bad_readback_stops_and_unmonitors_creation(seed_cli, problem):
    """An unsafe catalogue stops POSTs and preserves the new author for rollback."""
    service, run, seed, backup, state, metrics = seed_cli
    author_only(service, seed)
    service.flip_author = True
    row = service.new_catalogues[AUTHOR][0]
    if problem == "monitored":
        row["monitored"] = True
    else:
        row["addOptions"] = {problem: True}
    result = run("apply", "--author-lookup", confirmed=True, batch=True)
    assert result.returncode == 3, result.stdout
    assert "VERIFY-FAILED" in result.stdout
    assert ("1 row(s) monitored" if problem == "monitored" else "search flags on") in result.stdout
    assert post_names(service) == [AUTHOR]
    assert len(service.writes) == 2
    method, route, payload = service.writes[1]
    assert (method, route) == ("PUT", f"author/{next(iter(service.authors))}")
    assert payload["monitored"] is payload["ebookMonitored"] is False
    assert json.loads(state.read_text())["halted"]
    assert json.loads(metrics.read_text())["verify_failed"] == 1
    assert json.loads(backup.read_text())[0] == {
        "row": "au-nerissa-vell", "author": AUTHOR,
        "authorId": next(iter(service.authors)), "authorCreated": True,
    }


def test_author_only_still_creates_author_after_relaxed_book_hit(seed_cli, monkeypatch):
    """A relaxed book hit leaves the author eligible for the author-only POST."""
    service, run, *_ = seed_cli
    hit = candidate(TITLE.removeprefix("The "))
    service.author_lookups[AUTHOR] = [hit["author"]]
    respond = service.response

    def lookup_variant(method, route, query, payload):
        if route == "book/lookup" and query == {"term": [f"{TITLE} {AUTHOR}"]}:
            return 200, [hit]
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", lookup_variant)
    result = run("apply", "--author-lookup", confirmed=True, batch=True)
    assert result.returncode == 0, result.stdout
    assert post_names(service) == [AUTHOR]


def test_author_only_pending_response_skips_and_continues(seed_cli):
    """A parked author is neither retried nor treated as a failed verification."""
    service, run, seed, _, state, metrics = seed_cli
    author_only(service, seed)
    service.pending.add(AUTHOR)
    result = run("apply", "--author-lookup", confirmed=True, batch=True)
    assert result.returncode == 0, result.stdout
    assert "SKIP au-nerissa-vell pending-author" in result.stdout
    assert post_names(service) == [AUTHOR, SECOND_AUTHOR]
    assert len(service.writes) == 2
    assert json.loads(state.read_text())["halted"] is False
    record = json.loads(metrics.read_text())
    assert record["authors_added"] == record["pending"] == 1
    assert record["skipped"] == ["au-nerissa-vell"]
