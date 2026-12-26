"""Synthetic fixtures for Chaptarr matching and API tests."""
import json
import time

import pytest

import chaptarr_core as core


def hit(title, author, fbid, faid=None):
    return {"title": title, "foreignBookId": fbid,
            "author": {"authorName": author, "foreignAuthorId": faid or f"a{fbid}"}}


def _ed(fbid, faid, **kw):
    h = hit("Saffron Atlas", "Ada Briar", fbid, faid=faid)
    h.update(kw)
    return h


class _StubClient:
    def __init__(self, res):
        self.res = res

    def req(self, method, path, body=None):
        return self.res


def _lm(hits, collapse=True):
    row = {"title": "Saffron Atlas", "author": "Ada Briar", "isbn": ""}
    return core.lookup_match(_StubClient(hits), row, collapse=collapse)


def _rows(*titles):
    return [{"id": i + 1, "title": t, "foreignBookId": f"hc:{i}"} for i, t in enumerate(titles)]


def _rec(title, fb, author="Ivo Fenwick"):
    return {"title": title, "authorName": author, "foreignBookId": fb,
            "author": {"foreignAuthorId": "a1"}}


def _lmr(res, title="Brass Horizon", author="Ivo Fenwick"):
    info = {}
    row = {"title": title, "author": author, "isbn": ""}
    return core.lookup_match(_StubClient(res), row, collapse=True, info=info), info


def _timeout_client(m, monkeypatch, outcomes):
    calls, sleeps = [], []
    seq = list(outcomes)

    def fake_open(r):
        calls.append((r.get_method(), r.full_url))
        o = seq.pop(0)
        if isinstance(o, Exception):
            raise o
        return o

    monkeypatch.setattr(m.Client, "_open", staticmethod(fake_open))
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))
    return m.Client("http://x:1", "SECRETKEY"), calls, sleeps


def _marker_rows(*titles_votes):
    """Synthetic catalogue rows: (title, votes) -> GET /book dicts (no dates, no lang fields)."""
    return [{"id": i + 1, "foreignBookId": f"hc:{i}", "title": t, "ratings": {"votes": v}}
            for i, (t, v) in enumerate(titles_votes)]


def _seed_alias_table(monkeypatch, tmp_path, row, seed, catalogue):
    """Configure an alias file with one seed row and return the shared module."""
    m = core
    p = tmp_path / "titles.json"
    p.write_text(json.dumps({"aliases": [{"row": row, "seed": seed, "catalogue": catalogue}]}),
                 encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))
    return m


_NESTED_NEGATIVES = ("Mondglas (Der Schatten am Hafen (Hardcover))",
                     "Mondglas (Der Schatten am Hafen (Reclam Ausgabe))",
                     "Mondglas (Tarin (Hardcover))")


_MARKER_ALIAS_ROW = "fixture-row-reed"


_MARKER_BATTERY = (
    # positives -- trailing marker group(s) and/or a marker subtitle, same work
    "Mondglas (Hardcover)", "Mondglas (Hardcover Edition)", "Mondglas (Reclam Ausgabe)",
    "Mondglas (A Penguin Classics Hardcover)", "Mondglas (Große Ausgabe)", "MONDGLAS (HARDCOVER)",
    "Mondglas: A Novel", "Mondglas: Roman", "Mondglas: Novelle (Ausgabe)",
    "Mondglas: Roman (Taschenbuch Ausgabe)", "Mondglas (Hardcover) (Reclam Ausgabe)",
    "Mondglas: Roman.",
    # negatives -- another work, a whole-word miss, a bare non-marker, a nested wrapper
    "Mondglas: Der Schatten am Hafen",
    "Mondglas: Der Schatten am Hafen (Reclam Ausgabe)",
    "Mondglas: Der Schatten am Hafen (Hardcover)",
    "Mondglas (Classicsmith)", "Mondglas (Der Schatten am Hafen: Ausgabe)", "Mondglas (Revision)",
    "Mondglas (The Penguin)", "Mondglas - Reclam", "Mondglas (Der Schatten am Hafen (Hardcover))",
    "Mondglas (Der Schatten am Hafen (Reclam Ausgabe))", "Mondglas (Tarin (Hardcover))",
    "Mondglas: Penguin Classics (Vol. 1)",
)


def _alias_mondglas(monkeypatch, tmp_path):
    """Configure an identity alias to exercise the alias tier's edition-marker rule."""
    return _seed_alias_table(monkeypatch, tmp_path, _MARKER_ALIAS_ROW, "Mondglas", "Mondglas")


def _votes(title, votes, bid=1, fbid=None):
    """Construct a catalogue row with a vote count."""
    return {"id": bid, "foreignBookId": fbid or f"hc:{bid}", "title": title,
            "ratings": {"votes": votes}}


_LOOSE_REJECTS = (
    ("Zinnvögel &amp; Ader aus Kalk", "Zinnvögel"),
    ("Zinnvögel & Ader aus Kalk", "Zinnvögel"),
    ("Zinnvögel + Ader aus Kalk", "Zinnvögel"),
    ("Zinnvögel and Ader aus Kalk", "Zinnvögel"),
    ("Fern and Flint / Luma", "Fern and Flint"),
    ("Zinnvögel - Elda", "Zinnvögel"),
    ("Gesammelte Werke (Zinnvögel / Ader aus Kalk)", "Zinnvögel"),
    ("Der Nebelhirsch (Nebelhirsch / Nebelglas)", "Der Nebelhirsch"),
    ("Nebel und Kreide - Band 1", "Nebel und Kreide"),
    ("Der Nebelhirsch: Nebelglas", "Der Nebelhirsch"),
)


_LOOSE_KEEPS = (
    ("Mondglas (A Penguin Classics Hardcover)", "Mondglas"),
    ("Der Nebelhirsch (Reclam Ausgabe)", "Der Nebelhirsch"),
    ("Mondglas: Roman (Taschenbuch Ausgabe)", "Mondglas"),
    ("Zinnvögel: Roman", "Zinnvögel"),
    ("Zinnvögel - Roman", "Zinnvögel"),
    ("Der Nebelhirsch; Roman", "Der Nebelhirsch"),
    ("Kupfer und Samt", "Kupfer und Samt"),
    ("Fern and Flint", "Fern and Flint"),
)


_LOOSE_UNREACHED = ("Der Nebelhirsch; Roman", "Der Nebelhirsch")


def _assert_tier_keep(got, row, seed):
    """A whitelisted remainder the tier can name has to resolve to its row; the unreached one has to
    say None, and neither may land anywhere else."""
    if (row, seed) == _LOOSE_UNREACHED:
        assert got is None, row
    else:
        assert got is not None and got["title"] == row, (row, got)



OBSCURE_EXACT = ["gr:90101", "gr:90102", "gr:90103"]
CANON = "hc:90111"
PROBE_DERIVATIVES = ["gr:90131", "gr:90132", "gr:90133", "gr:90134"]


def _probe_rows():
    title = "The Orchard of Brass"
    entries = [
        *((fid, title, v) for fid, v in zip(OBSCURE_EXACT, (1, 0, 0))),
        (CANON, title + " (Hardcover)", 2000),
        (PROBE_DERIVATIVES[0], title + " (Study Guide)", 700),
        (PROBE_DERIVATIVES[1], title + " (Annotated)", 0),
        (PROBE_DERIVATIVES[2], title + " (Restored)", 0),
        (PROBE_DERIVATIVES[3], title + " (Boxed Set)", 0),
    ]
    return [{"id": i, "foreignBookId": fid, "title": t, "ratings": {"votes": v}}
            for i, (fid, t, v) in enumerate(entries, 1)]


def _probe_target(rows=None, seed_lang=None, match_title="Der Obstgarten aus Messing",
                  seed_id="fixture-row-anvil"):
    return core.find_target(_probe_rows() if rows is None else rows, None,
                            {"title": match_title}, seed_id, "Der Obstgarten aus Messing",
                            seed_lang=seed_lang)


@pytest.fixture(autouse=True)
def synthetic_aliases(monkeypatch, tmp_path):
    p = tmp_path / "synthetic-aliases.json"
    p.write_text(json.dumps({"aliases": [{"row": "fixture-row-anvil",
        "seed": "Der Obstgarten aus Messing", "catalogue": "The Orchard of Brass"}]}),
        encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(p))
