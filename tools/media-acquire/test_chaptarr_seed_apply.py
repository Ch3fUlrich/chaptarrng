"""Confirmed writes and stop conditions for the seed importer."""

import json
import stat
from urllib.parse import quote

import pytest

from seed_import_test_support import (
    AUTHOR, FOREIGN, KEY, LANGUAGE_TAG, ROW, SECOND_AUTHOR, SECOND_ID, TITLE,
    another, candidate, catalogue, seed_cli, summary,
)


@pytest.mark.parametrize(("options", "message"), [
    (("--yes",), "--backup"),
    (("--yes", "--backup", "unused.json", "--author-batch", "2"), "--state"),
    (("--yes", "--backup", "unused.json", "--author-batch", "2", "--state", "unused.json"),
     "--data-path"),
])
def test_confirmation_requires_backup_and_batch_paths(seed_cli, options, message):
    """Reject missing write prerequisites before any API calls."""
    service, run, *_ = seed_cli
    result = run("apply", *options)
    assert result.returncode == 2 and message in result.stderr.splitlines()[-1]
    assert service.requests == []


@pytest.mark.parametrize("indexer_flag", ["enableRss", "enableAutomaticSearch"])
def test_apply_guard_refuses_active_indexers(seed_cli, indexer_flag):
    """Refuse confirmed writes whenever an indexer could download."""
    service, run, _, backup, *_ = seed_cli
    service.indexers = [{"name": "Fictitious Indexer", indexer_flag: True}]
    result = run("apply", confirmed=True)
    assert result.returncode == 4
    assert "ERROR guard:" in result.stdout
    assert service.writes == [] and not backup.exists()


def test_max_new_authors_refuses_all_writes_and_preview_warns(seed_cli):
    """The default new-author cap applies before the first write."""
    service, run, seed, backup, *_ = seed_cli
    another(service, seed)
    preview = run("diff")
    assert preview.returncode == 1
    assert "WARN new authors 2 > --max-new-authors 1" in preview.stdout
    result = run("apply", confirmed=True)
    assert result.returncode == 4
    assert "ERROR new authors 2 > --max-new-authors 1" in result.stdout
    assert service.writes == [] and not backup.exists()


def test_row_limit_defers_and_does_not_consume_author_budget(seed_cli):
    """The row budget applies to the actual additions after planning."""
    service, run, seed, *_ = seed_cli
    another(service, seed)
    result = run("apply", "--limit", "1", confirmed=True)
    assert result.returncode == 0
    assert f"DEFER {SECOND_ID}" in result.stdout
    assert summary(result)["deferred"] == 1
    assert [payload["authorName"] for method, _, payload in service.writes if method == "POST"] == [AUTHOR]


def test_book_apply_backup_payload_and_idempotent_preview(seed_cli, monkeypatch):
    """Back up before POST, monitor only the chosen book and replan as present."""
    service, run, _, backup, *_ = seed_cli
    service.new_catalogues[AUTHOR].append(catalogue("The Ivory Cistern", "work-cistern", 8412))
    respond = service.response

    def inspect(method, route, query, payload):
        if method == "POST":
            assert json.loads(backup.read_text()) == [{"row": ROW, "title": TITLE, "author": AUTHOR}]
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", inspect)
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]
    payload = service.writes[0][2]
    assert payload["monitored"] is payload["ebookMonitored"] is False
    assert payload["addOptions"] == {
        "monitor": "specificBook", "booksToMonitor": [FOREIGN], "mediaType": "ebook",
        "searchForNewBook": False, "searchForMissingBooks": False,
    }
    assert service.writes[1][2] == {"bookIds": [8301], "monitored": True}
    assert [bool(row.get("monitored")) for rows in service.books.values() for row in rows] == [True, False]
    record, = json.loads(backup.read_text())
    assert record["bookId"] == 8301 and record["authorCreated"] is True
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    preview = run()
    assert preview.returncode == 0 and summary(preview)["present"] == 1
    assert len(service.writes) == 2


def test_existing_author_does_not_use_new_author_budget(seed_cli):
    """Existing authors can receive a book at a zero new-author limit."""
    service, run, _, backup, *_ = seed_cli
    aid = service.add_author(ebookMonitored=True)
    result = run("apply", "--max-new-authors", "0", confirmed=True)
    assert result.returncode == 0
    assert service.writes == [("PUT", "book/monitor", {"bookIds": [8301], "monitored": True})]
    assert service.authors[aid]["ebookMonitored"] is True
    assert json.loads(backup.read_text())[0]["authorCreated"] is False


@pytest.mark.parametrize("batch", [False, True])
def test_parked_author_gets_one_post_and_later_row_is_applied(seed_cli, batch):
    """A recoverable no-ID response is skipped with its reason and never replayed."""
    service, run, seed, _, _, metrics = seed_cli
    another(service, seed)
    service.pending.add(AUTHOR)
    result = run("apply", "--max-new-authors", "2", confirmed=True, batch=batch)
    assert result.returncode == 0, result.stdout
    assert f"SKIP {ROW} pending-author" in result.stdout
    assert "rows_done=1 rows_skipped=1 halted=0" in result.stdout
    assert [payload["authorName"] for method, _, payload in service.writes if method == "POST"] == [
        AUTHOR, SECOND_AUTHOR,
    ]
    assert [payload["bookIds"] for _, route, payload in service.writes if route == "book/monitor"] == [[8563]]
    if batch:
        record = json.loads(metrics.read_text())
        assert record["pending"] == 1 and record["skipped"] == [ROW]


@pytest.mark.parametrize("batch", [False, True])
def test_target_miss_after_author_fallback_reports_skip_and_continues(seed_cli, batch):
    """An author fallback with no corresponding catalogue row is recoverable."""
    service, run, seed, *_ = seed_cli
    service.lookups.clear()
    service.author_lookups[AUTHOR] = [{"authorName": AUTHOR, "foreignAuthorId": "person-kite"}]
    service.new_catalogues[AUTHOR] = [catalogue("Wind on a Slate Roof", "work-slate", 8612)]
    another(service, seed)
    result = run("apply", "--max-new-authors", "2", confirmed=True, batch=batch)
    assert result.returncode == 0
    assert f"SKIP {ROW} target-not-in-catalogue" in result.stdout
    assert "rows_done=1 rows_skipped=1 halted=0" in result.stdout
    assert service.writes[-1] == ("PUT", "book/monitor", {"bookIds": [8563], "monitored": True})


def test_catalogue_tie_never_monitors_and_stops_before_next_author(seed_cli):
    """Equal catalogue candidates do not authorize a book write."""
    service, run, seed, *_ = seed_cli
    another(service, seed)
    service.new_catalogues[AUTHOR] = [
        catalogue(work="work-delft", book_id=8304),
        catalogue(work="work-opal", book_id=8305),
    ]
    result = run("apply", "--max-new-authors", "2", confirmed=True)
    assert result.returncode == 3
    assert f"PENDING-AMBIGUOUS {ROW} n=2:" in result.stdout
    assert f"VERIFY-FAILED {ROW} " in result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [("POST", "author")]


@pytest.mark.parametrize(("flag", "posts", "monitors"), [
    ("--max-catalogue-rows", 1, 0), ("--max-total-catalogue-rows", 2, 1),
])
def test_catalogue_budgets_stop_on_the_first_excess(seed_cli, flag, posts, monitors):
    """Check both catalogue budgets before monitoring the row that exceeds them."""
    service, run, seed, *_ = seed_cli
    another(service, seed)
    for name in (AUTHOR, SECOND_AUTHOR):
        service.new_catalogues[name].append(catalogue(f"{name}'s Palimpsest", f"other-{name}", 8671))
    result = run("apply", flag, "3" if posts == 2 else "1", "--max-new-authors", "2", confirmed=True)
    assert result.returncode == 3
    assert "STOP catalogue cap exceeded" in result.stdout
    assert sum(method == "POST" for method, _, _ in service.writes) == posts
    assert sum(route == "book/monitor" for _, route, _ in service.writes) == monitors


def test_failed_readback_stops_but_unmonitors_created_author(seed_cli):
    """A verification failure stops later rows and still runs author cleanup."""
    service, run, seed, *_ = seed_cli
    another(service, seed)
    service.flip_author = True
    service.monitor_persists = False
    result = run("apply", "--max-new-authors", "2", confirmed=True)
    assert result.returncode == 3
    assert f"VERIFY-FAILED {ROW} {TITLE}: monitored=false" in result.stdout
    assert "halted=1" in next(line for line in result.stdout.splitlines() if line.startswith("PROGRESS "))
    assert [method for method, _, _ in service.writes] == ["POST", "PUT", "PUT"]
    assert all(not author["ebookMonitored"] for author in service.authors.values())


def test_error_body_and_batch_halt_redact_the_api_key(seed_cli):
    """Write failure diagnostics retain the route and status but redact the key."""
    service, run, _, _, state, metrics = seed_cli
    service.reject_monitor = f"synthetic reject {KEY} {quote(KEY, safe='')}"
    result = run("apply", confirmed=True, batch=True)
    assert result.returncode == 4
    assert "ERROR HTTP 400 PUT /api/v1/book/monitor: " in result.stdout
    for output in (result.stdout, result.stderr, state.read_text(), metrics.read_text()):
        assert KEY not in output and quote(KEY, safe="") not in output
    assert json.loads(state.read_text())["halted"] is True


def test_language_tag_is_repaired_on_created_author(seed_cli):
    """Use the live language tag ID on the ebook lane and verify readback."""
    service, run, seed, *_ = seed_cli
    service.drop_tag = True
    seed.write_text(f"{ROW}\t{TITLE}\t{AUTHOR}\tebook\tde\n")
    result = run("apply", "--language-tag-label", LANGUAGE_TAG, confirmed=True)
    assert result.returncode == 0
    assert f"DETAG-PUT {ROW}" in result.stdout
    live_id = service.tags[0]["id"]
    assert service.writes[0][2]["ebookTags"] == [live_id]
    assert "audiobookTags" not in service.writes[0][2]
    assert all(author["ebookTags"] == [live_id] for author in service.authors.values())


def test_unresolved_tagged_author_is_a_verification_failure(seed_cli):
    """The recoverable parked-author rule does not bypass ebook tag verification."""
    service, run, seed, *_ = seed_cli
    another(service, seed)
    seed.write_text(seed.read_text().replace("\tebook\tfr\n", "\tebook\tde\n"))
    service.pending.add(AUTHOR)
    result = run("apply", "--language-tag-label", LANGUAGE_TAG, "--max-new-authors", "2", confirmed=True)
    assert result.returncode == 3
    assert f"VERIFY-FAILED {ROW} {TITLE}: author not resolved" in result.stdout
    assert summary(result)["written"] == 1
    assert [(method, route) for method, route, _ in service.writes] == [("POST", "author")]


def test_missing_live_language_tag_blocks_before_writes(seed_cli):
    """The language-tag ID must be resolved from the live service."""
    service, run, seed, backup, *_ = seed_cli
    seed.write_text(f"{ROW}\t{TITLE}\t{AUTHOR}\tebook\tde\n")
    service.tags.clear()
    result = run("apply", "--language-tag-label", LANGUAGE_TAG, confirmed=True)
    assert result.returncode == 4 and f"ERROR missing tag label {LANGUAGE_TAG}" in result.stdout
    assert service.writes == [] and not backup.exists()


def test_late_live_author_after_accepted_response_is_not_posted_again(seed_cli, monkeypatch):
    """Resolve the accepted author by foreign ID once the API exposes it."""
    service, run, *_ = seed_cli
    respond = service.response
    posted = False
    reads = 0

    def late_author(method, route, query, payload):
        nonlocal posted, reads
        if method == "POST":
            posted = True
            response = respond(method, route, query, payload)
            assert response[0] == 201
            return 202, None
        if method == "GET" and route == "author" and posted:
            reads += 1
            if reads < 2:
                return 200, []
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", late_author)
    result = run("apply", "--author-wait", "0.05", confirmed=True)
    assert result.returncode == 0
    assert "response=no-id" in result.stdout and reads == 2
    assert [method for method, _, _ in service.writes] == ["POST", "PUT"]
    assert run().returncode == 0


def test_catalogue_budget_counts_rows_that_appear_during_poll(seed_cli, monkeypatch):
    """The limit uses the settled catalogue size, including a late row."""
    service, run, *_ = seed_cli
    respond = service.response
    reads = 0

    def expand(method, route, query, payload):
        nonlocal reads
        if method == "GET" and route == "book":
            reads += 1
            if reads == 2:
                aid = int(query["authorId"][0])
                service.books[aid].append(catalogue("A Clay Rosette", "work-clay", 8888, authorId=aid))
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", expand)
    result = run("apply", "--max-catalogue-rows", "1", confirmed=True)
    assert result.returncode == 3
    assert f"STOP catalogue cap exceeded ({AUTHOR} rows=2, total=2)" in result.stdout
    assert reads >= 4
    assert [method for method, _, _ in service.writes] == ["POST"]


def test_unstable_catalogue_with_target_stops_before_monitor(seed_cli, monkeypatch):
    """A match from an unsettled catalogue cannot be applied."""
    service, run, *_ = seed_cli
    respond = service.response
    reads = 0

    def growing(method, route, query, payload):
        nonlocal reads
        if method == "GET" and route == "book":
            reads += 1
            aid = int(query["authorId"][0])
            service.books[aid].append(
                catalogue(f"Copper blossom {reads}", f"work-blossom-{reads}", 8900 + reads, authorId=aid))
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", growing)
    result = run("apply", "--catalogue-wait", "0.008", confirmed=True)
    assert result.returncode == 3
    assert "catalogue count not stable" in result.stdout
    assert [route for _, route, _ in service.writes] == ["author"]


def test_book_apply_reuses_title_alias_in_write_phase(seed_cli, tmp_path):
    """Planning and monitoring use the same validated title alias."""
    service, run, *_ = seed_cli
    localized = "L'aiguille de bruine"
    service.add_author(rows=[catalogue(localized, work="work-drizzle", book_id=8958)])
    people = tmp_path / "synthetic-people-map.json"
    people.write_text('{"aliases": []}')
    works = tmp_path / "synthetic-title-map.json"
    works.write_text(json.dumps({"aliases": [{"row": ROW, "seed": TITLE, "foreignBookId": "work-drizzle"}]}))
    result = run("apply", "--author-aliases", str(people), "--title-aliases", str(works),
                 confirmed=True, aliases=True)
    assert result.returncode == 0
    assert result.stdout.count(f"TITLE-ALIAS {ROW} via=alias") == 2
    assert service.writes == [("PUT", "book/monitor", {"bookIds": [8958], "monitored": True})]


def test_language_tag_off_never_reads_or_repairs_tags(seed_cli):
    """An explicit opt-out permits monitoring without reading or applying the tag."""
    service, run, seed, *_ = seed_cli
    seed.write_text(f"{ROW}\t{TITLE}\t{AUTHOR}\tebook\tde\n")
    service.tags.append({"label": "de", "id": 6741})
    result = run("apply", "--language-tag-label", LANGUAGE_TAG, "--no-language-tag", confirmed=True)
    assert result.returncode == 0
    assert "--no-language-tag" in result.stdout.splitlines()[0]
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]
    assert "ebookTags" not in service.writes[0][2]
    assert all(route != "tag" for _, route, _, _ in service.requests)


@pytest.mark.parametrize("options", [(), ("--language-tag-label", ""), ("--language-tag-label", "  ")])
@pytest.mark.parametrize("author_lookup", [False, True])
def test_missing_language_tag_setting_stops_before_requests(seed_cli, options, author_lookup):
    """Missing and blank language settings block both book and author-only paths locally."""
    service, run, seed, backup, state, metrics = seed_cli
    seed.write_text(f"{ROW}\t{TITLE}\t{AUTHOR}\tebook\tDE\n")
    mode = ("--author-lookup",) if author_lookup else ()
    result = run("apply", *mode, *options, confirmed=True, batch=author_lookup)
    assert result.returncode == 2, result.stdout
    assert "--language-tag-label" in result.stderr and "--no-language-tag" in result.stderr
    assert service.requests == []
    assert not any(path.exists() for path in (backup, state, metrics))
