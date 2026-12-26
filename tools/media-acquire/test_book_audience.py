"""Synthetic regressions for the audience rules and the data-file boundary."""

import hashlib
import json
from pathlib import Path

import pytest

@pytest.fixture
def audience():
    """Load the module from the tools directory."""
    import book_audience

    return book_audience


@pytest.fixture
def rules(tmp_path, audience):
    """Use invented series to exercise the three independent rule lists."""
    path = tmp_path / "audience.json"
    path.write_text(json.dumps({
        "german": [r"tilda[ ._-]*tintenfisch"],
        "english": [r"milo[ ._-]*mooncart"],
        "german_seed": [r"luma[ ._-]*(?:folge|\d)"],
    }), encoding="utf-8")
    return audience.load_rules(path)


@pytest.mark.parametrize(
    "title,release,overview,expected",
    [
        ("Die Nebelstation", "audio-german", "", True),
        ("Die Nebelstation", "", "", False),
        ("Straße im Nebel", "", "", True),
        ("The Moth Compass", "", "Tips für Leser über Nacht", True),
        ("The Moth Compass", "", "Tips fur Leser uber Nacht", False),
        ("The Moth Compass", "", "und und und", False),
    ],
)
def test_language_signals(audience, title, release, overview, expected):
    assert audience.is_german(title, release, overview=overview) is expected


def test_audience_lists_and_seed_boundaries(audience, rules):
    assert audience.is_kids("Tilda_Tintenfisch Folge 1", german=True, rules=rules)
    assert audience.is_kids("Milo-Mooncart and the Copper Map", rules=rules)
    assert not audience.is_kids("Milo-Mooncart", german=True, rules=rules)
    assert not audience.is_kids("Luma Folge 3", german=True, rules=rules)
    assert audience.is_kids("Luma Folge 3", german=True, include_seed=True, rules=rules)
    assert not audience.is_kids("Pluma Folge 3", german=True, include_seed=True, rules=rules)
    assert not audience.is_kids("Luma 3rd", german=True, include_seed=True, rules=rules)
    assert not audience.is_kids("Luma", german=True, include_seed=True, rules=rules)


def test_categories_come_from_the_caller(audience, rules):
    categories = {"adult_category": "audio-one", "kids_category": "audio-two"}
    assert audience.de_category("Luma 5", rules=rules, **categories) == "audio-two"
    assert audience.de_category("Regen im Tunnel", "Tilda Tintenfisch",
                                rules=rules, **categories) == "audio-two"
    assert audience.de_category("Regen im Tunnel", rules=rules, **categories) == "audio-one"


def test_packaged_rules_keep_generic_audience_signals(audience):
    assert audience.is_kids("The Moth Compass for children")
    assert audience.is_kids("Die Nebelstation für Kinder", german=True)
    assert not audience.is_kids("The Moth Compass")


@pytest.mark.parametrize(
    "signal,german",
    [("Hexe-Lilli", True), ("Magic-Tree-House", False),
     ("Michael Ende", True), ("Roald Dahl", False)],
)
def test_packaged_catalog_matches_public_rules(audience, signal, german):
    """Keep representative series and author signals in the bundled catalog."""
    assert audience.is_kids("The Copper Map", signal, german=german)


@pytest.mark.parametrize("group,count,digest", [("german", 75, "91445a9df73fa474"), ("english", 42, "2bf218f154f38fc2")])
def test_packaged_catalog_is_complete(audience, group, count, digest):
    """A change of the lists is a decision: it changes the number and the digest here."""
    rules_file = Path(audience.__file__).with_name("book_audience_rules.json")
    fragments = json.loads(rules_file.read_text(encoding="utf-8"))[group]
    assert fragments == list(dict.fromkeys(fragments)) and len(fragments) == count
    assert hashlib.sha256("\n".join(fragments).encode()).hexdigest()[:16] == digest


@pytest.mark.parametrize("signal,german", [
    ("Kinderohren", True), ("Kinderhoerspiel", True), ("Kinderh\u00f6rbuch", True), ("Kinderbuch", True),
    ("fuer Kinder", True), ("Childrens Audiobook", False), ("Children's Audiobook", False),
])
def test_generic_signals_do_not_need_a_catalog(audience, tmp_path, signal, german):
    path = tmp_path / "audience.json"
    path.write_text(json.dumps({"german": [], "english": [], "german_seed": []}), encoding="utf-8")
    empty = audience.load_rules(path)
    assert audience.is_kids("The Copper Map", signal, german=german, rules=empty)
    assert not audience.is_kids("The Copper Map", signal, german=not german, rules=empty)


def test_packaged_catalog_has_empty_seed(audience):
    """Deployment seed rules must come from a separately supplied catalog."""
    rules_file = Path(audience.__file__).with_name("book_audience_rules.json")
    assert not json.loads(rules_file.read_text(encoding="utf-8"))["german_seed"]


@pytest.mark.parametrize("data", [
    {}, {"german": ["("], "english": [], "german_seed": []}, {"german": [], "english": [" "], "german_seed": []},
])
def test_invalid_rules_report_only_format(audience, data, tmp_path):
    path = tmp_path / "audience.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="audience rules"):
        audience.load_rules(path)
