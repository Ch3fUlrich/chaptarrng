"""Public seed-import CLI tests built from fictitious catalogue data."""

import json
from pathlib import Path

import pytest

from seed_import_test_support import (
    AUTHOR, KEY, METADATA, QUALITY, ROOT, ROW, TITLE,
    candidate, catalogue, seed_cli, summary,
)


@pytest.mark.parametrize(("variable", "message"), [
    ("CHAPTARR_URL", "CHAPTARR_URL"),
    ("CHAPTARR_API", "CHAPTARR_API"),
])
def test_missing_connection_setting_is_usage_error(seed_cli, monkeypatch, variable, message):
    """Fail before any API calls when connection settings are absent."""
    service, run, *_ = seed_cli
    monkeypatch.delenv(variable)
    result = run()
    assert result.returncode == 2 and message in result.stderr
    assert service.requests == []


def test_explicit_keys_file_and_lane_settings(seed_cli, tmp_path, monkeypatch):
    """A named keys file and explicit profile/root choices work after the action."""
    service, run, *_ = seed_cli
    monkeypatch.delenv("CHAPTARR_API")
    keys = tmp_path / "credentials.json"
    keys.write_text(json.dumps({"CHAPTARR_API": KEY}))
    service.metadata += [{"id": 942, "metadataProfileType": "ebook", "name": "Invented Annex"}]
    result = run("diff", "--keys-file", str(keys), "--metadata-profile", METADATA,
                 "--quality-profile", QUALITY, "--root-folder", ROOT)
    assert result.returncode == 1
    assert f"CTX rootfolder={ROOT} qualityprofile={QUALITY} metadataprofile={METADATA}" in result.stdout
    assert KEY not in result.stdout + result.stderr and service.writes == []


def test_seed_option_and_readable_file_required(seed_cli):
    """Require the operator's TSV before contacting Chaptarr."""
    service, run, seed, *_ = seed_cli
    result = run(include_seed=False)
    assert result.returncode == 2 and "--seed" in result.stderr
    seed.unlink()
    result = run()
    assert result.returncode == 2 and "seed" in result.stderr.lower()
    assert service.requests == []


@pytest.mark.parametrize("action", ["diff", "apply"])
@pytest.mark.parametrize("batch", [False, True])
def test_preview_never_writes(seed_cli, action, batch):
    """Both actions can show pending changes without writing remotely or locally."""
    service, run, _, backup, state, metrics = seed_cli
    result = run(action, batch=batch)
    assert result.returncode == 1, result.stdout + result.stderr
    assert summary(result)["add"] == 1
    assert summary(result)["written"] == 0
    assert f"ADD {ROW} " in result.stdout and f"NEWAUTHOR {AUTHOR}" in result.stdout
    assert service.writes == [] and not any(p.exists() for p in (backup, state, metrics))


def test_preview_reports_ambiguous_miss_present_wrong_type_and_limit(seed_cli):
    """Mixed rows keep their own outcome and exact machine-readable reason."""
    service, run, seed, *_ = seed_cli
    service.add_author(rows=[catalogue(monitored=True)])
    service.lookups.update({
        "Ashen Sextant": [
            candidate("Ashen Sextant", "Odel Marris", "work-mica", "person-silt"),
            candidate("Ashen Sextant", "Odel Marris", "work-silt", "person-mica"),
        ],
        "Orchids under Tin": [candidate("Orchids under Tin", "Fara Lusk", "work-tin", "person-tin")],
        "The Velour Dial": [candidate("The Velour Dial", "Galen Oss", "work-dial", "person-dial")],
    })
    with seed.open("a", encoding="utf-8") as file:
        file.write("eb-mica\tAshen Sextant\tOdel Marris\tebook\tnl\n"
                   "eb-gust\tLanterns of Loam\tPella Urn\tebook\t\n"
                   "au-amber\tThe Amber Wren\tUlla Kest\taudiobook\tsv\n"
                   "eb-tin\tOrchids under Tin\tFara Lusk\tebook\tit\n"
                   "eb-dial\tThe Velour Dial\tGalen Oss\tebook\tpt\n")
    result = run("diff", "--limit", "1")
    assert result.returncode == 1
    assert f"PRESENT {ROW}" in result.stdout
    assert "UNMATCHED eb-mica Ashen Sextant why=author-nohit" in result.stdout
    assert "UNMATCHED eb-gust Lanterns of Loam why=author-nohit" in result.stdout
    assert "SKIP-TYPE au-amber" in result.stdout
    assert "ADD eb-tin " in result.stdout and "DEFER eb-dial" in result.stdout
    assert {k: summary(result)[k] for k in ("add", "present", "unmatched", "skip_type", "deferred")} == {
        "add": 1, "present": 1, "unmatched": 2, "skip_type": 1, "deferred": 1,
    }
    assert all("authorId" in query for _, route, query, _ in service.requests if route == "book")
    assert service.writes == []


def test_malformed_seed_row_is_reported(seed_cli):
    """Report the line number and expected TSV shape."""
    service, run, seed, *_ = seed_cli
    seed.write_text("# Invented header\nshort\trow\n")
    result = run()
    assert result.returncode == 4
    assert "line 2: expected 5 or 6 tab-separated columns, got 2" in result.stdout
    assert service.writes == []


def test_batch_index_and_skip_list(seed_cli):
    """Select whole author groups and preserve the operator's explicit skip list."""
    service, run, seed, *_ = seed_cli
    service.lookups["Moths at Noon"] = [candidate("Moths at Noon", "Iona Quill", "work-moth", "person-moth")]
    with seed.open("a", encoding="utf-8") as file:
        file.write("eb-moth\tMoths at Noon\tIona Quill\tebook\tno\n"
                   "eb-wax\tWax Birds\tFenn Tove\tebook\t\n")
    result = run("diff", "--author-batch", "1", "--batch-index", "1", "--skip-ids", "eb-wax", batch=True)
    assert result.returncode == 1
    assert "SKIP-LIST eb-wax" in result.stdout
    assert "BATCH index=1 size=1 authors=1 pending_authors=2 batches_total=2 rows=1" in result.stdout
    assert "ADD eb-moth " in result.stdout and f"DEFER-BATCH {ROW}" in result.stdout
    assert f"ADD {ROW} " not in result.stdout and service.writes == []


def test_author_lookup_preview_selects_only_unmatched_authors(seed_cli):
    """Author-only mode does not turn a matched book into an author add."""
    service, run, seed, *_ = seed_cli
    name = "Mavis Brume"
    service.author_lookups[name] = [{"authorName": name, "foreignAuthorId": "person-fog"}]
    with seed.open("a", encoding="utf-8") as file:
        file.write(f"eb-fog\tThe Calico Observatory\t{name}\tebook\t\n")
    result = run("diff", "--author-lookup", batch=True)
    assert result.returncode == 1
    assert f"LOOKUP-ADD {name} faid=person-fog" in result.stdout
    assert "LOOKUP authors=1 add=1 present=0 ambiguous=0 nomatch=0" in result.stdout
    assert f"ADD {ROW} " not in result.stdout and service.writes == []


def test_example_is_small_and_readable(seed_cli):
    """The public sample is a short TSV and can be passed explicitly."""
    service, run, _, *_ = seed_cli
    sample = Path(__file__).with_name("chaptarr_seed.example.tsv")
    result = run("diff", "--seed", str(sample), include_seed=False)
    assert result.returncode == 0
    rows = sum(summary(result)[field] for field in ("unmatched", "skip_type"))
    assert 0 < rows <= 12
    assert service.writes == []
