"""Exercise the seed CLI's shared title and edition rules with original fixtures."""

import json

import pytest

from seed_import_test_support import (
    AUTHOR, ROW, TITLE, candidate, catalogue, seed_cli, summary,
)


@pytest.mark.parametrize(("votes", "code"), [((721, 18), 1), ((27, 27), 0)])
def test_lookup_edition_winner_or_tie(seed_cli, votes, code):
    """A unique edition wins, but equal evidence does not authorize an add."""
    service, run, *_ = seed_cli
    service.lookups[TITLE] = [
        candidate(work=f"paper-kite-{suffix}", ratings={"votes": vote},
                  releaseDate="2004-06-17", language="fr", mediaType="ebook")
        for suffix, vote in zip(("birch", "maple"), votes)
    ]
    result = run("diff")
    assert result.returncode == code
    if code:
        assert "collapsed fb=paper-kite-birch" in result.stdout
    else:
        assert f"UNMATCHED {ROW} " in result.stdout
        assert summary(result)["add"] == 0
    assert service.writes == []


@pytest.mark.parametrize(("configured", "code"), [(False, 0), (True, 1)])
def test_row_scoped_title_alias_disambiguates_known_catalogue(seed_cli, tmp_path, configured, code):
    """A named title alias can identify an otherwise unmatched catalogue row."""
    service, run, *_ = seed_cli
    localized = "L'Horloge de Porcelaine"
    service.add_author(rows=[catalogue(localized, work="work-glaze")])
    author_aliases = tmp_path / "authors.json"
    author_aliases.write_text('{"aliases": []}')
    title_aliases = tmp_path / "titles.json"
    title_aliases.write_text(json.dumps({"aliases": [
        {"row": ROW if configured else "eb-slate", "seed": TITLE, "catalogue": localized},
    ]}))
    result = run("diff", "--author-aliases", str(author_aliases), "--title-aliases",
                 str(title_aliases), aliases=True)
    assert result.returncode == code
    if code:
        assert f"TITLE-ALIAS {ROW} via=alias" in result.stdout
        assert f"ADD {ROW} " in result.stdout
    else:
        assert "why=book-not-in-author-catalogue" in result.stdout
    assert service.writes == []


def test_named_author_alias_reaches_the_unique_author(seed_cli, monkeypatch, tmp_path):
    """Read both alias tables from settings and use a unique author alias."""
    service, run, *_ = seed_cli
    service.lookups.clear()
    alias = "Nessa Avelune"
    service.author_lookups[alias] = [{"authorName": alias, "foreignAuthorId": "person-avelune"}]
    authors = tmp_path / "people.json"
    authors.write_text(json.dumps({"aliases": [{"seed": AUTHOR, "chaptarr": alias}]}))
    titles = tmp_path / "works.json"
    titles.write_text('{"aliases": []}')
    monkeypatch.setenv("CHAPTARR_AUTHOR_ALIASES", str(authors))
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(titles))
    result = run("diff", aliases=True)
    assert result.returncode == 1
    assert f'via=author-alias got="{alias}"' in result.stdout


@pytest.mark.parametrize("missing", ["author", "title"])
def test_missing_alias_file_fails_before_network(seed_cli, tmp_path, missing):
    """Enabled aliases require both readable, validated documents."""
    service, run, *_ = seed_cli
    paths = {kind: tmp_path / f"{kind}.json" for kind in ("author", "title")}
    paths["title" if missing == "author" else "author"].write_text('{"aliases": []}')
    result = run("diff", "--author-aliases", str(paths["author"]), "--title-aliases",
                 str(paths["title"]), aliases=True)
    assert result.returncode == 2 and "alias" in result.stderr.lower()
    assert service.requests == []


@pytest.mark.parametrize("case", ["earliest", "undated-tie", "foreign-authors", "missing-author"])
def test_book_edition_tier_writes_only_a_unique_canonical_work(seed_cli, case):
    """Ambiguity must fail before an author can be posted."""
    service, run, *_ = seed_cli
    first = candidate(work="work-gesso", ratings={"votes": 591})
    second = candidate(work="work-sienna", ratings={"votes": 591})
    if case == "earliest":
        first["releaseDate"] = "2001-04-02"
        second["releaseDate"] = "2011-07-12"
    elif case in {"foreign-authors", "missing-author"}:
        second["ratings"]["votes"] = 13
        second["author"]["foreignAuthorId"] = "person-sienna" if case == "foreign-authors" else None
    service.lookups[TITLE] = [second, first]
    service.new_catalogues[AUTHOR] = [catalogue(work="work-gesso")]
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    if case == "earliest":
        assert "collapsed fb=work-gesso" in result.stdout
        assert [(method, route) for method, route, _ in service.writes] == [
            ("POST", "author"), ("PUT", "book/monitor"),
        ]
        assert service.writes[0][2]["addOptions"]["booksToMonitor"] == ["work-gesso"]
        assert service.writes[1][2]["bookIds"] == [8301]
    else:
        assert f"UNMATCHED {ROW}" in result.stdout
        assert service.writes == []


def test_known_author_title_tie_blocks_all_monitor_requests(seed_cli):
    """A tie in the known catalogue fails closed even when book lookup was unique."""
    service, run, *_ = seed_cli
    service.add_author(rows=[
        catalogue(work="work-paste", book_id=8413), catalogue(work="work-leaf", book_id=8414),
    ])
    result = run("apply", confirmed=True)
    assert f"PENDING-AMBIGUOUS {ROW} n=2" in result.stdout
    assert result.returncode == 0 and service.writes == []
