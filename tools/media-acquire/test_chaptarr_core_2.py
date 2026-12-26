"""Regression tests for the shared Chaptarr API and matching functions."""
import json
import random

import pytest

import chaptarr_core as core
from chaptarr_core_test_support import (
    CANON, OBSCURE_EXACT, PROBE_DERIVATIVES, _marker_rows, _probe_rows, _probe_target,
    synthetic_aliases,
)


@pytest.mark.parametrize("bad_fid", [57483, None, "", "  "])
def test_load_title_aliases_rejects_non_string_foreignBookId(tmp_path, bad_fid):
    """An optional foreign book ID must be a nonempty string when supplied."""
    m = core
    bad = {"aliases": [{"row": "fixture-row-anvil", "seed": "Der Obstgarten aus Messing",
                        "catalogue": "The Orchard of Brass",
                        "foreignBookId": bad_fid}]}
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(m.AliasTableError):
        m.load_title_aliases(str(p))


def test_title_alias_stripped_parenthesised_group_matches(monkeypatch, tmp_path):
    """A trailing edition marker can match via the stripped alias tier."""
    m = core
    table = {"aliases": [{"row": "fixture-row-anvil", "seed": "Der Obstgarten aus Messing",
                          "catalogue": "The Orchard of Brass"}]}
    p = tmp_path / "titles.json"
    p.write_text(json.dumps(table), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))
    rows = [{"id": 1, "title": "The Orchard of Brass (A Penguin Classics Hardcover)"},
            {"id": 2, "title": "The Lark in Vellum"}]
    match = {"title": "Der Obstgarten aus Messing"}
    got = m.find_target(rows, None, match, "fixture-row-anvil", "Der Obstgarten aus Messing")
    assert got is not None and got["title"] == "The Orchard of Brass (A Penguin Classics Hardcover)"


def test_title_alias_stripped_subtitle_colon_matches(monkeypatch, tmp_path):
    """A colon and space can delimit a genre subtitle in the stripped alias tier."""
    m = core
    table = {"aliases": [{"row": "fixture-row-anvil", "seed": "Der Obstgarten aus Messing",
                          "catalogue": "The Orchard of Brass"}]}
    p = tmp_path / "titles.json"
    p.write_text(json.dumps(table), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))
    rows = [{"id": 1, "title": "The Orchard of Brass: A Novel"},
            {"id": 2, "title": "The Lark in Vellum"}]
    match = {"title": "Der Obstgarten aus Messing"}
    got = m.find_target(rows, None, match, "fixture-row-anvil", "Der Obstgarten aus Messing")
    assert got is not None and got["title"] == "The Orchard of Brass: A Novel"


def test_title_alias_stripped_two_rows_collision_returns_none(monkeypatch, tmp_path):
    """Two equally ranked rows with the same stripped alias title are ambiguous."""
    m = core
    table = {"aliases": [{"row": "fixture-row-anvil", "seed": "Der Obstgarten aus Messing",
                          "catalogue": "The Orchard of Brass"}]}
    p = tmp_path / "titles.json"
    p.write_text(json.dumps(table), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))
    rows = [{"id": 1, "title": "The Orchard of Brass (Hardcover)"},
            {"id": 2, "title": "The Orchard of Brass (Paperback)"}]
    match = {"title": "Der Obstgarten aus Messing"}
    got = m.find_target(rows, None, match, "fixture-row-anvil", "Der Obstgarten aus Messing")
    assert got is None


def test_title_alias_stripped_unrelated_longer_title_returns_none(monkeypatch, tmp_path):
    """A longer unrelated title fails stripped alias matching."""
    m = core
    table = {"aliases": [{"row": "fixture-row-anvil", "seed": "Der Obstgarten aus Messing",
                          "catalogue": "The Orchard of Brass"}]}
    p = tmp_path / "titles.json"
    p.write_text(json.dumps(table), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))
    rows = [{"id": 1, "title": "The Orchard of Brass Study Guide"}]
    match = {"title": "Der Obstgarten aus Messing"}
    got = m.find_target(rows, None, match, "fixture-row-anvil", "Der Obstgarten aus Messing")
    assert got is None


def test_title_alias_exact_match_preferred_over_stripped(monkeypatch, tmp_path):
    """A strong exact alias match outranks a stripped match."""
    m = core
    table = {"aliases": [{"row": "fixture-row-anvil", "seed": "Der Obstgarten aus Messing",
                          "catalogue": "The Orchard of Brass"}]}
    p = tmp_path / "titles.json"
    p.write_text(json.dumps(table), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))
    rows = [{"id": 1, "title": "The Orchard of Brass"},
            {"id": 2, "title": "The Orchard of Brass (Hardcover)"}]
    match = {"title": "Der Obstgarten aus Messing"}
    got = m.find_target(rows, None, match, "fixture-row-anvil", "Der Obstgarten aus Messing")
    assert got is not None and got["title"] == "The Orchard of Brass"


def test_strip_one_trailing_colon_space(monkeypatch, tmp_path):
    """The alias tier requires a space after the colon that introduces a subtitle."""
    m = core
    table = {"aliases": [{"row": "test-id", "seed": "Title", "catalogue": "Other"}]}
    p = tmp_path / "titles.json"
    p.write_text(json.dumps(table), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))

    rows = [{"title": "Other: Roman", "foreignBookId": 1}]
    match = {"title": "Title"}
    got = m.find_target(rows, None, match, "test-id", "Title")
    assert got is not None, "Other: Roman should match Other via stripped tier"

    rows2 = [{"title": "Other:Sub", "foreignBookId": 1}]
    match2 = {"title": "Title"}
    got2 = m.find_target(rows2, None, match2, "test-id", "Title")
    assert got2 is None, "Other:Sub should NOT match Other (no space after colon)"


def test_votes_floor_separates_low_vote_and_canonical_editions():
    """The floor separates the fixture's obscure-printing cluster from its canonical editions."""
    m = core
    exact = [r for r in _probe_rows()
             if m.norm(r["title"]) == m.norm("The Orchard of Brass")]
    assert sorted(x["foreignBookId"] for x in exact) == sorted(OBSCURE_EXACT)
    canonical = next(r for r in _probe_rows() if r["foreignBookId"] == CANON)
    assert max(map(m.row_votes, exact)) < m.EXACT_TIER_MIN_VOTES <= m.row_votes(canonical)


def test_catalogue_picks_the_canonical_edition_not_the_obscure_printing():
    got = _probe_target()
    assert got is not None and got["foreignBookId"] == CANON, got
    assert got["foreignBookId"] not in OBSCURE_EXACT


def test_catalogue_english_match_title_lands_on_the_canonical_edition_too():
    got = _probe_target(match_title="The Orchard of Brass")
    assert got is not None and got["foreignBookId"] == CANON, got


def test_catalogue_pick_is_order_independent_and_never_a_derivative():
    keys = set()
    for seed in range(12):
        perm = random.Random(seed).sample(_probe_rows(), len(_probe_rows()))
        got = _probe_target(perm)
        assert got is None or got["foreignBookId"] not in PROBE_DERIVATIVES, got
        keys.add(None if got is None else got["foreignBookId"])
    assert keys == {CANON}, keys


def test_study_guide_annotated_and_boxed_set_rows_never_win():
    m = core
    rows = _probe_rows()
    by = {r["foreignBookId"]: r for r in rows}
    assert by["gr:90131"]["ratings"]["votes"] == 700
    assert m._derivative(by["gr:90131"])
    want_exact = m.norm("The Orchard of Brass")
    want_strip = m.strip_subtitle("The Orchard of Brass")
    tiers = [r for r in rows if m.norm(r["title"]) == want_exact
             or m.strip_subtitle(r["title"]) == want_strip]
    assert {r["foreignBookId"] for r in tiers} <= set(OBSCURE_EXACT) | {CANON} | \
        {"gr:90131", "gr:90132", "gr:90133", "gr:90134"}, tiers
    assert {r["foreignBookId"] for r in tiers
            if not m._derivative(r) and m.row_votes(r) >= m.EXACT_TIER_MIN_VOTES} == {CANON}


def test_single_obscure_exact_candidate_still_resolves():
    """A sole weak exact row survives when lower tiers find no better match."""
    rows = [{"id": 1, "foreignBookId": "gr:90101", "title": "The Orchard of Brass",
             "ratings": {"votes": 1}, "releaseDate": "2031-04-23"}]
    got = _probe_target(rows, match_title="The Orchard of Brass")
    assert got is not None and got["foreignBookId"] == "gr:90101", got


def test_close_tie_in_a_tier_fails_closed():
    """Two close vote totals leave the title unresolved."""
    m = core
    assert m.CLOSE_TIE_RATIO == 0.8
    rows = [{"id": 1, "foreignBookId": "gr:1", "title": "Der Nebelhirsch",
             "ratings": {"votes": 1000}, "releaseDate": "1943-07-18"},
            {"id": 2, "foreignBookId": "hc:2", "title": "Der Nebelhirsch",
             "ratings": {"votes": 900}, "releaseDate": "1923-11-17"}]
    assert m.find_target(rows, None, {"title": "Der Nebelhirsch"}, "fixture-row-rime",
                         "Der Nebelhirsch") is None
    rows[1]["ratings"]["votes"] = 100                   # now nobody is within the band
    got = m.find_target(rows, None, {"title": "Der Nebelhirsch"}, "fixture-row-rime", "Der Nebelhirsch")
    assert got is not None and got["foreignBookId"] == "gr:1", got


def test_seed_language_breaks_a_close_band_and_nothing_else():
    """Language breaks a close vote tie between normalized titles and leaves a clear leader in place."""
    m = core
    rows = [{"id": 1, "foreignBookId": "gr:2", "title": "Große Farnpost", "ratings": {"votes": 900}},
            {"id": 2, "foreignBookId": "hc:1", "title": "Grosse Farnpost", "ratings": {"votes": 1000}}]
    got = m.find_target(rows, None, {"title": "Grosse Farnpost"}, "fixture-row-rime", "Grosse Farnpost",
                        seed_lang="de")
    assert got is not None and got["foreignBookId"] == "gr:2", got
    assert m.find_target(rows, None, {"title": "Grosse Farnpost"}, "fixture-row-rime", "Grosse Farnpost") is None
    fielded = [{"id": 1, "foreignBookId": "hc:1", "title": "Grosse Farnpost", "language": "en",
                "ratings": {"votes": 1000}},
               {"id": 2, "foreignBookId": "gr:2", "title": "Große Farnpost", "language": "de",
                "ratings": {"votes": 900}}]
    got_en = m.find_target(fielded, None, {"title": "Grosse Farnpost"}, "fixture-row-slate", "Grosse Farnpost",
                           seed_lang="en")
    assert got_en is not None and got_en["foreignBookId"] == "hc:1", got_en
    clear = [dict(rows[0], ratings={"votes": 50}), rows[1]]
    got_clear = m.find_target(clear, None, {"title": "Grosse Farnpost"}, "fixture-row-rime", "Grosse Farnpost",
                              seed_lang="de")
    assert got_clear is not None and got_clear["foreignBookId"] == "hc:1", got_clear


def test_strong_exact_tier_is_not_pushed_down_to_the_stripped_tier():
    """A strong exact row outranks a more popular candidate in the stripped tier."""
    rows = [{"id": 1, "foreignBookId": "hc:1", "title": "Der Nebelhirsch",
             "ratings": {"votes": 9000}},
            {"id": 2, "foreignBookId": "gr:2", "title": "Der Nebelhirsch: Die späten Segel",
             "ratings": {"votes": 20000}}]
    got = _probe_target(rows, match_title="Der Nebelhirsch", seed_id="fixture-row-rime")
    assert got is not None and got["foreignBookId"] == "hc:1", got


def test_weak_exact_row_is_not_demoted_to_a_different_work_with_the_same_main_title():
    """A more popular work with the same main title cannot displace a weak exact match."""
    m = core
    rows = _marker_rows(("Mondglas", 40), ("Mondglas: Der Schatten am Hafen", 3000))
    got = m.find_target(rows, None, {"title": "Mondglas"}, "fixture-row-flint", "Mondglas", seed_lang="de")
    assert got is not None and got["title"] == "Mondglas", got


def test_exact_title_beats_its_lower_voted_genre_variant():
    """The weak exact match for Der Schilfbrief outranks its lower-voted genre-marked edition."""
    m = core
    rows = _marker_rows(("Der Schilfbrief", 12), ("Der Schilfbrief: Roman", 8))
    got = m.find_target(rows, None, {"title": "Der Schilfbrief"}, "fixture-row-glass", "Der Schilfbrief",
                        seed_lang="de")
    assert got is not None and got["title"] == "Der Schilfbrief", got


def test_weak_exact_rows_lose_to_an_edition_marker_row_of_the_same_work():
    """A popular edition of the same work can displace one or several weak exact rows."""
    m = core
    one = _marker_rows(("Mondglas", 40), ("Mondglas (Hardcover Edition)", 3000))
    got = m.find_target(one, None, {"title": "Mondglas"}, "fixture-row-heather", "Mondglas", seed_lang="de")
    assert got is not None and got["title"] == "Mondglas (Hardcover Edition)", got
    two = _marker_rows(("Mondglas", 40), ("Mondglas", 30), ("Mondglas (Hardcover Edition)", 3000))
    got = m.find_target(two, None, {"title": "Mondglas"}, "fixture-row-heather", "Mondglas", seed_lang="de")
    assert got is not None and got["title"] == "Mondglas (Hardcover Edition)", got


def test_edition_marker_tail_positives_and_negatives():
    """Only recognized genre subtitles and edition suffixes qualify as edition markers."""
    m = core
    ok = m.is_edition_marker_tail
    assert m.EDITION_MARKER_PAREN_WORDS and m.EDITION_MARKER_SUBTITLES
    for tail in ("(A Penguin Classics Hardcover)", "(Hardcover)", "(Paperback)",
                 "(The Modern Library Paperback Edition)", "(Große Ausgabe)",
                 ": A Novel", ": Roman", ": Novelle", ": roman", ": A NOVEL"):
        assert ok(tail), tail
    for tail in (": Der Schatten am Hafen", ": Annotated Edition",
                 ": Restored Classics to Go Edition", ": Die späten Segel", ": Novel",
                 ": Studienausgabe", "(Illustrated)", "(SparkNotes Literature Guide)",
                 "Hardcover", "A Penguin Classics Hardcover", "Edition of Mondglas",
                 "(Tarin (Hardcover))", "(Der Schatten am Hafen (Hardcover))",
                 "(Der Schatten am Hafen (Reclam Ausgabe))",
                 "", None):
        assert not ok(tail), tail


def test_alias_tier_fallthrough_uses_the_edition_marker_rule(monkeypatch, tmp_path):
    """Alias matching can replace weak exact rows only with a qualifying edition of the same work."""
    m = core
    table = {"aliases": [{"row": "fixture-row-indigo", "seed": "Mondglas", "catalogue": "Mondglas"}]}
    p = tmp_path / "titles.json"
    p.write_text(json.dumps(table), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))
    one = _marker_rows(("Mondglas", 40), ("Mondglas: Der Schatten am Hafen", 3000))
    got = m.title_alias_target(one, "fixture-row-indigo", "Mondglas", "Mondglas", seed_lang="de")
    assert got is not None and got["title"] == "Mondglas", got
    two = _marker_rows(("Mondglas", 40), ("Mondglas", 30), ("Mondglas: Der Schatten am Hafen", 3000))
    assert m.title_alias_target(two, "fixture-row-indigo", "Mondglas", "Mondglas", seed_lang="de") is None
    three = _marker_rows(("Mondglas", 40), ("Mondglas", 30), ("Mondglas: A Novel", 3000))
    got = m.title_alias_target(three, "fixture-row-indigo", "Mondglas", "Mondglas", seed_lang="de")
    assert got is not None and got["title"] == "Mondglas: A Novel", got


def test_catalogue_canonical_hardcover_survives_the_edition_marker_rule():
    got = _probe_target()
    assert got is not None and got["foreignBookId"] == CANON, got
    got_en = _probe_target(match_title="The Orchard of Brass")
    assert got_en is not None and got_en["foreignBookId"] == CANON, got_en


def test_marker_tail_is_decided_on_the_whole_tail_not_on_any_single_parenthetical():
    """Edition matching evaluates the entire suffix, including any subtitle before an edition marker."""
    m = core
    ok = m.is_edition_marker_tail
    for tail in ("(Hardcover)", "(Hardcover) (Paperback)", "(A Penguin Classics Hardcover)",
                 ": A Novel", ": Roman", ": A Novel (Hardcover)", ": roman (Taschenbuch Ausgabe)",
                 ": Novelle (Reclam Ausgabe)"):
        assert ok(tail), tail
    for tail in (": Der Schatten am Hafen (Reclam Ausgabe)",
                 ": Der Schatten am Hafen (Hardcover)",
                 ": Die späten Segel (Paperback)",
                 "(Hardcover) : Der Schatten", "(Hardcover): Der Schatten am Hafen",
                 ": A Novel (Reclam)", ": A Novel (Hardcover) (Reclam)",
                 ": Der Schatten am Hafen", "(Illustrated)", "Hardcover", "", None,
                 "(Tarin (Hardcover))", "(Der Schatten am Hafen (Hardcover))",
                 "(Der Schatten am Hafen (Reclam Ausgabe))"):
        assert not ok(tail), tail


def test_weak_exact_row_keeps_the_work_when_a_subtitle_precedes_the_marker_parenthetical():
    """A different subtitle blocks a weak exact row from yielding to a trailing edition marker."""
    m = core
    for title in ("Mondglas: Der Schatten am Hafen (Reclam Ausgabe)",
                  "Mondglas: Der Schatten am Hafen (Hardcover)"):
        one = _marker_rows(("Mondglas", 40), (title, 3000))
        got = m.find_target(one, None, {"title": "Mondglas"}, "fixture-row-iron", "Mondglas", seed_lang="de")
        assert got is not None and got["title"] == "Mondglas", (title, got)
        two = _marker_rows(("Mondglas", 40), ("Mondglas", 30), (title, 3000))
        assert m.find_target(two, None, {"title": "Mondglas"}, "fixture-row-iron", "Mondglas",
                             seed_lang="de") is None, title


def test_weak_exact_row_still_yields_to_a_marker_parenthetical_with_no_subtitle():
    """An edition marker alone can displace weak exact rows for the same work."""
    m = core
    one = _marker_rows(("Mondglas", 40), ("Mondglas (Hardcover)", 3000))
    got = m.find_target(one, None, {"title": "Mondglas"}, "fixture-row-ivory", "Mondglas", seed_lang="de")
    assert got is not None and got["title"] == "Mondglas (Hardcover)", got
    two = _marker_rows(("Mondglas", 40), ("Mondglas", 30), ("Mondglas (Hardcover)", 3000))
    got = m.find_target(two, None, {"title": "Mondglas"}, "fixture-row-ivory", "Mondglas", seed_lang="de")
    assert got is not None and got["title"] == "Mondglas (Hardcover)", got


def test_alias_tier_tail_uses_the_same_whole_tail_rule():
    """Alias matching passes the entire stripped suffix to the edition marker rule."""
    m = core
    for title in ("Mondglas: Der Schatten am Hafen (Reclam Ausgabe)",
                  "Mondglas: Der Schatten am Hafen (Hardcover)"):
        tail = m._alias_tail({"title": title})
        assert tail.strip().lower().startswith(": der schatten"), (title, tail)
        assert not m.is_edition_marker_tail(tail), (title, tail)
    for title in ("Mondglas (Hardcover)", "Mondglas: A Novel (Hardcover)", "Mondglas: Roman (Ausgabe)"):
        assert m.is_edition_marker_tail(m._alias_tail({"title": title})), title
    assert m._alias_tail({"title": "Mondglas"}) == ""
