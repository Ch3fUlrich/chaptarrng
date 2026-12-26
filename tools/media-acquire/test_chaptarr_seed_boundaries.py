"""CLI lane, indexer and matching boundaries at the HTTP request level."""

import json

import pytest

from seed_import_test_support import (
    AUTHOR, FOREIGN, ROW, SECOND, SECOND_AUTHOR, SECOND_ID, TITLE, another, candidate, catalogue, seed_cli,
)


@pytest.mark.parametrize(("option", "collection", "selector", "marker", "value"), [
    ("--root-folder", "roots", "path", "mediaType", "/fictional-bindery/spoken"),
    ("--quality-profile", "quality", "name", "profileType", "Fable Broadcast"),
    ("--metadata-profile", "metadata", "name", "metadataProfileType", "Invented Narrations"),
])
def test_explicit_audio_lane_cannot_authorize_ebook_write(seed_cli, option, collection, selector, marker, value):
    """An explicitly named audio lane never becomes a valid ebook target."""
    service, run, _, backup, *_ = seed_cli
    getattr(service, collection).append({selector: value, marker: "audiobook", "id": 7931})
    result = run("apply", option, value, confirmed=True)
    assert result.returncode == 4 and "is not ebook" in result.stdout
    assert service.writes == [] and not backup.exists()


@pytest.mark.parametrize("collection", ["roots", "quality", "metadata"])
def test_missing_or_ambiguous_ebook_lane_refuses_writes(seed_cli, collection):
    """Automatic selection requires one live ebook lane entry per resource."""
    service, run, _, backup, *_ = seed_cli
    entries = getattr(service, collection)
    if collection == "metadata":
        entries.append(dict(entries[0], id=9016, name="Invented Folio Index"))
    else:
        entries.clear()
    result = run("apply", confirmed=True)
    assert result.returncode == 4 and "exactly one determinable" in result.stdout
    assert service.writes == [] and not backup.exists()


def test_explicit_missing_lane_does_not_fall_back(seed_cli):
    """A misspelled explicit profile must never write under the default lane."""
    service, run, _, backup, *_ = seed_cli
    result = run("apply", "--metadata-profile", "Pumice Endpapers", confirmed=True)
    assert result.returncode == 4 and "not found exactly once" in result.stdout
    assert service.writes == [] and not backup.exists()


@pytest.mark.parametrize("action", ["diff", "apply"])
@pytest.mark.parametrize("flag", ["enableRss", "enableAutomaticSearch"])
def test_indexer_guard_applies_to_unconfirmed_apply_but_diff_reports(seed_cli, action, flag):
    """Both modes stay read-only, with different diagnostics for enabled indexers."""
    service, run, _, backup, *_ = seed_cli
    service.indexers = [{"name": "Fixture Search Index", flag: True}]
    result = run(action)
    if action == "diff":
        assert result.returncode == 1
        assert "GUARD indexers rss=on" in result.stdout
        assert f"auto={'on' if flag == 'enableAutomaticSearch' else 'off'}" in result.stdout
    else:
        assert result.returncode == 4 and "ERROR guard:" in result.stdout
        assert sum(line.startswith("PROGRESS ") for line in result.stdout.splitlines()) == 1
        assert all(route == "indexer" for _, route, _, _ in service.requests)
    assert service.writes == [] and not backup.exists()


@pytest.mark.parametrize(("seed_title", "returned"), [
    ("The Lumenbruecke Orrery", "The Lumenbrücke Orrery"),
    ("The Lumenbrücke Orrery", "The Lumenbruecke Orrery"),
])
def test_umlaut_folding_writes_only_the_equivalent_title(seed_cli, monkeypatch, seed_title, returned):
    """Fold umlauts in both directions before authorizing a book write."""
    service, run, seed, *_ = seed_cli
    seed.write_text(f"{ROW}\t{seed_title}\t{AUTHOR}\tebook\tnl\n")
    service.new_catalogues[AUTHOR] = [catalogue(returned)]
    respond = service.response

    def fold(method, route, query, payload):
        if route == "book/lookup":
            service.requests.append((method, route, query, payload))
            return 200, [candidate(returned)]
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", fold)
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]
    assert service.writes[0][2]["addOptions"]["booksToMonitor"] == [FOREIGN]
    assert service.writes[1][2] == {"bookIds": [8301], "monitored": True}


@pytest.mark.parametrize("hit", ["isbn-prefixed", "bare-isbn", "title", "ambiguous-isbn"])
def test_isbn_terms_precede_title_and_ambiguity_stops_writes(seed_cli, monkeypatch, hit):
    """An exact ISBN-tier hit wins over title, while an ISBN tie never falls through."""
    service, run, seed, *_ = seed_cli
    isbn = "9780991094001"
    seed.write_text(f"{ROW}\t{TITLE}\t{AUTHOR}\tebook\tnl\t{isbn}\n")
    respond = service.response
    terms = [f"isbn:{isbn}", isbn, f"{TITLE} {AUTHOR}"]
    first = {"isbn-prefixed": 0, "bare-isbn": 1, "title": 2, "ambiguous-isbn": 0}[hit]

    def by_term(method, route, query, payload):
        if route == "book/lookup":
            service.requests.append((method, route, query, payload))
            term = query["term"][0]
            if term == terms[first]:
                if hit == "ambiguous-isbn":
                    return 200, [candidate(work=f"work-imprint-{i}", ratings={"votes": votes})
                                 for i, votes in enumerate((883, 79))]
                return 200, [candidate()]
            if term == terms[-1]:
                return 200, [candidate(work="work-other-imprint")]
            return 200, []
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", by_term)
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    assert [query["term"][0] for _, route, query, _ in service.requests if route == "book/lookup"] == terms[:first + 1]
    if hit == "ambiguous-isbn":
        assert f"UNMATCHED {ROW}" in result.stdout and service.writes == []
    else:
        assert [(method, route) for method, route, _ in service.writes] == [
            ("POST", "author"), ("PUT", "book/monitor"),
        ]
        assert service.writes[0][2]["addOptions"]["booksToMonitor"] == [FOREIGN]


@pytest.mark.parametrize("identity", ["foreign-id", "title-and-author"])
def test_present_book_identity_avoids_any_write(seed_cli, identity):
    """Either stored work ID or normalized title and author can prove presence."""
    service, run, *_ = seed_cli
    title = "The Tortoiseshell Meridian" if identity == "foreign-id" else TITLE
    foreign_id = FOREIGN if identity == "foreign-id" else None
    service.add_author(rows=[catalogue(title, foreign_id, monitored=True,
                                      author={"authorName": "Nérissa Vell"})])
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    assert f"PRESENT {ROW}" in result.stdout
    assert service.writes == []


@pytest.mark.parametrize("invalid", ["wrong-type", "wrong-prefix"])
def test_ineligible_seed_rows_never_send_a_write(seed_cli, invalid):
    """Only ebook rows with the ebook ID prefix can authorize writes."""
    service, run, seed, *_ = seed_cli
    row, kind = (ROW, "audiobook") if invalid == "wrong-type" else ("au-helm", "ebook")
    seed.write_text(f"{row}\t{TITLE}\t{AUTHOR}\t{kind}\tnl\n")
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    assert f"SKIP-TYPE {row}" in result.stdout
    assert all(route not in ("book/lookup", "author/lookup") for _, route, _, _ in service.requests)
    assert service.writes == []


@pytest.mark.parametrize("options", [(), ("--author-batch", "2", "--limit", "1")])
def test_author_only_invalid_scope_refuses_before_requests(seed_cli, options):
    """Author-only mode requires batching and disallows a book-row limit."""
    service, run, *_ = seed_cli
    result = run("apply", "--author-lookup", *options)
    assert result.returncode == 2 and "--author-lookup" in result.stderr
    assert service.requests == []


@pytest.mark.parametrize("kind", ["author", "title"])
def test_malformed_alias_file_blocks_confirmation_before_requests(seed_cli, tmp_path, kind):
    """Reject malformed alias entries before sending API requests."""
    service, run, *_ = seed_cli
    people = tmp_path / "people.json"
    works = tmp_path / "works.json"
    people.write_text('{"aliases": [{}]}' if kind == "author" else '{"aliases": []}')
    works.write_text('{"aliases": [{"row": "eb-nap", "seed": "Copper Napping", "foreignBookId": 15}]}'
                     if kind == "title" else '{"aliases": []}')
    result = run("apply", "--author-aliases", str(people), "--title-aliases", str(works),
                 aliases=True, confirmed=True)
    assert result.returncode == 2 and "alias" in result.stderr.lower()
    assert service.requests == []


def test_pending_author_with_two_books_is_not_posted_twice(seed_cli):
    """Several planned rows for a parked author share one unresolved POST."""
    service, run, seed, *_ = seed_cli

    title = "The Felt Scriptorium"
    with seed.open("a", encoding="utf-8") as file:
        file.write(f"eb-script\t{title}\t{AUTHOR}\tebook\tit\n")
    service.lookups[title] = [candidate(title, work="work-script")]
    service.pending.add(AUTHOR)
    another(service, seed)
    result = run("apply", "--max-new-authors", "2", confirmed=True)
    assert result.returncode == 0, result.stdout
    assert "SKIP eb-script pending-author" in result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("POST", "author"), ("PUT", "book/monitor"),
    ]
    assert [payload["authorName"] for method, _, payload in service.writes if method == "POST"].count(AUTHOR) == 1


def test_author_only_never_posts_a_book_matched_author(seed_cli):
    """An author with an exact book hit is outside author-only write scope."""
    service, run, seed, *_ = seed_cli
    with seed.open("a", encoding="utf-8") as file:
        file.write(f"{SECOND_ID}\t{SECOND}\t{SECOND_AUTHOR}\tebook\tnl\n")
    service.author_lookups.update({
        AUTHOR: [{"authorName": AUTHOR, "foreignAuthorId": "author-bevel"}],
        SECOND_AUTHOR: [{"authorName": SECOND_AUTHOR, "foreignAuthorId": "author-quaver"}],
    })
    service.new_catalogues[SECOND_AUTHOR] = [catalogue(SECOND, "work-quaver", 8702)]
    result = run("apply", "--author-lookup", confirmed=True, batch=True)
    assert result.returncode == 0, result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [("POST", "author")]
    assert service.writes[0][2]["authorName"] == SECOND_AUTHOR


def test_no_catalogue_after_post_stops_and_never_monitors(seed_cli):
    """An unresolved new catalogue must time out without writing any book changes."""
    service, run, seed, *_ = seed_cli
    another(service, seed)
    service.new_catalogues[AUTHOR] = []
    result = run("apply", "--max-new-authors", "2", confirmed=True)
    assert result.returncode == 3 and f"NOCATALOGUE {ROW}" in result.stdout
    assert "target not in catalogue" in result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [("POST", "author")]
    assert service.writes[0][2]["authorName"] == AUTHOR


@pytest.mark.parametrize("author_only", [False, True])
@pytest.mark.parametrize("already_added", [False, True])
def test_batch_author_post_400_separates_reuse_from_write_error(seed_cli, monkeypatch, author_only, already_added):
    """Only the recognized duplicate-author response may reuse a live author."""
    service, run, seed, _, _, metrics = seed_cli
    another(service, seed)
    if author_only:
        service.lookups.clear()
        service.author_lookups.update({
            AUTHOR: [{"authorName": AUTHOR, "foreignAuthorId": "person-kite"}],
            SECOND_AUTHOR: [{"authorName": SECOND_AUTHOR, "foreignAuthorId": "person-reef"}],
        })
    respond = service.response

    def reject_first(method, route, query, payload):
        if method == "POST" and route == "author" and payload["authorName"] == AUTHOR:
            service.requests.append((method, route, query, payload))
            if already_added:
                service.add_author(ebookMonitored=True)
            return 400, {"detail": "The author has already been added" if already_added else "Fixture rejected author"}
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", reject_first)
    options = ["--author-lookup"] if author_only else []
    result = run("apply", *options, confirmed=True, batch=True)
    record = json.loads(metrics.read_text())
    if not already_added:
        assert result.returncode == 4 and "HTTP 400 POST /api/v1/author:" in result.stdout
        assert [(method, route) for method, route, _ in service.writes] == [("POST", "author")]
        assert record["lookup_errors"] == 1 and record["authors_added"] == 0
    else:
        verbs = [("POST", "author"), ("POST", "author")]
        if not author_only:
            verbs = [("POST", "author"), ("PUT", "book/monitor")] * 2
        assert [(method, route) for method, route, _ in service.writes] == verbs
        assert result.returncode == 0 and "PRESENT-AUTHOR" in result.stdout
        assert record["lookup_errors"] == 0 and record["authors_added"] == 1
        assert next(iter(service.authors.values()))["ebookMonitored"] is True


@pytest.mark.parametrize("repair_persists", [False, True])
def test_successful_book_monitor_sends_one_author_cleanup(seed_cli, monkeypatch, repair_persists):
    """Correct author monitoring once, and report a rejected correction without replay."""
    service, run, *_ = seed_cli
    service.flip_author = True
    respond = service.response

    def keep_flip(method, route, query, payload):
        status, body = respond(method, route, query, payload)
        if not repair_persists and method == "PUT" and route.startswith("author/"):
            service.authors[int(route.split("/")[1])] = dict(payload, ebookMonitored=True)
        return status, body

    monkeypatch.setattr(service, "response", keep_flip)
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    aid = next(iter(service.authors))
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"), ("PUT", f"author/{aid}"),
    ]
    _, _, query, payload = next(
        request for request in service.requests if request[:2] == ("PUT", f"author/{aid}")
    )
    assert query == {"moveFiles": ["false"]}
    assert payload["ebookMonitored"] is payload["monitored"] is False
    assert (f"WARN author-monitored {aid}" in result.stdout) is not repair_persists


def test_separate_author_catalogue_cannot_supply_a_monitor_target(seed_cli, monkeypatch):
    """The write path filters foreign rows even when the response ignored authorId."""
    service, run, *_ = seed_cli
    respond = service.response

    def mixed_catalogue(method, route, query, payload):
        status, body = respond(method, route, query, payload)
        if method == "GET" and route == "book" and service.writes:
            wrong_author = int(query["authorId"][0]) + 27
            return status, [catalogue(authorId=wrong_author, book_id=7416), *body]
        return status, body

    monkeypatch.setattr(service, "response", mixed_catalogue)
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]
    assert service.writes[1][2]["bookIds"] == [8301]


@pytest.mark.parametrize("markers", [False, True])
def test_ebook_lane_autodetects_markers_or_hyphenated_names(seed_cli, markers):
    """Select the ebook resources without an explicit lane when they are uniquely identifiable."""
    service, run, *_ = seed_cli
    lane = {"mediaType": "ebook"} if markers else {}
    root = "/paper-mill/birch-cases" if markers else "/paper-mill/e-book-cases"
    prefix = "Fable" if markers else "E-Book"
    service.roots = [dict(lane, path=root)]
    service.quality = [dict(lane, id=897, name=f"{prefix} Folios")]
    service.metadata = [dict(lane, id=896, name=f"{prefix} Description Cards")]
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]
    payload = service.writes[0][2]
    assert payload["ebookRootFolderPath"] == root
    assert payload["ebookQualityProfileId"] == 897 and payload["ebookMetadataProfileId"] == 896


def test_accepted_author_resolves_numeric_foreign_id_without_repost(seed_cli, monkeypatch):
    """The provider can return an integer live ID for a string lookup ID."""
    service, run, *_ = seed_cli
    service.lookups[TITLE] = [candidate(person="7418609")]
    respond = service.response

    def accepted(method, route, query, payload):
        if (method, route) == ("POST", "author"):
            service.requests.append((method, route, query, payload))
            service.add_author(AUTHOR, 7418609)
            return 202, None
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", accepted)
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]
    assert service.writes[0][2]["foreignAuthorId"] == "7418609"


def test_duplicate_post_can_reuse_normalized_name_without_foreign_id(seed_cli, monkeypatch):
    """When lookup lacks a foreign ID, a unique live normalized name can be reused."""
    service, run, *_ = seed_cli
    service.lookups[TITLE] = [candidate(person=None)]
    respond = service.response

    def duplicate(method, route, query, payload):
        if (method, route) == ("POST", "author"):
            service.requests.append((method, route, query, payload))
            service.add_author("Nérissa Vell", "provider-parhelion", rows=[catalogue()])
            return 400, {"detail": "The author has already been added"}
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", duplicate)
    result = run("apply", confirmed=True)
    assert result.returncode == 0 and "PRESENT-AUTHOR" in result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]
    assert service.writes[1][2]["bookIds"] == [8301]


def test_explicit_markerless_profile_is_used_in_author_post(seed_cli):
    """The explicitly chosen profile drives the payload when several profiles exist."""
    service, run, *_ = seed_cli
    profile = "Fictional Parchment Index"
    service.metadata.extend([
        {"id": 4590, "name": profile},
        {"id": 4841, "name": "Ebook Grain Index", "metadataProfileType": "ebook"},
    ])
    result = run("apply", "--metadata-profile", profile, confirmed=True)
    assert result.returncode == 0, result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]
    assert service.writes[0][2]["ebookMetadataProfileId"] == 4590
