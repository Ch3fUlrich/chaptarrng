"""Edition collapse and catalogue ambiguity."""
import chaptarr_core as core
from chaptarr_core_test_support import _ed, _lm, _marker_rows, _votes, synthetic_aliases


def test_collapse_invalid_dates_and_negative_votes_fail_closed():
    assert _lm([_ed(1, "A", releaseDate="1968-13-12"), _ed(2, "A", releaseDate="1970-01-01")]) is None
    assert _lm([_ed(1, "A", ratings={"votes": -5}), _ed(2, "A", ratings={"votes": -9})]) is None


def test_collapse_mixed_votes_all_dated_is_none():
    assert _lm([_ed(1, "A", ratings={"votes": 900}, releaseDate="2000-01-01"),
                _ed(2, "A", releaseDate="1968-07-12")]) is None
    assert _lm([_ed(1, "A", ratings={"votes": -3}, releaseDate="2000-01-01"),
                _ed(2, "A", ratings={"votes": 50}, releaseDate="1968-07-12")]) is None


def test_collapse_is_opt_in_book_path_stays_ambiguous():
    hits = [_ed(1, "A", ratings={"votes": 10}), _ed(2, "A", ratings={"votes": 900})]
    assert _lm(hits, collapse=False) is None
    assert _lm(hits)["foreignBookId"] == 2


def test_collapse_does_not_merge_subtitle_volumes():
    hits = [dict(_ed(1, "A", ratings={"votes": 10}), title="Saffron Atlas: Book 1"),
            dict(_ed(2, "A", ratings={"votes": 900}), title="Saffron Atlas: Book 2")]
    assert _lm(hits) is None


def test_several_weak_exact_rows_without_an_edition_marker_fail_closed():
    rows = _marker_rows(("Mondglas", 40), ("Mondglas", 30),
                        ("Mondglas: Der Schatten am Hafen", 3000))
    assert core.find_target(rows, None, {"title": "Mondglas"}, "row-1", "Mondglas",
                            seed_lang="de") is None


def test_rejected_omnibus_does_not_break_an_edition_tie():
    rows = [_votes("Der Nebelhirsch (Hardcover)", 500, bid=1),
            _votes("Der Nebelhirsch (Paperback)", 500, bid=2),
            _votes("Der Nebelhirsch – Nebelglas", 500, bid=3)]
    assert core.find_target(rows, None, {"title": "Der Nebelhirsch"}, "row-2", "Der Nebelhirsch",
                            seed_lang="de") is None
