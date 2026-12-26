"""Synthetic catalogue and routing fixtures."""
import re

import pytest

import abr_add_kids as cli
from abr_kids_series import belongs
from chaptarr_test_http import invoke


MEMBERSHIP_CASES = [
    ("Copper ???", "Moon Lantern", "Copper Fragezeichen 4", "de", "", {}, True),
    ("Copper ???", "Moon Lantern", "Copper !!! 4", "de", "", {}, False),
    ("Copper ???", "Moon Lantern", "Copper Fragezeichen Kids", "de", "", {}, False),
    ("Copper !!! Kids", "Moon Lantern", "Copper !!! Kids", "de", "", {}, True),
    ("Velvet Pocket", "Unrelated Story", "", "de", "", {}, False),
    ("Velvet Pocket", "Der Nebelturm", "Velvet Pocket", "de", "", {"runtime_length_min": 2}, False),
    ("Velvet Pocket", "From the Moon", "Velvet Pocket", "de", "", {}, False),
    ("Velvet Pocket", "Der Mond", "Velvet Pocket", "de", "Mina Sedge", {}, True),
    ("Marbles", "Marbles", "", "en", "Orla Quill", {}, True),
    ("Marbles", "Marblestone", "", "en", "Orla Quill", {}, False),
    ("Marbles", "Marbles", "", "en", "Mina Sedge", {}, False),
    ("Marbles", "Marbles para niños", "", "en", "Orla Quill", {}, False),
    ("Marbles", "Marbles", "", "en", "", {"authors": ["Mina Sedge"]}, True),
    ("Amber Fable Tin Rocket", "Amber Tin Rocket", "", "de", "", {}, True),
]


@pytest.mark.parametrize("series,title,subtitle,lang,author,extra,expected", MEMBERSHIP_CASES)
def test_series_membership_guards(series, title, subtitle, lang, author, extra, expected):
    book = {"title": title, "subtitle": subtitle, "runtime_length_min": 33,
            "authors": ["Orla Quill"], **extra}
    assert belongs(series, book, lang, author, min_runtime=5) is expected


def test_regex_exports_and_seed_categories(tmp_path):
    seed = tmp_path / "seeds.tsv"
    seed.write_text("# sample\n\nCopper ??? (Hörspiel)\tOrla Quill\tKIDS\n"
                    "Pebble\tMina Sedge\tkids\t2\tweak\n"
                    "Kite Parade\tIda Ember\tKIDS\t2\tnoauthor\n"
                    "Star Quarry\tKel Moss\tADULT\n", encoding="utf-8")
    series = invoke(cli.main, ["--seed", str(seed), "--kids-regex"])
    authors = invoke(cli.main, ["--seed", str(seed), "--kids-authors"])
    assert series.returncode == authors.returncode == 0
    assert re.search(series.stdout.strip(), "Copper.???.Hoerspiel")
    for excluded in ("Copper !!!", "Pebble", "Star Quarry"):
        assert not re.search(series.stdout.strip(), excluded)
    assert re.search(authors.stdout.strip(), "Mina_Sedge")
    for excluded in ("Ida Ember", "Kel Moss", "Mina Sedgemoor"):
        assert not re.search(authors.stdout.strip(), excluded)


def test_titles_accept_legacy_and_current_log_and_bound_pattern(tmp_path):
    log = tmp_path / "added.tsv"
    long_title = "One Two Three Four Five Six Seven Eight Nine Ten Eleven"
    log.write_text("AA\tCopper Comets\tWind on Frosted Glass Copper Comets 7\n"
                   "BB\tCopper Comets\tAtlas of Airships\tCopper Comets 2\n"
                   f"CC\tCopper Comets\t{long_title}\tCopper Comets 3\n"
                   "DD\tCopper Comets\tMist\tCopper Comets 4\n")
    result = invoke(cli.main, ["--kids-titles", str(log)])
    assert result.returncode == 0
    expr = result.stdout.strip()
    assert "copper" not in expr.lower()
    assert re.search(expr, "wind-on-frosted_glass")
    assert re.search(expr, "Atlas of Airships")
    assert re.search(expr, long_title)[0].endswith("Ten")
    assert not re.search(expr, "Mist")

@pytest.mark.parametrize("mode, contents, selection", [
    ("--kids-regex", "Ivory Loop\tOrla Quill\tKIDS\t2\tweak\n", []),
    ("--kids-authors", "Ivory Loop\tOrla Quill\tKIDS\t2\tnoauthor\n", []),
    ("--kids-authors", "Ivory Loop\tOrla Quill\tKIDS\t2\n", ["--series", "absent"]),
    ("--kids-titles", "", []),
])
def test_empty_export_is_safe_and_diagnosed(tmp_path, mode, contents, selection):
    source = tmp_path / "input.tsv"
    source.write_text(contents, encoding="utf-8")
    args = [mode, str(source)] if mode == "--kids-titles" else ["--seed", str(source), mode]
    result = invoke(cli.main, [*args, *selection])
    assert result.returncode == 0
    assert result.stdout == "(?!)\n" and re.search(result.stdout.strip(), "Atlas") is None
    assert mode in result.stderr and "empty" in result.stderr.lower()
