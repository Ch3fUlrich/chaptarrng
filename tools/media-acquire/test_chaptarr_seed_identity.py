"""Write authorization from live identities, provider links and author lookups."""

import json

import pytest

from seed_import_test_support import (
    AUTHOR, FOREIGN, ROW, TITLE, candidate, catalogue, seed_cli,
)


def monitor(book_id=8301):
    """Describe the exact permitted monitoring request."""
    return ("PUT", "book/monitor", {"bookIds": [book_id], "monitored": True})


@pytest.mark.parametrize("lookup", ["book", "author"])
@pytest.mark.parametrize("identity", ["same-name", "bare-id", "link", "slug", "shared-link"])
def test_author_identity_authorizes_only_the_linked_catalogue(seed_cli, lookup, identity):
    """A provider cross-reference must be namespaced and unambiguous."""
    service, run, *_ = seed_cli
    number = "7917642"
    person = number if identity == "bare-id" else f"gr:{number}"
    link = f"https://www.goodreads.com/author/show/{number}"
    if identity == "slug":
        link += ".Caliper_Thorn"
    live_name = AUTHOR if identity in {"same-name", "bare-id"} else "Nerissa Thimble"
    links = [] if identity == "same-name" else [{"url": link}]
    service.add_author(live_name, "hc:inkfountain", rows=[catalogue()], links=links)
    if identity == "shared-link":
        service.add_author("Garnet Floe", "hc:blueplume", rows=[], links=links)
    if lookup == "book":
        service.lookups[TITLE] = [candidate(person=person)]
    else:
        service.lookups.clear()
        service.author_lookups[AUTHOR] = [{"authorName": AUTHOR, "foreignAuthorId": person}]
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    if identity in {"link", "slug"}:
        assert "author=known(gr-link)" in result.stdout
        assert service.writes == [monitor()]
    else:
        reason = "author-xref-ambiguous" if identity == "shared-link" else (
            "author-name-collision" if lookup == "book" else "author-known-other-id")
        assert f"why={reason}" in result.stdout
        assert service.writes == []
        if lookup == "author":
            assert "AUTHOR-XREF-AMBIGUOUS" not in result.stdout


@pytest.mark.parametrize("mode", ["books", "authors"])
def test_author_collision_that_appears_after_planning_blocks_post(seed_cli, monkeypatch, mode):
    """Apply rechecks identity before a planned addition."""
    service, run, _, backup, *_ = seed_cli
    if mode == "authors":
        service.lookups.clear()
        service.author_lookups[AUTHOR] = [{"authorName": AUTHOR, "foreignAuthorId": "person-kite"}]
    options = ["--author-lookup"] if mode == "authors" else []
    respond = service.response

    def collide(method, route, query, payload):
        if method == "GET" and route == "author" and backup.exists() and not service.authors:
            service.add_author(person="person-late-mirror")
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", collide)
    result = run("apply", *options, confirmed=True, batch=mode == "authors")
    assert result.returncode == 0, result.stdout
    assert "author-name-collision" in result.stdout
    assert service.writes == []


@pytest.mark.parametrize("catalogue_author", ["absent-id", "unknown-id", "other-id", "own-id"])
@pytest.mark.parametrize("present", [False, True])
def test_known_author_fallback_uses_resolved_catalogue_identity(seed_cli, catalogue_author, present):
    """Embedded author metadata cannot redirect a write to another catalogue."""
    service, run, *_ = seed_cli
    service.lookups.clear()
    service.author_lookups[AUTHOR] = [{"authorName": AUTHOR, "foreignAuthorId": "person-kite"}]
    other = service.add_author("Pella Gorse", "person-gorse", rows=[])
    resolved = service.add_author(rows=[])
    embedded = {"authorName": "Pella Gorse", "foreignAuthorId": "person-gorse"}
    ids = {"unknown-id": 63191, "other-id": other, "own-id": resolved}
    if catalogue_author in ids:
        embedded["id"] = ids[catalogue_author]
    service.books[resolved] = [
        catalogue(work=None, monitored=present, authorId=resolved, author=embedded),
    ]
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    if present:
        assert f"PRESENT {ROW}" in result.stdout
        assert service.writes == []
    else:
        assert "via=author-catalogue" in result.stdout
        assert service.writes == [monitor()]


@pytest.mark.parametrize("known_catalogue", ["missing", "ambiguous", "omnibus", "sequel"])
def test_known_author_catalogue_without_unique_work_never_writes(seed_cli, tmp_path, known_catalogue):
    """A known author does not authorize monitoring another work."""
    service, run, _, backup, *_ = seed_cli
    rows = {
        "missing": [],
        "ambiguous": [catalogue(work="mica", book_id=8419), catalogue(work="tin", book_id=8420)],
        "omnibus": [catalogue(f"{TITLE} — Boxwood Orrery & Flint Sundial")],
        "sequel": [catalogue(f"{TITLE}: Aster Sonata")],
    }
    service.add_author(rows=rows[known_catalogue])
    if known_catalogue == "ambiguous":
        service.lookups.clear()
        service.author_lookups[AUTHOR] = [{"authorName": AUTHOR, "foreignAuthorId": "person-kite"}]
    options = []
    if known_catalogue == "omnibus":
        people = tmp_path / "people.json"
        people.write_text('{"aliases": []}')
        works = tmp_path / "works.json"
        works.write_text(json.dumps({"aliases": [
            {"row": ROW, "seed": TITLE, "catalogue": rows["omnibus"][0]["title"]},
        ]}))
        options = ["--author-aliases", str(people), "--title-aliases", str(works)]
    result = run("apply", *options, confirmed=True, aliases=bool(options))
    assert result.returncode == 0, result.stdout
    assert f"UNMATCHED {ROW}" in result.stdout or f"PENDING {ROW}" in result.stdout
    assert service.writes == [] and not backup.exists()


@pytest.mark.parametrize("verdict", ["unique", "ambiguous", "different-name", "author-only"])
def test_name_variant_can_authorize_only_the_regular_book_path(seed_cli, verdict):
    """The variant tier is directional, unique, and disabled in author-only mode."""
    service, run, *_ = seed_cli
    service.lookups.clear()
    spelling = "Nerissa W. Vell, Sr."
    returned = spelling if verdict != "different-name" else "Nerissa W. Eld"
    service.author_lookups[AUTHOR] = [{"authorName": returned, "foreignAuthorId": "person-fern"}]
    if verdict == "ambiguous":
        service.author_lookups[AUTHOR].append(
            {"authorName": "Nerissa N. Vell", "foreignAuthorId": "person-lichen"})
    service.new_catalogues[returned] = [catalogue()]
    options = ["--author-lookup"] if verdict == "author-only" else []
    result = run("apply", *options, confirmed=True, batch=verdict == "author-only")
    assert result.returncode == 0, result.stdout
    if verdict == "unique":
        assert "via=author-variant" in result.stdout
        assert [(method, route) for method, route, _ in service.writes] == [
            ("POST", "author"), ("PUT", "book/monitor"),
        ]
        assert service.writes[0][2]["foreignAuthorId"] == "person-fern"
        assert service.writes[1] == monitor()
    else:
        expected = {"ambiguous": "author-ambiguous(2)", "different-name": "author-nohit",
                    "author-only": "LOOKUP-NOMATCH"}
        assert expected[verdict] in result.stdout
        assert service.writes == []


@pytest.mark.parametrize("case", ["valid", "ambiguous", "near-only", "disabled", "unlisted"])
def test_only_unique_enabled_row_author_alias_can_write(seed_cli, tmp_path, case):
    """Author aliases require a listed seed name and one exact target."""
    service, run, *_ = seed_cli
    service.lookups.clear()
    alias = "Maribel Larkglass"
    returned = alias if case != "near-only" else "Maribel Larkgrass"
    service.author_lookups[alias] = [{"authorName": returned, "foreignAuthorId": "person-glass"}]
    if case == "ambiguous":
        service.author_lookups[alias].append({"authorName": alias, "foreignAuthorId": "person-wire"})
    service.new_catalogues[returned] = [catalogue()]
    people = tmp_path / "people.json"
    people.write_text(json.dumps({"aliases": [
        {"seed": "Petal Brocade" if case == "unlisted" else AUTHOR, "chaptarr": alias},
    ]}))
    works = tmp_path / "works.json"
    works.write_text('{"aliases": []}')
    result = run("apply", "--author-aliases", str(people), "--title-aliases", str(works),
                 aliases=case != "disabled", confirmed=True)
    assert result.returncode == 0, result.stdout
    if case == "valid":
        assert "via=author-alias" in result.stdout
        assert [(method, route) for method, route, _ in service.writes] == [
            ("POST", "author"), ("PUT", "book/monitor"),
        ]
        assert service.writes[0][2]["foreignAuthorId"] == "person-glass"
        assert service.writes[1] == monitor()
    else:
        assert f"UNMATCHED {ROW}" in result.stdout
        assert service.writes == []
        if case in {"disabled", "unlisted"}:
            assert not any(route == "author/lookup" and query["term"] == [alias]
                           for _, route, query, _ in service.requests)


def test_two_books_for_one_new_author_send_one_post(seed_cli):
    """The author budget counts one creation, even when both books are eligible."""
    service, run, seed, *_ = seed_cli
    title = "The Alabaster Tram"
    with seed.open("a", encoding="utf-8") as file:
        file.write(f"eb-tram\t{title}\t{AUTHOR}\tebook\tnl\n")
    service.lookups[title] = [candidate(title, work="work-tram")]
    service.new_catalogues[AUTHOR].append(catalogue(title, "work-tram", 8387))
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    assert result.stdout.count(f"NEWAUTHOR {AUTHOR}\n") == 1
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"), ("PUT", "book/monitor"),
    ]
    assert service.writes[1:] == [monitor(), monitor(8387)]


@pytest.mark.parametrize("response", ["already-added", "accepted"])
@pytest.mark.parametrize("matches", [0, 1, 2])
def test_post_without_id_requires_one_live_match(seed_cli, monkeypatch, response, matches):
    """An ID-less response authorizes at most one exact live author."""
    service, run, *_ = seed_cli
    respond = service.response
    reads = []

    def race(method, route, query, payload):
        if method == "POST" and route == "author":
            service.requests.append((method, route, query, payload))
            for idx in range(matches):
                service.add_author(f"Amaranth Coil {idx}", payload["foreignAuthorId"], rows=[catalogue()])
            if response == "accepted":
                service.add_author(AUTHOR, "person-decoy", rows=[catalogue(book_id=6628)])
                return 202, None
            return 400, {"detail": "This author has already been added"}
        if method == "GET" and route == "author" and service.writes:
            reads.append(route)
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", race)
    result = run("apply", "--author-wait", "0.035" if matches == 2 else "0", confirmed=True)
    expected = 0 if response == "accepted" or matches == 1 else 4
    assert result.returncode == expected, result.stdout
    assert len(reads) == 1
    assert [(method, route) for method, route, _ in service.writes[:1]] == [("POST", "author")]
    assert service.writes[1:] == ([monitor()] if matches == 1 else [])
    if response == "accepted" and matches != 1:
        assert f"live_hits={matches}" in result.stdout
    if response == "already-added" and matches != 1:
        assert f"{matches} live matches" in result.stdout


def test_author_only_duplicate_foreign_id_is_one_add(seed_cli):
    """Two recorded spellings of a single provider author share one batch slot."""
    service, run, seed, _, _, metrics = seed_cli
    service.lookups.clear()
    twin = "Celadon Plume"
    with seed.open("a", encoding="utf-8") as file:
        file.write(f"eb-plume\tThe Wax Torus\t{twin}\tebook\tit\n")
    service.author_lookups.update({
        name: [{"authorName": name, "foreignAuthorId": "person-plume"}] for name in (AUTHOR, twin)
    })
    result = run("apply", "--author-lookup", confirmed=True, batch=True)
    assert result.returncode == 0, result.stdout
    assert "LOOKUP authors=2 add=1 present=1 ambiguous=0 nomatch=0" in result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [("POST", "author")]
    assert service.writes[0][2]["foreignAuthorId"] == "person-plume"
    assert json.loads(metrics.read_text())["authors_added"] == 1


@pytest.mark.parametrize("candidates", ["exact", "ambiguous", "near"])
def test_author_only_needs_one_exact_identity(seed_cli, candidates):
    """An approximate or ambiguous author result does not authorize creation."""
    service, run, *_ = seed_cli
    service.lookups.clear()
    close = {"authorName": f"{AUTHOR}a", "foreignAuthorId": "person-approximate"}
    exact = {"authorName": AUTHOR.upper(), "foreignAuthorId": "person-kite"}
    service.new_catalogues[AUTHOR.upper()] = service.new_catalogues[AUTHOR]
    service.author_lookups[AUTHOR] = {
        "exact": [close, exact],
        "ambiguous": [exact, dict(exact, foreignAuthorId="person-duplicate")],
        "near": [close],
    }[candidates]
    result = run("apply", "--author-lookup", confirmed=True, batch=True)
    assert result.returncode == 0, result.stdout
    if candidates == "exact":
        assert [(method, route) for method, route, _ in service.writes] == [("POST", "author")]
        assert service.writes[0][2]["foreignAuthorId"] == "person-kite"
    else:
        assert ("LOOKUP-AMBIGUOUS" if candidates == "ambiguous" else "LOOKUP-NOMATCH") in result.stdout
        assert service.writes == []
