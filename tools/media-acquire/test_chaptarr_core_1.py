"""Regression tests for the shared Chaptarr API and matching functions."""
import json
import time
import urllib.error
import urllib.request

import pytest

import chaptarr_core as core
from chaptarr_core_test_support import (
    _StubClient, _ed, _lm, _lmr, _rec, _rows, _timeout_client, synthetic_aliases,
)


SUBTITLED_WORK = "Orchard of Tin: (Workshop Edition)—A River Press Classic"


def test_collapse_picks_the_winning_edition_not_just_any():
    m = core
    row = {"title": "Saffron Atlas", "author": "Ada Briar", "isbn": ""}
    votes = [_ed(1, "A", ratings={"votes": 10}), _ed(2, "A", ratings={"votes": 900})]
    assert m.lookup_match(_StubClient(votes), row, collapse=True)["foreignBookId"] == 2
    dates = [_ed(1, "A", releaseDate="2013-04-21"), _ed(2, "A", releaseDate="1968-07-12")]
    assert m.lookup_match(_StubClient(dates), row, collapse=True)["foreignBookId"] == 2


def test_collapse_three_way_tie_is_none():
    assert _lm([_ed(i, "A", ratings={"votes": 7}) for i in (1, 2, 3)]) is None
    assert _lm([_ed(i, "A", releaseDate="1968-07-12") for i in (1, 2, 3)]) is None


def test_collapse_mixed_missing_votes_or_dates_is_none():
    assert _lm([_ed(1, "A", ratings={"votes": 900}), _ed(2, "A")]) is None
    assert _lm([_ed(1, "A", releaseDate="1968-07-12"), _ed(2, "A")]) is None
    assert _lm([_ed(1, "A", ratings={"votes": 5}), _ed(2, "A", ratings={"votes": 5}),
                _ed(3, "A", ratings={"votes": 4}, releaseDate="1900-01-01")]) is None
    assert _lm([_ed(1, "A"), _ed(2, "A")]) is None
    assert _lm([_ed(1, "A", ratings={"votes": 5}, releaseDate=None),
                _ed(2, "A", ratings={"votes": 5}, releaseDate="1968-07-12")]) is None


def test_collapse_language_or_media_disagreement_is_none():
    v = {"votes": 10}, {"votes": 900}
    assert _lm([_ed(1, "A", ratings=v[0], language="en"),
                _ed(2, "A", ratings=v[1], language="de")]) is None
    assert _lm([_ed(1, "A", ratings=v[0], language="en"), _ed(2, "A", ratings=v[1])]) is None
    assert _lm([_ed(1, "A", ratings=v[0], mediaType="ebook"),
                _ed(2, "A", ratings=v[1], mediaType="audiobook")]) is None
    assert _lm([_ed(1, "A", ratings=v[0], language="en"),
                _ed(2, "A", ratings=v[1], language="en")])["foreignBookId"] == 2


def test_collapse_nan_votes_no_crash_and_vote_leaders_need_dates():
    nan = float("nan")
    assert _lm([_ed(1, "A", ratings={"votes": nan}), _ed(2, "A", ratings={"votes": nan})]) is None
    # votes tied at the top, dates break it; a vote-less edition never wins on date alone
    assert _lm([_ed(1, "A", ratings={"votes": 5}, releaseDate="2000-01-01"),
                _ed(2, "A", ratings={"votes": 5}, releaseDate="1968-07-12")])["foreignBookId"] == 2
    assert _lm([_ed(1, "A", ratings={"votes": 0}, releaseDate="2000-01-01"),
                _ed(2, "A", ratings={"votes": 0}, releaseDate="1968-07-12")])["foreignBookId"] == 2
    assert _lm([_ed(1, "A", ratings={"votes": 9}), _ed(2, "A", releaseDate="1968-07-12")]) is None


def test_collapse_isbn_term_and_bad_dates_stay_none():
    m = core
    row = {"title": "Saffron Atlas", "author": "Ada Briar", "isbn": "123"}
    hits = [_ed(1, "A", ratings={"votes": 10}), _ed(2, "A", ratings={"votes": 900})]

    class C:
        def req(self, method, path, body=None):
            return hits if "isbn" in path or "123" in path else []
    assert m.lookup_match(C(), row, collapse=True) is None
    assert _lm([_ed(1, "A", releaseDate="1968-7-12"), _ed(2, "A", releaseDate="1968-07-12")]) is None
    assert _lm([_ed(1, "A", ratings={"votes": 10**400}), _ed(2, "A", ratings={"votes": 5})]
               )["foreignBookId"] == 1


def test_find_target_saffron_atlas_not_saffron_atlas_sundial():
    assert core.find_target(_rows("Saffron Atlas Sundial"), "gr:1", {"title": "Saffron Atlas"}) is None


def test_find_target_subtitle_stripped_both_directions():
    m = core
    assert m.find_target(_rows("Other", "Verdigris Compass"), "gr:1",
                         {"title": "Verdigris Compass: A Novel"})["title"] == "Verdigris Compass"
    assert m.find_target(_rows("Verdigris Compass: A Novel"), "gr:1",
                         {"title": "Verdigris Compass"})["title"] == "Verdigris Compass: A Novel"
    # Sharing a stripped title is insufficient when both suffixes are unrecognized.
    assert m.find_target(_rows("Foo (Series #1)"), "gr:1", {"title": "Foo - A Tale"}) is None


def test_find_target_stripped_tier_rejects_illustrated_suffix():
    """A genre suffix qualifies for stripped matching while an illustrated suffix is rejected."""
    got = core.find_target(_rows("Verdigris Compass: A Novel", "Verdigris Compass (Illustrated)"), "gr:1",
                             {"title": "Verdigris Compass"})
    assert got is not None and got["title"] == "Verdigris Compass: A Novel", got


def test_find_target_exact_beats_stripped_and_unrelated_foreign_id():
    m = core
    assert m.find_target(_rows("Verdigris Compass: A Novel", "Verdigris Compass"), "gr:1",
                         {"title": "Verdigris Compass"})["title"] == "Verdigris Compass"
    assert m.find_target(_rows("Verdigris Compass", "Other"), "hc:1", {"title": "Verdigris Compass"})["title"] == "Verdigris Compass"


def test_subtitle_stripping_does_not_make_an_unknown_suffix_match():
    """Subtitle stripping recognizes several delimiters while matching rejects an unrecognized suffix."""
    rows = [{"id": 1, "foreignBookId": "x", "title": SUBTITLED_WORK}, {"id": 2, "foreignBookId": "y", "title": "Brass Horizon"}]
    assert core.find_target(rows, "gr:1", {"title": "Orchard of Tin"}) is None
    for t in ("Orchard of Tin — An Unfolding Fable", "Orchard of Tin–Classic", "Orchard of Tin(Penguin)"):
        assert core.strip_subtitle(t) == "orchard of tin", t


def test_find_target_exact_match_outranks_allowed_stripped_match():
    """An exact row outranks the only qualified stripped candidate."""
    one = {"id": 1, "foreignBookId": "x", "title": SUBTITLED_WORK}
    two = {"id": 2, "foreignBookId": "y", "title": "Orchard of Tin (Penguin Classics)"}
    assert core.find_target([one, two], "gr:1", {"title": "Orchard of Tin"})["id"] == 2
    exact = {"id": 3, "foreignBookId": "z", "title": "Orchard of Tin"}
    assert core.find_target([one, two, exact], "gr:1", {"title": "Orchard of Tin"})["id"] == 3


def test_tiebreak_derivative_regex_uses_word_boundaries():
    m = core
    assert not m._derivative({"title": "Saffron Atlas: Display Edition"})
    assert not m._derivative({"title": "Saffron Atlas: Notebook 1"})
    assert m._derivative({"title": "Saffron Atlas: Abridged Play"})
    assert not m._derivative({"title": "Saffron Atlas: Playlist"})
    assert not m._derivative({"title": "Saffron Atlas: Versioned"})
    assert m._derivative({"title": "Saffron Atlas (Veritas Book 10)"})


def test_relaxed_subtitle_on_lookup_side_matches_unique_work():
    m, info = _lmr([_rec("Brass Horizon: A Novel", "f1")])
    assert m["foreignBookId"] == "f1" and info["relaxed"]


def test_relaxed_subtitle_on_seed_side_matches_unique_work():
    m, _ = _lmr([_rec("Saffron Atlas", "f1", "Ada Briar")], "Saffron Atlas: Roman", "Ada Briar")
    assert m["foreignBookId"] == "f1"


def test_relaxed_leading_article_dropped_either_side():
    assert _lmr([_rec("Sparrow in the Flax", "f1")], "The Sparrow in the Flax")[0]["foreignBookId"] == "f1"
    assert _lmr([_rec("Der Nebelhirsch", "f1")], "Nebelhirsch")[0]["foreignBookId"] == "f1"


def test_relaxed_match_rejects_unrecognized_subtitles():
    """Relaxed matching can pick the only candidate with an allowed title variation."""
    m, info = _lmr([_rec("Alder Watch", "f1"), _rec("The Alder Watch: Complete", "f2")], "The Alder Watch")
    assert m is not None and m["foreignBookId"] == "f1", (m, info)
    m, _ = _lmr([_rec("Brass Horizon: A Novel", "f1"), _rec("Brass Horizon: Annotated", "f2")])
    assert m is not None and m["foreignBookId"] == "f1"


def test_relaxed_requires_exact_author_and_skips_derivatives():
    assert _lmr([_rec("Brass Horizon: A Novel", "f1", "Other Person")])[0] is None
    assert _lmr([_rec("Brass Horizon: Study Guide", "f1")])[0] is None
    assert _lmr([_rec("Orchard of Tin", "f1")])[0] is None
    assert _lmr([_rec("Brass Horizon: A Novel", None)])[0] is None
    assert _lmr([_rec("Brass Horizon: A Novel", "")])[0] is None
    assert _lmr([_rec("Brass Horizon: A Novel", "f1"), _rec("Brass Horizon (Hardcover)", None)])[0] is None


def test_relaxed_never_overrides_exact_or_ambiguous():
    m, info = _lmr([_rec("Brass Horizon", "f1"), _rec("Brass Horizon: A Novel", "f2")])
    assert m["foreignBookId"] == "f1" and "relaxed" not in info


def test_near_lists_at_most_three_titles_80_chars():
    long = "X" * 120
    _, info = _lmr([_rec(long, "f1"), _rec("B", "f2"), _rec("B", "f3"), _rec("C", "f4"), _rec("D", "f5")])
    assert info["near"] == ["X" * 79 + "\u2026", "B", "C"]


def test_relaxed_case_insensitive_on_subtitle_path():
    m, _ = _lmr([_rec("MONDGLAS: ROMAN", "f1")], "Mondglas")
    assert m["foreignBookId"] == "f1"
    assert _lmr([_rec("BOOK: SUB", "f1")], "bOoK")[0] is None
    assert _lmr([_rec("BOOK: SUB", "f1")], "book: other sub")[0] is None


def test_relaxed_mixed_valid_and_missing_fbid_fails_closed():
    for other in (None, ""):
        assert _lmr([_rec("Brass Horizon: A Novel", "f1"), _rec("Brass Horizon (Hardcover)", other)])[0] is None


def test_relaxed_match_rejects_sequel_subtitles():
    """Relaxed matching rejects sequels that share the requested work's main title."""
    m, info = _lmr([_rec("Saffron Atlas: Sundial", "f9", "Ada Briar")], "Saffron Atlas", "Ada Briar")
    assert m is None
    assert _lmr([_rec("Saffron Atlas: Sundial", "f9", "Ada Briar"),
                 _rec("Saffron Atlas: House of Reeds", "f8", "Ada Briar")], "Saffron Atlas", "Ada Briar")[0] is None


def test_get_timeout_once_then_success_retries_after_backoff(monkeypatch):
    m = core
    c, calls, sleeps = _timeout_client(m, monkeypatch, [TimeoutError("timed out"), '{"a": 1}'])
    assert c.req("GET", "author/lookup?term=Secret+Name") == {"a": 1}
    assert len(calls) == 2 and sleeps == [m.Client.RETRY_BACKOFF] and m.Client.RETRY_BACKOFF >= 1


def test_get_timeout_twice_is_one_retry_and_error_names_path_not_query(monkeypatch):
    m = core
    c, calls, sleeps = _timeout_client(m, monkeypatch, [TimeoutError("timed out")] * 2)
    with pytest.raises(m.ToolError) as ei:
        c.req("GET", "author/lookup?term=Secret+Name")
    msg = " ".join(ei.value.args[0])
    assert len(calls) == 2
    assert "TimeoutError GET /api/v1/author/lookup" in msg and "Secret" not in msg \
        and "SECRETKEY" not in msg and "term=" not in msg, msg


def test_post_and_put_timeout_never_retry(monkeypatch):
    m = core
    for method in ("POST", "PUT"):
        c, calls, sleeps = _timeout_client(m, monkeypatch, [TimeoutError("timed out"), "{}"])
        with pytest.raises(m.ToolError) as ei:
            c.req(method, "author", {"x": 1})
        assert len(calls) == 1 and sleeps == [], (method, calls)
        assert f"TimeoutError {method} /api/v1/author" in " ".join(ei.value.args[0])


def test_get_connect_timeout_wrapped_in_urlerror_is_retried(monkeypatch):
    m = core
    wrapped = urllib.error.URLError(TimeoutError("timed out"))
    seq = [wrapped, '{"ok": true}']
    calls = []

    def fake_urlopen(r, timeout=None):
        calls.append(1)
        o = seq.pop(0)
        if isinstance(o, Exception):
            raise o
        import io
        return io.BytesIO(o.encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    assert m.Client("http://x:1", "k").req("GET", "book") == {"ok": True}
    assert len(calls) == 2


def test_title_alias_is_row_scoped_and_never_fuzzy(monkeypatch, tmp_path):
    m = core
    table = {"aliases": [{"row": "fixture-row-anvil", "seed": "Der Obstgarten aus Messing",
                          "catalogue": "The Orchard of Brass"}]}
    p = tmp_path / "titles.json"
    p.write_text(json.dumps(table), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))
    rows = _rows("The Orchard of Brass", "The Lark in Vellum")
    match = {"title": "Der Obstgarten aus Messing"}
    got = m.find_target(rows, None, match, "fixture-row-anvil", "Der Obstgarten aus Messing")
    assert got is not None and got["title"] == "The Orchard of Brass"
    # another seed row never borrows this entry, an unknown title stays a miss
    assert m.find_target(rows, None, match, "fixture-row-aspen", "Der Obstgarten aus Messing") is None
    assert m.find_target(rows, None, {"title": "Frostmühle"}, "fixture-row-anvil", "Frostmühle") is None
    # two rows with the alias title: ambiguous -> None, never a guess
    two = _rows("The Orchard of Brass", "The Orchard of Brass")
    assert m.find_target(two, None, match, "fixture-row-anvil", "Der Obstgarten aus Messing") is None
    monkeypatch.setattr(m, "ALIASES_ENABLED", False)
    assert m.find_target(rows, None, match, "fixture-row-anvil", "Der Obstgarten aus Messing") is None


def test_title_alias_bad_file_raises(tmp_path):
    m = core
    (tmp_path / "bad.json").write_text("{not json")
    (tmp_path / "shape.json").write_text('{"aliases": 3}')
    for i, body in enumerate(('{"aliases": [{"seed": "Der Obstgarten aus Messing"}]}',
                              '{"aliases": ["oops"]}',
                              '{"aliases": [{"row": 5, "seed": "X", "catalogue": "Y"}]}')):
        (tmp_path / f"entry{i}.json").write_text(body)
    for name in ("bad.json", "shape.json", "entry0.json", "entry1.json",
                 "entry2.json"):
        with pytest.raises(m.AliasTableError):
            m.load_title_aliases(str(tmp_path / name))


def test_title_alias_foreignBookId_matches_by_id(monkeypatch, tmp_path):
    """An ID-only alias matches a catalogue row regardless of its title."""
    m = core
    table = {"aliases": [{"row": "fixture-row-anvil", "seed": "Der Obstgarten aus Messing",
                          "foreignBookId": "hc:90121"}]}
    p = tmp_path / "titles.json"
    p.write_text(json.dumps(table), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))
    rows = [{"id": 1, "foreignBookId": "hc:90121",
             "title": "The Orchard of Brass (A Penguin Classics Hardcover)"},
            {"id": 2, "foreignBookId": "hc:999", "title": "The Orchard of Brass"},
            {"id": 3, "foreignBookId": "hc:501", "title": "The Lark in Vellum"}]
    match = {"title": "Der Obstgarten aus Messing"}
    got = m.find_target(rows, None, match, "fixture-row-anvil", "Der Obstgarten aus Messing")
    assert got is not None and got["foreignBookId"] == "hc:90121"
    assert got["title"] == "The Orchard of Brass (A Penguin Classics Hardcover)"


def test_title_alias_foreignBookId_absent_id_returns_none(monkeypatch, tmp_path):
    """An ID-based alias fails when its ID is absent even if the catalogue title matches."""
    m = core
    table = {"aliases": [{"row": "fixture-row-anvil", "seed": "Der Obstgarten aus Messing",
                          "foreignBookId": "hc:90121"}]}
    p = tmp_path / "titles.json"
    p.write_text(json.dumps(table), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))
    rows = [{"id": 1, "foreignBookId": "hc:999", "title": "The Orchard of Brass"},
            {"id": 2, "foreignBookId": "hc:501", "title": "The Lark in Vellum"}]
    match = {"title": "Der Obstgarten aus Messing"}
    got = m.find_target(rows, None, match, "fixture-row-anvil", "Der Obstgarten aus Messing")
    assert got is None


def test_title_alias_foreignBookId_row_scoped(monkeypatch, tmp_path):
    """An ID-based alias is scoped to its seed row."""
    m = core
    table = {"aliases": [{"row": "fixture-row-anvil", "seed": "Der Obstgarten aus Messing",
                          "foreignBookId": "hc:90121"}]}
    p = tmp_path / "titles.json"
    p.write_text(json.dumps(table), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))
    rows = [{"id": 1, "foreignBookId": "hc:90121",
             "title": "The Orchard of Brass (A Penguin Classics Hardcover)"}]
    match = {"title": "Der Obstgarten aus Messing"}
    got = m.find_target(rows, None, match, "fixture-row-aspen", "Der Obstgarten aus Messing")
    assert got is None


def test_title_alias_foreignBookId_two_rows_same_id_returns_none(monkeypatch, tmp_path):
    """An ID-based alias with two matching catalogue rows is ambiguous."""
    m = core
    table = {"aliases": [{"row": "fixture-row-anvil", "seed": "Der Obstgarten aus Messing",
                          "foreignBookId": "hc:90121"}]}
    p = tmp_path / "titles.json"
    p.write_text(json.dumps(table), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))
    rows = [{"id": 1, "foreignBookId": "hc:90121", "title": "The Orchard of Brass"},
            {"id": 2, "foreignBookId": "hc:90121", "title": "The Quartz Lark"}]
    match = {"title": "Der Obstgarten aus Messing"}
    got = m.find_target(rows, None, match, "fixture-row-anvil", "Der Obstgarten aus Messing")
    assert got is None


def test_title_alias_load_requires_catalogue_or_foreignBookId(tmp_path):
    """An alias entry needs a catalogue title or a foreign book ID."""
    m = core
    bad = {"aliases": [{"row": "fixture-row-anvil", "seed": "Der Obstgarten aus Messing"}]}
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(m.AliasTableError):
        m.load_title_aliases(str(p))
    good = {"aliases": [{"row": "fixture-row-anvil", "seed": "Der Obstgarten aus Messing",
                         "foreignBookId": "hc:90121"}]}
    p2 = tmp_path / "good.json"
    p2.write_text(json.dumps(good), encoding="utf-8")
    table = m.load_title_aliases(str(p2))
    assert ("fixture-row-anvil", m.norm("Der Obstgarten aus Messing")) in table
