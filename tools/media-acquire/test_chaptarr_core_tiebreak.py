"""Tie-breaking tests with synthetic catalogue and alias entries."""
import random

import chaptarr_core as core



PLAIN_TIE_IDS = ["gr:90101", "gr:90102", "gr:90103"]
DERIVATIVE_IDS = ["gr:90131", "gr:90132"]


def _fixture_rows():
    title = "The Orchard of Brass"
    entries = [
        *((fid, title) for fid in PLAIN_TIE_IDS),
        ("hc:90111", title + " (Hardcover)"),
        (DERIVATIVE_IDS[0], title + " (Study Guide)"),
        (DERIVATIVE_IDS[1], title + ": Annotated Edition"),
    ]
    return [{"foreignBookId": fid, "title": t} for fid, t in entries]


def _probe(rows, monkeypatch):
    seed = "Der Obstgarten aus Messing"
    _install_alias_table(monkeypatch, [_alias_entry("fixture-row-anvil", seed, "The Orchard of Brass")])
    return core.title_alias_target(rows, "fixture-row-anvil", seed, seed)


def _alias_entry(row, seed, catalogue):
    """Build a minimal title-alias table entry (catalogue-title form)."""
    return {"row": row, "seed": seed, "catalogue": catalogue}


def _install_alias_table(monkeypatch, entries):
    """Replace load_title_aliases with a function returning the given entries."""
    def fake_load(path=None):
        table = {}
        for e in entries:
            table[(e["row"], core.norm(e["seed"]))] = (e["catalogue"], e)
        return table
    monkeypatch.setattr(core, "load_title_aliases", fake_load)
    monkeypatch.setattr(core, "ALIASES_ENABLED", True)


def _rows(titles_with_votes):
    """Synthetic neutral rows: id auto, title + ratings.votes, without catalogue captures."""
    return [{"id": i, "title": t, "ratings": {"votes": v}}
            for i, (t, v) in enumerate(titles_with_votes)]


def test_alias_exact_tier_gt1_picks_highest_votes(monkeypatch, capsys):
    """The exact alias tier picks a clear leader by votes."""
    rows = _rows([("Die Kupferfähre", 10), ("Die Kupferfähre", 500), ("Die Kupferfähre", 50)])
    _install_alias_table(monkeypatch, [_alias_entry("fixture-row-anvil", "Die Kupferfähre", "Die Kupferfähre")])
    got = core.title_alias_target(rows, "fixture-row-anvil", "Die Kupferfähre", "Die Kupferfähre")
    assert got is not None
    assert got["ratings"]["votes"] == 500
    out = capsys.readouterr().out
    assert f"TIEBREAK fixture-row-anvil picked=Die Kupferfähre" in out
    assert "rule=votes" in out
    assert "TITLE-ALIAS fixture-row-anvil via=alias" in out


def test_alias_exact_tier_deterministic_across_input_order(monkeypatch):
    """Permuting exact alias candidates leaves the winner unchanged."""
    base = [("Die Kupferfähre", 10), ("Die Kupferfähre", 500), ("Die Kupferfähre", 50)]
    perms = [base, base[1:] + base[:1], base[2:] + base[:2], list(reversed(base))]
    for perm in perms:
        rows = _rows(perm)
        _install_alias_table(monkeypatch, [_alias_entry("fixture-row-anvil", "Die Kupferfähre", "Die Kupferfähre")])
        got = core.title_alias_target(rows, "fixture-row-anvil", "Die Kupferfähre", "Die Kupferfähre")
        assert got is not None and got["ratings"]["votes"] == 500, perm


def test_alias_exact_tier_equal_votes_same_date_is_none(monkeypatch):
    """Equal votes and release dates leave an exact alias unresolved."""
    rows = [{"id": i, "title": "Die Kupferfähre", "ratings": {"votes": 100},
             "releaseDate": "1917-03-16"} for i in range(3)]
    _install_alias_table(monkeypatch, [_alias_entry("fixture-row-anvil", "Die Kupferfähre", "Die Kupferfähre")])
    got = core.title_alias_target(rows, "fixture-row-anvil", "Die Kupferfähre", "Die Kupferfähre")
    assert got is None


def test_alias_stripped_tier_gt1_resolved_by_tiebreak(monkeypatch, capsys):
    """The stripped alias tier picks a clear votes leader among candidates with allowed edition markers."""
    alias = [_alias_entry("fixture-row-anvil", "Die Kupferfähre", "Die Kupferfähre")]
    rows = _rows([
        ("Die Kupferfähre (Paperback)", 10),
        ("Die Kupferfähre (Reclam Ausgabe)", 900),
        ("Die Kupferfähre (Hardcover)", 5),
    ])
    _install_alias_table(monkeypatch, alias)
    got = core.title_alias_target(rows, "fixture-row-anvil", "Die Kupferfähre", "Die Kupferfähre")
    assert got is not None
    assert got["ratings"]["votes"] == 900
    out = capsys.readouterr().out
    assert "TIEBREAK fixture-row-anvil" in out and "rule=votes" in out
    assert "TITLE-ALIAS fixture-row-anvil via=alias" in out
    for tail in (": Eine Fibel", ": Ausgabe 2020", ": Studienausgabe"):
        rows = _rows([("Die Kupferfähre" + tail, 900)])
        _install_alias_table(monkeypatch, alias)
        assert core.title_alias_target(rows, "fixture-row-anvil", "Die Kupferfähre",
                                      "Die Kupferfähre") is None, tail


def test_alias_study_guide_never_picked(monkeypatch):
    """A study guide is ineligible as an alias match even when it is the only result."""
    rows = _rows([("Die Kupferfähre: Mallow Quill Study Guide", 97253)])
    _install_alias_table(monkeypatch, [_alias_entry("fixture-row-anvil", "Die Kupferfähre", "Die Kupferfähre")])
    got = core.title_alias_target(rows, "fixture-row-anvil", "Die Kupferfähre", "Die Kupferfähre")
    assert got is None, "a title that only matches via a derivative must never qualify"


def test_alias_derivative_dropped_picks_clean_row(monkeypatch):
    """The alias tier discards derivative works before comparing vote totals."""
    rows = _rows([
        ("Die Kupferfähre: Mallow Quill Study Guide", 97253),
        ("Die Kupferfähre", 50),
    ])
    _install_alias_table(monkeypatch, [_alias_entry("fixture-row-anvil", "Die Kupferfähre", "Die Kupferfähre")])
    got = core.title_alias_target(rows, "fixture-row-anvil", "Die Kupferfähre", "Die Kupferfähre")
    assert got is not None
    assert got["ratings"]["votes"] == 50


def _permutations(rows, n=20):
    """n fixed-seed shuffles of the same rows."""
    return [random.Random(s).sample(list(rows), len(rows)) for s in range(n)]


def _key(row):
    return None if row is None else row["foreignBookId"]


def test_alias_result_is_deterministic_across_20_permutations(monkeypatch):
    base = _fixture_rows()
    keys = [_key(_probe(perm, monkeypatch)) for perm in _permutations(base)]
    assert len(set(keys)) == 1, keys


def test_alias_without_votes_or_dates_leaves_three_way_tie(monkeypatch, capsys):
    """Three exact rows without votes or release dates remain ambiguous."""
    rows = _fixture_rows()
    exact = [r["foreignBookId"] for r in rows
             if core.norm(r["title"]) == core.norm("The Orchard of Brass")]
    assert sorted(exact) == sorted(PLAIN_TIE_IDS), exact
    assert _probe(rows, monkeypatch) is None
    assert "TIEBREAK" not in capsys.readouterr().out, "an unresolved tie prints nothing"


def test_alias_never_picks_a_derivative(monkeypatch):
    """Derivative works are ineligible regardless of candidate order."""
    for perm in _permutations(_fixture_rows()):
        got = _probe(perm, monkeypatch)
        assert got is None or got["foreignBookId"] not in DERIVATIVE_IDS, _key(got)


def test_alias_votes_break_the_tie_towards_one_row(monkeypatch, capsys):
    base = _fixture_rows()
    picks = []
    for perm in _permutations(base):
        rows = [dict(r, ratings={"votes": 500}) if r["foreignBookId"] == "gr:90102" else dict(r)
                for r in perm]
        picks.append(_key(_probe(rows, monkeypatch)))
    assert set(picks) == {"gr:90102"}, picks
    out = capsys.readouterr().out
    assert "rule=votes" in out and "TITLE-ALIAS fixture-row-anvil via=alias" in out


def test_alias_votes_below_floor_leave_the_tie_unresolved(monkeypatch):
    base = _fixture_rows()
    for perm in _permutations(base):
        rows = [dict(r, ratings={"votes": 50}) if r["foreignBookId"] == "gr:90102" else dict(r)
                for r in perm]
        assert _key(_probe(rows, monkeypatch)) is None, rows


def test_alias_stripped_tier_returns_the_hardcover(monkeypatch):
    rows = [r for r in _fixture_rows() if r["foreignBookId"] not in PLAIN_TIE_IDS]
    got = _probe(rows, monkeypatch)
    assert got is not None and got["foreignBookId"] == "hc:90111", _key(got)
