"""Regression tests for the shared Chaptarr API and matching functions."""
import ast
from pathlib import Path


import chaptarr_core as core
from chaptarr_core_test_support import (
    _LOOSE_KEEPS, _LOOSE_REJECTS, _assert_tier_keep, _seed_alias_table, _votes, hit,
    synthetic_aliases,
)


def test_is_omnibus_seed_prefix_slices_the_normalised_form_not_the_literal():
    """Omnibus detection handles seed prefixes whose equivalent spellings differ in length."""
    m = core
    assert m.is_omnibus("Flu\u00dffarn und Zinngrund - Der Nebelhirsch", "Flussfarn und Zinngrund")
    assert m.is_omnibus("Flussfarn und Zinngrund - Der Nebelhirsch", "Flu\u00dffarn und Zinngrund")
    assert not m.is_omnibus("Flu\u00dffarn und Zinngrund", "Flussfarn und Zinngrund")
    assert not m.is_omnibus("Flussfarn und Zinngrund", "Flu\u00dffarn und Zinngrund")
    assert not m.is_omnibus("Flu\u00dffarn und Zinngrund \u2013 Roman", "Flussfarn und Zinngrund")


def test_find_target_rejects_sharp_s_ss_omnibus_rows(monkeypatch, tmp_path):
    """An equivalent spelling of the seed prefix does not make an omnibus eligible."""
    m = core
    for seed, row in (("Flussfarn und Zinngrund", "Flu\u00dffarn und Zinngrund - Der Nebelhirsch"),
                      ("Flu\u00dffarn und Zinngrund", "Flussfarn und Zinngrund - Der Nebelhirsch")):
        assert m.find_target([_votes(row, 500)], None, {"title": seed}, "fixture-row-clay", seed,
                             seed_lang="de") is None, row
    al = _seed_alias_table(monkeypatch, tmp_path, "fixture-row-clay", "Flussfarn und Zinngrund",
                           "Flussfarn und Zinngrund")
    assert al.title_alias_target([_votes("Flu\u00dffarn und Zinngrund - Der Nebelhirsch", 500)],
                                 "fixture-row-clay", "Flussfarn und Zinngrund", "Flussfarn und Zinngrund",
                                 seed_lang="de") is None
    got = al.title_alias_target([_votes("Flu\u00dffarn und Zinngrund", 500)], "fixture-row-clay",
                                "Flussfarn und Zinngrund", "Flussfarn und Zinngrund", seed_lang="de")
    assert got is not None and got["title"] == "Flu\u00dffarn und Zinngrund", got


def test_is_omnibus_seed_prefix_needs_a_word_boundary():
    """A longer word that starts with the seed title leaves the full title subject to the omnibus rule."""
    m = core
    assert m.is_omnibus("Mondglasus - Nebelglas", "Mondglas")
    assert m.is_omnibus("Mondglasus \u2013 Nebelglas", "Mondglas")
    assert not m.is_omnibus("Mondglasus", "Mondglas")                   # kept: one work, another one
    assert not m.is_omnibus("Mondglasus: Roman", "Mondglas")


def test_find_target_rejects_a_word_boundary_escape_on_the_foreignbookid_tier():
    """A foreign ID match cannot bypass the word boundary in omnibus detection."""
    m = core
    rows = [_votes("Mondglasus - Nebelglas", 500, bid=12, fbid="hc:12")]
    assert m.find_target(rows, "hc:12", {"title": "Mondglas"}, "fixture-row-cobalt", "Mondglas",
                         seed_lang="de") is None
    # A foreign ID match also needs a title that names the same work.
    assert m.find_target([_votes("Mondglasus", 500, bid=13, fbid="hc:13")], "hc:13",
                         {"title": "Mondglas"}, "fixture-row-cobalt", "Mondglas", seed_lang="de") is None


def test_is_omnibus_genre_marker_remainder_after_a_dash_or_semicolon_is_one_work():
    """A genre marker after a subtitle delimiter or joiner does not count as another work."""
    m = core
    for one in ("Zinnvögel - Roman", "Zinnvögel - A Novel", "Zinnvögel - Novelle",
                "Der Nebelhirsch; Roman", "Zinnvögel: Roman"):
        assert not m.is_omnibus(one, "Zinnvögel" if one.startswith("Zinnvögel")
                                else "Der Nebelhirsch"), one
        assert not m.is_omnibus(one), one                          # whole-title rule agrees
    for several in ("Zinnvögel - Ader aus Kalk", "Zinnvögel - Roman - Ader aus Kalk",
                    "Der Nebelhirsch; Nebelglas"):
        assert m.is_omnibus(several, "Zinnvögel" if several.startswith("Zinnvögel")
                            else "Der Nebelhirsch"), several


def test_find_target_keeps_a_genre_marker_row_after_a_dash():
    """A dash may introduce a genre marker without making the catalogue row an omnibus."""
    m = core
    got = m.find_target([_votes("Zinnvögel - Roman", 500)], None, {"title": "Zinnvögel"},
                        "fixture-row-copper", "Zinnvögel", seed_lang="de")
    assert got is not None and got["title"] == "Zinnvögel - Roman", got
    assert m.find_target([_votes("Zinnvögel - Ader aus Kalk", 500)], None,
                         {"title": "Zinnvögel"}, "fixture-row-copper", "Zinnvögel",
                         seed_lang="de") is None


def test_stripped_tier_row_below_the_votes_floor_pends():
    """A stripped candidate with too few votes stays unresolved even when its edition marker matches."""
    m = core
    assert m.find_target([_votes("Das Glasmoor (kommentiert)", 500)], None,
                         {"title": "Das Glasmoor"}, "fixture-row-amber", "Das Glasmoor",
                         seed_lang="de") is None
    assert m.find_target([_votes("Das Glasmoor (Hardcover)", 3)], None, {"title": "Das Glasmoor"},
                         "fixture-row-amber", "Das Glasmoor", seed_lang="de") is None
    got = m.find_target([_votes("Das Glasmoor (Hardcover)", 500)], None, {"title": "Das Glasmoor"},
                        "fixture-row-amber", "Das Glasmoor", seed_lang="de")
    assert got is not None and got["foreignBookId"] == "hc:1", got


def test_alias_stripped_tier_row_below_the_votes_floor_pends(monkeypatch, tmp_path):
    """The stripped alias tier requires an allowed suffix and enough votes."""
    m = _seed_alias_table(monkeypatch, tmp_path, "fixture-row-amber", "Das Glasmoor", "Das Glasmoor")
    assert m.title_alias_target([_votes("Das Glasmoor (kommentiert)", 500)], "fixture-row-amber",
                                "Das Glasmoor", "Das Glasmoor", seed_lang="de") is None
    assert m.title_alias_target([_votes("Das Glasmoor (Hardcover)", 3)], "fixture-row-amber",
                                "Das Glasmoor", "Das Glasmoor", seed_lang="de") is None
    got = m.title_alias_target([_votes("Das Glasmoor (Hardcover)", 500)], "fixture-row-amber",
                               "Das Glasmoor", "Das Glasmoor", seed_lang="de")
    assert got is not None and got["foreignBookId"] == "hc:1", got


def test_stripped_tier_without_any_vote_evidence_still_resolves():
    """A qualifying edition with no vote evidence can still match in the stripped tier."""
    m = core
    rows = [{"id": 1, "foreignBookId": "hc:1", "title": "Das Glasmoor (Hardcover)"}]
    got = m.find_target(rows, None, {"title": "Das Glasmoor"}, "fixture-row-amber", "Das Glasmoor",
                        seed_lang="de")
    assert got is not None and got["foreignBookId"] == "hc:1", got
    assert m.tier_floor(rows) is None
    assert m.tier_floor([_votes("Das Glasmoor (Hardcover)", 3)]) == m.EXACT_TIER_MIN_VOTES


def test_add_payload_audiobook_lane_sends_only_audiobook_monitored():
    m = core
    ctx = {"qualityProfileId": 2, "metadataProfileId": 1, "rootFolderPath": "/a"}
    p = m.build_add_payload({"authorName": "A", "foreignAuthorId": "x"}, ctx, None, "b1",
                            media="audiobook")
    assert p["audiobookMonitored"] is False and p["monitored"] is False
    assert not [k for k in p if k.lower().startswith("ebook")]


def test_loose_title_ok_is_a_whitelist_of_edition_and_genre_remainders():
    """Loose title matching accepts only equivalent titles and recognized edition or genre remainders."""
    m = core
    for row, key in _LOOSE_REJECTS:
        assert not m.loose_title_ok(row, key), (row, key)
    for row, key in _LOOSE_KEEPS:
        assert m.loose_title_ok(row, key), (row, key)
    # Most of these rows also need the edition-marker check to rule them out.
    escapes = [r for r, s in _LOOSE_REJECTS if not m.is_omnibus(r, s)]
    assert len(escapes) == 8, escapes
    # a row SHORTER than the tier's title (the stripped tier's other direction) is judged the same
    assert m.loose_title_ok("Mondglas", "Mondglas: Roman")
    assert m.loose_title_ok("Mondglas", "Mondglas (Hardcover)")
    assert not m.loose_title_ok("Mondglas", "Mondglas: Der Schatten am Hafen")
    # a remainder with no work in it at all is nothing, and a word-boundary prefix is not a prefix
    assert m.loose_title_ok("Mondglas.", "Mondglas")
    assert m.loose_title_ok("Mondglas -", "Mondglas")
    assert not m.loose_title_ok("Mondglasus", "Mondglas")
    assert not m.loose_title_ok("Mondglas II", "Mondglas")
    assert not m.loose_title_ok("Mondglas", "")            # nothing to compare against -> not accepted


def test_find_target_stripped_tier_rejects_every_non_marker_remainder():
    """An unrecognized remainder makes even a popular sole candidate ineligible in the stripped tier."""
    m = core
    for row, seed in _LOOSE_REJECTS:
        assert m.find_target([_votes(row, 500)], None, {"title": seed}, "fixture-row-coral", seed,
                             seed_lang="de") is None, row
    for row, seed in _LOOSE_KEEPS:
        got = m.find_target([_votes(row, 500)], None, {"title": seed}, "fixture-row-coral", seed,
                            seed_lang="de")
        _assert_tier_keep(got, row, seed)


def test_find_target_fbid_tier_does_not_return_a_row_it_cannot_name():
    """A foreign ID match still needs a compatible title and an eligible sibling can match instead."""
    m = core
    for row, seed in _LOOSE_REJECTS:
        rows = [_votes(row, 500, bid=41, fbid="hc:41")]
        assert m.find_target(rows, "hc:41", {"title": seed}, "fixture-row-elm", seed,
                             seed_lang="de") is None, row
    for row, seed in _LOOSE_KEEPS:
        got = m.find_target([_votes(row, 500, bid=42, fbid="hc:42")], "hc:42",
                            {"title": seed}, "fixture-row-elm", seed, seed_lang="de")
        assert got is not None and got["title"] == row, (row, got)
    # the fall-through is a real fall-through: a whitelisted sibling below still gets picked
    got = m.find_target([_votes("Zinnvögel - Elda", 500, bid=43, fbid="hc:43"),
                         _votes("Zinnvögel: Roman", 500, bid=44, fbid="hc:44")], "hc:43",
                        {"title": "Zinnvögel"}, "fixture-row-elm", "Zinnvögel", seed_lang="de")
    assert got is not None and got["title"] == "Zinnvögel: Roman", got


def test_title_alias_stripped_tier_rejects_every_non_marker_remainder(monkeypatch, tmp_path):
    """The stripped alias tier compares allowed suffixes against the catalogue title in the alias."""
    for row, seed in _LOOSE_REJECTS:
        m = _seed_alias_table(monkeypatch, tmp_path, "fixture-row-fern", seed, seed)
        assert m.title_alias_target([_votes(row, 500)], "fixture-row-fern", seed, seed,
                                    seed_lang="de") is None, row
    for row, seed in _LOOSE_KEEPS:
        m = _seed_alias_table(monkeypatch, tmp_path, "fixture-row-fern", seed, seed)
        got = m.title_alias_target([_votes(row, 500)], "fixture-row-fern", seed, seed, seed_lang="de")
        _assert_tier_keep(got, row, seed)


def test_relaxed_hit_rejects_every_non_marker_remainder():
    """Relaxed matching rejects unrecognized title remainders."""
    m = core
    for row, seed in _LOOSE_REJECTS:
        assert m.relaxed_hit([hit(row, "A. Author", "hc:61")],
                             {"title": seed, "author": "A. Author"}) is None, row
    for row, seed in _LOOSE_KEEPS:
        one = [hit(row, "A. Author", "hc:62")]
        _assert_tier_keep(m.relaxed_hit(one, {"title": seed, "author": "A. Author"}), row, seed)
    assert m.relaxed_hit([hit("Sparrow in the Flax", "E. J. Pennant", "hc:63")],
                         {"title": "The Sparrow in the Flax",
                          "author": "E. J. Pennant"})["foreignBookId"] == "hc:63"
    assert m.relaxed_hit([hit("Der Nebelhirsch", "Iona Venn", "hc:64")],
                         {"title": "Nebelhirsch", "author": "Iona Venn"})["foreignBookId"] == \
        "hc:64"


def test_no_unpaged_book_get_anywhere_in_core():
    """Every GET of the book collection supplies an author ID."""
    paths = sorted(Path(__file__).parent.glob("chaptarr_*.py"))
    tree = ast.Module(body=[node for path in paths if not path.stem.endswith("_test_support")
                            for node in ast.parse(path.read_text(encoding="utf-8")).body])
    assert Path(core.__file__) in paths
    assert callable(core.find_target)
    bad = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "req" and len(n.args) >= 2
                and isinstance(n.args[0], ast.Constant) and n.args[0].value == "GET"):
            continue
        arg = n.args[1]
        if isinstance(arg, ast.Constant):
            path = arg.value
        elif isinstance(arg, ast.JoinedStr):
            path = "".join(v.value for v in arg.values if isinstance(v, ast.Constant))
        else:
            continue
        if path.split("?")[0].strip("/") == "book" and "authorId" not in path:
            bad.append(path)
    assert bad == [], f"unpaged GET /book in core: {bad}"
