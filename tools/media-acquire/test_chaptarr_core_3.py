"""Regression tests for the shared Chaptarr API and matching functions."""

import pytest

import chaptarr_core as core
from chaptarr_core_test_support import (
    _MARKER_ALIAS_ROW, _MARKER_BATTERY, _NESTED_NEGATIVES, _alias_mondglas, _marker_rows,
    _seed_alias_table, _votes, hit, synthetic_aliases,
)


def test_edition_marker_word_is_matched_as_a_whole_word():
    """A parenthesized edition marker must appear as a whole word among allowed words and punctuation."""
    ok = core.is_edition_marker_tail
    for tail in ("(Classicsmith)", "(Editions)", "(Hardcovers)", "(Collector's Item)",
                 "(Revision)", "(Annotated)", "(Illustrated)", "(Special Edition)",
                 "(Hardcover Deluxe)", "(Reclam)", "(Penguin)", "(Taschenbuch)", "()",
                 "(Der Schatten am Hafen: Ausgabe)", "(Hardcover; Reclam)",
                 "(Penguin, Reclam)"):
        assert not ok(tail), tail
    for tail in ("(Classics)", "(Hardcover)", "(Paperback)", "(Edition)", "(Collector)",
                 "(Ausgabe)", "(Reclam Ausgabe)", "(Taschenbuch Ausgabe)",
                 "(A Penguin Classics Hardcover)"):
        assert ok(tail), tail


def test_edition_marker_tail_strips_trailing_terminal_punctuation():
    """Trailing punctuation and whitespace do not change a subtitle's genre marker."""
    ok = core.is_edition_marker_tail
    for tail in (": Roman.", ": roman.", ": A Novel.", ": Novelle.", ": Roman ."):
        assert ok(tail), tail
    assert not ok(": Der Schatten am Hafen.")
    assert not ok(": Novel.")


def test_alias_tail_splits_on_the_same_delimiters_as_title_cut():
    """Alias suffix extraction recognizes the same title delimiters as the shared parser."""
    m = core
    assert m._alias_tail({"title": "Mondglas - Reclam"}) == "- Reclam"
    assert not m.is_edition_marker_tail(m._alias_tail({"title": "Mondglas - Reclam"}))
    assert m._alias_tail({"title": "Mondglas — Ausgabe"}) == "— Ausgabe"      # em dash
    assert m._alias_tail({"title": "Mondglas – Ausgabe"}) == "– Ausgabe"       # en dash
    assert m._alias_tail({"title": "Mondglas: Roman"}) == ": Roman"
    assert m._alias_tail({"title": "Mondglas"}) == ""
    assert m.is_edition_marker_tail(m._alias_tail({"title": "Mondglas: Roman."}))


def test_find_target_whole_word_marker_rejects_bogus_editions():
    """Unrecognized parentheticals do not displace a weak exact catalogue match."""
    m = core
    for bogus in ("Mondglas (Classicsmith)", "Mondglas (Der Schatten am Hafen: Ausgabe)",
                  "Mondglas (Revision)"):
        rows = _marker_rows(("Mondglas", 40), (bogus, 3000))
        got = m.find_target(rows, None, {"title": "Mondglas"}, "fixture-row-jade", "Mondglas", seed_lang="de")
        assert got is not None and got["title"] == "Mondglas", (bogus, got)
        two = _marker_rows(("Mondglas", 40), ("Mondglas", 30), (bogus, 3000))
        assert m.find_target(two, None, {"title": "Mondglas"}, "fixture-row-jade", "Mondglas",
                             seed_lang="de") is None, bogus


def test_find_target_accepts_legitimate_and_uppercase_markers():
    """Edition markers match across case differences and accept a genre subtitle with a final period."""
    m = core
    for legit in ("Mondglas (Reclam Ausgabe)", "Mondglas (Hardcover)", "MONDGLAS (HARDCOVER)",
                  "Mondglas (A Penguin Classics Hardcover)"):
        rows = _marker_rows(("Mondglas", 40), (legit, 3000))
        got = m.find_target(rows, None, {"title": "Mondglas"}, "fixture-row-kelp", "Mondglas", seed_lang="de")
        assert got is not None and got["title"] == legit, (legit, got)
    rows = _marker_rows(("Mondglas", 40), ("Mondglas: Roman.", 3000))
    got = m.find_target(rows, None, {"title": "Mondglas"}, "fixture-row-kelp", "Mondglas", seed_lang="de")
    assert got is not None and got["title"] == "Mondglas: Roman.", got


def test_alias_tier_whole_word_marker_same_cases(monkeypatch, tmp_path):
    """Alias matching lets genuine edition markers displace a weak exact row."""
    m = _seed_alias_table(monkeypatch, tmp_path, "fixture-row-larch", "Mondglas", "Mondglas")
    for bogus in ("Mondglas (Classicsmith)", "Mondglas (Der Schatten am Hafen: Ausgabe)",
                  "Mondglas (Revision)"):
        rows = _marker_rows(("Mondglas", 40), (bogus, 3000))
        got = m.title_alias_target(rows, "fixture-row-larch", "Mondglas", "Mondglas", seed_lang="de")
        assert got is not None and got["title"] == "Mondglas", (bogus, got)
    for legit in ("Mondglas (Reclam Ausgabe)", "Mondglas (Hardcover)"):
        rows = _marker_rows(("Mondglas", 40), (legit, 3000))
        got = m.title_alias_target(rows, "fixture-row-larch", "Mondglas", "Mondglas", seed_lang="de")
        assert got is not None and got["title"] == legit, (legit, got)
    rows = _marker_rows(("Mondglas", 40), ("Mondglas: Roman.", 3000))
    got = m.title_alias_target(rows, "fixture-row-larch", "Mondglas", "Mondglas", seed_lang="de")
    assert got is not None and got["title"] == "Mondglas: Roman.", got


def test_nested_unresolvable_group_stays_a_fail_safe():
    """A nested volume description does not qualify as an edition marker."""
    m = core
    assert not m.is_edition_marker_tail("Penguin Classics (Vol. 1)")
    rows = _marker_rows(("Mondglas", 40), ("Mondglas: Penguin Classics (Vol. 1)", 3000))
    got = m.find_target(rows, None, {"title": "Mondglas"}, "fixture-row-linen", "Mondglas", seed_lang="de")
    assert got is not None and got["title"] == "Mondglas", got


def test_nested_wrapper_is_never_an_edition_marker_at_the_rule():
    """Nested parentheses disqualify an edition suffix."""
    ok = core.is_edition_marker_tail
    for tail in ("(Der Schatten am Hafen (Hardcover))",
                 "(Der Schatten am Hafen (Reclam Ausgabe))",
                 "(Tarin (Hardcover))", "(A (Hardcover)) (Paperback)"):
        assert not ok(tail), tail


def test_nested_wrapper_is_never_an_edition_marker_at_the_alias_tier():
    """The alias tier rejects nested edition suffixes."""
    m = core
    for title in _NESTED_NEGATIVES:
        tail = m._alias_tail({"title": title})
        assert tail.startswith("("), (title, tail)
        assert not m.is_edition_marker_tail(tail), (title, tail)


def test_find_target_never_demotes_mondglas_to_a_nested_wrapper_row():
    """A nested suffix cannot displace weak exact matches or resolve their ambiguity."""
    m = core
    for title in _NESTED_NEGATIVES:
        one = _marker_rows(("Mondglas", 40), (title, 3000))
        got = m.find_target(one, None, {"title": "Mondglas"}, "fixture-row-moss", "Mondglas", seed_lang="de")
        assert got is not None and got["title"] == "Mondglas", (title, got)
        two = _marker_rows(("Mondglas", 40), ("Mondglas", 30), (title, 3000))
        assert m.find_target(two, None, {"title": "Mondglas"}, "fixture-row-moss", "Mondglas",
                             seed_lang="de") is None, title


def test_flat_marker_tail_still_wins_against_a_nested_wrapper_tail():
    """A flat edition marker can displace a weak exact row while its nested form cannot."""
    m = core
    rows = _marker_rows(("Mondglas", 40), ("Mondglas (Hardcover)", 3000))
    got = m.find_target(rows, None, {"title": "Mondglas"}, "fixture-row-opal", "Mondglas", seed_lang="de")
    assert got is not None and got["title"] == "Mondglas (Hardcover)", got
    rows = _marker_rows(("Mondglas", 40), ("Mondglas (Tarin (Hardcover))", 3000))
    got = m.find_target(rows, None, {"title": "Mondglas"}, "fixture-row-opal", "Mondglas", seed_lang="de")
    assert got is not None and got["title"] == "Mondglas", got


@pytest.mark.parametrize("title", (
    "Mondglas: Roman (Taschenbuch Ausgabe)",
    "Mondglas (Hardcover) (Reclam Ausgabe)",
    "Mondglas: Novelle (Ausgabe)",
))
def test_alias_tier_demotes_to_the_same_marker_rows_find_target_does(monkeypatch, tmp_path, title):
    """Alias and direct matching both select the more popular edition of the same work."""
    m = _alias_mondglas(monkeypatch, tmp_path)
    rows = _marker_rows(("Mondglas", 40), (title, 3000))
    got_ft = m.find_target(rows, None, {"title": "Mondglas"}, _MARKER_ALIAS_ROW, "Mondglas", seed_lang="de")
    got_al = m.title_alias_target(rows, _MARKER_ALIAS_ROW, "Mondglas", "Mondglas", seed_lang="de")
    assert got_ft is not None and got_ft["title"] == title, got_ft
    assert got_al is not None and got_al["title"] == title, (title, got_al)


@pytest.mark.parametrize("title", _MARKER_BATTERY)
def test_alias_and_find_target_marker_parity_single_weak(monkeypatch, tmp_path, title):
    """Alias and direct matching agree across the suffix cases with one weak exact row."""
    m = _alias_mondglas(monkeypatch, tmp_path)
    rows = _marker_rows(("Mondglas", 40), (title, 3000))
    got_ft = m.find_target(rows, None, {"title": "Mondglas"}, _MARKER_ALIAS_ROW, "Mondglas", seed_lang="de")
    got_al = m.title_alias_target(rows, _MARKER_ALIAS_ROW, "Mondglas", "Mondglas", seed_lang="de")
    assert (got_ft or {}).get("title") == (got_al or {}).get("title"), (title, got_ft, got_al)


@pytest.mark.parametrize("title", _MARKER_BATTERY)
def test_alias_and_find_target_marker_parity_two_weak(monkeypatch, tmp_path, title):
    """Alias and direct matching agree across the suffix cases with two weak exact rows."""
    m = _alias_mondglas(monkeypatch, tmp_path)
    rows = _marker_rows(("Mondglas", 40), ("Mondglas", 30), (title, 3000))
    got_ft = m.find_target(rows, None, {"title": "Mondglas"}, _MARKER_ALIAS_ROW, "Mondglas", seed_lang="de")
    got_al = m.title_alias_target(rows, _MARKER_ALIAS_ROW, "Mondglas", "Mondglas", seed_lang="de")
    assert (got_ft or {}).get("title") == (got_al or {}).get("title"), (title, got_ft, got_al)


def test_marker_digits_are_tokenised_away_so_numbered_editions_are_the_same_work(monkeypatch, tmp_path):
    """Digits beside edition marker words do not change the work they identify."""
    m = _alias_mondglas(monkeypatch, tmp_path)
    for title in ("Mondglas (Hardcover2)", "Mondglas (Edition 2)"):
        assert m.is_edition_marker_tail(m._subtitle_tail({"title": title})), title
        assert m.is_edition_marker_tail(m._alias_tail({"title": title})), title
        rows = _marker_rows(("Mondglas", 40), (title, 3000))
        got_ft = m.find_target(rows, None, {"title": "Mondglas"}, _MARKER_ALIAS_ROW, "Mondglas",
                               seed_lang="de")
        got_al = m.title_alias_target(rows, _MARKER_ALIAS_ROW, "Mondglas", "Mondglas", seed_lang="de")
        assert got_ft is not None and got_ft["title"] == title, (title, got_ft)
        assert got_al is not None and got_al["title"] == title, (title, got_al)


def test_is_omnibus_names_multi_work_titles_only():
    """Only joiners separating multiple works make a title an omnibus."""
    m = core
    for omnibus in ("Der Nebelhirsch - Nebelglas - Silberfarn",
                    "Der Nebelhirsch / Kranichschnee",
                    "Der kupferne Drache / Das Siegel Frost / Wind aus Eisen und Rauch aus Zinn",
                    "Chronik der blauen Salzwüste; Briefe aus einer fernen gläsernen Hafenstadt",
                    "Lanterns in Ash & Through the Silver Door"):
        assert m.is_omnibus(omnibus), omnibus
    for one_work in ("Der Nebelhirsch", "Der Nebelhirsch: Roman", "Der Nebelhirsch (Hardcover)",
                     "Kelp-Whale", "Die Uhr aus Farn - Band 3", "Mondglas - Reclam Ausgabe",
                     "Mondglas I und II", "Mondglas: Der Schatten am Hafen", "", None):
        assert not m.is_omnibus(one_work), one_work


def test_find_target_never_picks_an_omnibus_row_in_the_stripped_tier():
    """Stripped matching rejects an omnibus and still accepts a single work with a genre subtitle."""
    m = core
    assert m.find_target([_votes("Der Nebelhirsch - Nebelglas - Silberfarn", 500)], None,
                         {"title": "Der Nebelhirsch"}, "fixture-row-aspen", "Der Nebelhirsch",
                         seed_lang="de") is None
    got = m.find_target([_votes("Der Nebelhirsch: Roman", 500)], None,
                        {"title": "Der Nebelhirsch"}, "fixture-row-aspen", "Der Nebelhirsch",
                        seed_lang="de")
    assert got is not None and got["title"] == "Der Nebelhirsch: Roman", got


def test_find_target_never_picks_an_omnibus_row_on_the_foreignbookid_tier():
    """A matching foreign book ID cannot make an omnibus eligible."""
    m = core
    rows = [_votes("Der Nebelhirsch - Nebelglas - Silberfarn", 500, bid=9, fbid="hc:9")]
    assert m.find_target(rows, "hc:9", {"title": "Der Nebelhirsch"}, "fixture-row-aspen",
                         "Der Nebelhirsch", seed_lang="de") is None


def test_title_alias_tier_never_picks_an_omnibus_row(monkeypatch, tmp_path):
    """A shared main title cannot make an omnibus eligible for alias matching."""
    m = _seed_alias_table(monkeypatch, tmp_path, "fixture-row-aspen", "Der Nebelhirsch", "Der Nebelhirsch")
    assert m.title_alias_target([_votes("Der Nebelhirsch - Kranichschnee", 500)], "fixture-row-aspen",
                                "Der Nebelhirsch", "Der Nebelhirsch", seed_lang="de") is None
    got = m.title_alias_target([_votes("Der Nebelhirsch: Roman", 500)], "fixture-row-aspen",
                               "Der Nebelhirsch", "Der Nebelhirsch", seed_lang="de")
    assert got is not None and got["title"] == "Der Nebelhirsch: Roman", got


def test_relaxed_hit_never_returns_an_omnibus_result():
    """Relaxed matching accepts a single work with a genre subtitle and filters out omnibuses."""
    m = core
    row = {"title": "Der Nebelhirsch", "author": "Iona Venn"}
    assert m.relaxed_hit([hit("Der Nebelhirsch - Nebelglas - Silberfarn", "Iona Venn",
                              "hc:77")], row) is None
    single = [hit("Der Nebelhirsch: Roman", "Iona Venn", "hc:78")]
    assert m.relaxed_hit(single, row) is single[0]


def test_is_omnibus_with_seed_title_excludes_the_seed_match():
    """Omnibus detection looks for additional works after a known seed title."""
    m = core
    assert not m.is_omnibus("Kupfer und Samt", "Kupfer und Samt")
    assert not m.is_omnibus("Flußfarn und Zinngrund", "Flußfarn und Zinngrund")
    assert not m.is_omnibus("Nebel und Kreide", "Nebel und Kreide")
    assert not m.is_omnibus("Rune und Lotte", "Rune und Lotte")
    assert not m.is_omnibus("Nebel und Kreide: Roman", "Nebel und Kreide")
    assert not m.is_omnibus("Kupfer und Samt (Reclam Ausgabe)", "Kupfer und Samt")
    assert m.is_omnibus("Rune und Lotte / Harfensteg / Farnmond", "Rune und Lotte")
    assert m.is_omnibus("Der Nebelhirsch - Nebelglas - Silberfarn", "Der Nebelhirsch")
    assert m.is_omnibus("Kupfer und Samt - Abend aus Zinn", "Kupfer und Samt")
    assert m.is_omnibus("Der Nebelhirsch - Nebelglas - Silberfarn", None)


def test_find_target_picks_exact_row_for_seed_with_joiner():
    """An exact seed title containing a joiner is eligible as a single work."""
    m = core
    got = m.find_target([_votes("Kupfer und Samt", 500)], None, {"title": "Kupfer und Samt"},
                        "fixture-row-bell", "Kupfer und Samt", seed_lang="de")
    assert got is not None and got["title"] == "Kupfer und Samt", got
    got = m.find_target([_votes("Flußfarn und Zinngrund", 50)], None,
                        {"title": "Flußfarn und Zinngrund"}, "fixture-row-birch", "Flußfarn und Zinngrund",
                        seed_lang="de")
    assert got is not None and got["title"] == "Flußfarn und Zinngrund", got
    assert m.find_target([_votes("Rune und Lotte / Harfensteg / Farnmond", 500)], None,
                         {"title": "Rune und Lotte"}, "fixture-row-brass", "Rune und Lotte",
                         seed_lang="de") is None


def test_find_target_picks_sole_exact_row_under_votes_floor_for_seed_with_joiner():
    """A sole exact seed title containing a joiner can match below the votes floor."""
    m = core
    got = m.find_target([_votes("Kupfer und Samt", 3)], None, {"title": "Kupfer und Samt"},
                        "fixture-row-cedar", "Kupfer und Samt", seed_lang="de")
    assert got is not None and got["title"] == "Kupfer und Samt", got


def test_title_alias_tier_picks_exact_row_for_seed_with_joiner(monkeypatch, tmp_path):
    """Alias matching accepts the exact seed title even when that title contains a joiner."""
    m = _seed_alias_table(monkeypatch, tmp_path, "fixture-row-chalk", "Kupfer und Samt",
                          "Kupfer und Samt")
    got = m.title_alias_target([_votes("Kupfer und Samt", 500)], "fixture-row-chalk",
                               "Kupfer und Samt", "Kupfer und Samt", seed_lang="de")
    assert got is not None and got["title"] == "Kupfer und Samt", got
    assert m.title_alias_target([_votes("Kupfer und Samt - Abend aus Zinn", 500)], "fixture-row-chalk",
                                "Kupfer und Samt", "Kupfer und Samt", seed_lang="de") is None


def test_relaxed_hit_returns_single_work_result_for_seed_with_joiner():
    """Relaxed matching accepts a seed title with a joiner and rejects a row that adds another work."""
    m = core
    row = {"title": "Nebel und Kreide", "author": "Miro Flint"}
    single = [hit("Nebel und Kreide: Roman", "Miro Flint", "hc:80")]
    assert m.relaxed_hit(single, row) is single[0]
    row2 = {"title": "Rune und Lotte", "author": "Mara Ash"}
    assert m.relaxed_hit([hit("Rune und Lotte / Harfensteg / Farnmond", "Mara Ash",
                              "hc:81")], row2) is None


def test_is_omnibus_cuts_the_seed_prefix_on_en_and_em_dashes():
    """En and em dashes separate added works while still allowing a lone genre marker."""
    m = core
    for dash in ("\u2013", "\u2014"):
        row = f"Der Nebelhirsch {dash} Nebelglas"
        assert m.is_omnibus(row, "Der Nebelhirsch"), repr(row)
        assert m.is_omnibus(row), repr(row)                       # no seed: whole-title rule
        assert m.is_omnibus(f"Der Nebelhirsch {dash} Nebelglas {dash} Silberfarn",
                            "Der Nebelhirsch"), dash
        assert not m.is_omnibus(f"Zinnvögel {dash} Roman", "Zinnvögel"), dash
        assert not m.is_omnibus(f"Der Nebelhirsch {dash} Roman"), dash


def test_find_target_and_alias_tier_reject_en_and_em_dash_omnibus_rows(monkeypatch, tmp_path):
    """Direct and alias matching both reject omnibuses whose works are separated by an en or em dash."""
    m = core
    for dash in ("\u2013", "\u2014"):
        rows = [_votes(f"Der Nebelhirsch {dash} Nebelglas", 500)]
        assert m.find_target(rows, None, {"title": "Der Nebelhirsch"}, "fixture-row-cinder",
                             "Der Nebelhirsch", seed_lang="de") is None, repr(dash)
    al = _seed_alias_table(monkeypatch, tmp_path, "fixture-row-cinder", "Der Nebelhirsch",
                           "Der Nebelhirsch")
    assert al.title_alias_target([_votes("Der Nebelhirsch \u2013 Nebelglas", 500)], "fixture-row-cinder",
                                 "Der Nebelhirsch", "Der Nebelhirsch", seed_lang="de") is None
    got = al.title_alias_target([_votes("Der Nebelhirsch \u2013 Roman", 500)], "fixture-row-cinder",
                                "Der Nebelhirsch", "Der Nebelhirsch", seed_lang="de")
    assert got is not None and got["title"] == "Der Nebelhirsch \u2013 Roman", got
