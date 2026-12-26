"""Regression tests for the Chaptarr configuration tool."""
import copy
import json
import sys
import urllib.error
from types import SimpleNamespace

import pytest

from pathlib import Path
SCRIPT_PATH = Path(__file__).with_name("chaptarr_config.py")

import chaptarr_config

@pytest.fixture
def config_cli(monkeypatch, capsys, tmp_path):
    """Run the production CLI against an in-memory Chaptarr API."""
    api = SimpleNamespace(state={"config/mediamanagement": {"id": 401}, "config/naming": {"id": 401}},
                          requests=[], persist=True)

    def request(self, method, path, body=None):
        api.requests.append((method, path, copy.deepcopy(body)))
        if method == "PUT":
            section, ident = path.rsplit("/", 1)
            assert ident == str(api.state[section]["id"])
            if api.persist:
                api.state[section] = copy.deepcopy(body)
        if path.startswith("config/") and path not in api.state and method == "GET":
            raise urllib.error.HTTPError(path, 404, "Not Found", None, None)
        return copy.deepcopy(api.state.get(path, []))

    monkeypatch.setattr(chaptarr_config.ChaptarrClient, "_req", request)
    keys = tmp_path / "credentials-fixture.json"
    keys.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))

    def invoke(action, desired, *args):
        monkeypatch.setattr(sys, "argv", [SCRIPT_PATH, action, "--url", "http://catalogue-fixture.example.invalid",
                                         "--desired", str(desired), "--keys-file", str(keys), *args])
        rc = chaptarr_config.main()
        *lines, summary = capsys.readouterr().out.splitlines()
        return rc, lines, json.loads(summary)

    return invoke, api


def test_diff_and_apply_update_only_declared_config_fields(tmp_path, config_cli):
    invoke, api = config_cli
    budget = "config/downloadclient"
    live = {
        "config/mediamanagement": dict(id=511, hardlinksCopyFiles=False, recycleBinCleanupDays=53),
        budget: dict(id=564, grabBudgetEnabled=False, grabBudgetDryRun=False,
                     grabBudgetMaxPerRun=9, grabBudgetMaxPerDay=61,
                     enableCompletedDownloadHandling=False),
        "config/wantedversions": dict(id=586, wantedVersionLanguages="ita",
                                      wantedVersionEbookFormats="pdf",
                                      wantedVersionAudiobookFormats="mp3"),
    }
    api.state.update(copy.deepcopy(live))
    expected_changes = {
        "config/mediamanagement": dict(recycleBinCleanupDays=29),
        budget: dict(grabBudgetEnabled=True, grabBudgetDryRun=True, grabBudgetMaxPerDay=113),
        "config/wantedversions": dict(wantedVersionLanguages="ita,pol",
                                      wantedVersionEbookFormats="epub,pdf"),
    }
    desired = tmp_path / "budget.json"
    desired.write_text(json.dumps(expected_changes), encoding="utf-8")
    rc, lines, summary = invoke("diff", desired)
    assert rc == 1 and summary["updates"] == len(expected_changes)
    actual = [line.split(" ", 4)[1:4:2] for line in lines]
    expected = {(section, f"{key}:") for section, fields in expected_changes.items() for key in fields}
    assert set(map(tuple, actual)) == expected and len(actual) == len(expected)
    assert all(method == "GET" for method, _, _ in api.requests)

    backup = tmp_path / "snapshot-fixture.json"
    assert invoke("apply", desired, "--yes", "--backup", str(backup))[0] == 0
    puts = [(path, body) for method, path, body in api.requests if method == "PUT"]
    budget_path = f"{budget}/{live[budget]['id']}"
    assert [path for path, _ in puts] == ["config/mediamanagement/511", budget_path, budget_path,
                                          "config/wantedversions/586"]
    assert puts[1] == (budget_path, dict(live[budget], grabBudgetDryRun=True))
    saved = json.loads(backup.read_text())
    for section in live:
        assert saved[section] == live[section]
        assert api.state[section] == dict(live[section], **expected_changes[section])
    assert invoke("diff", desired)[0] == 0


def test_provider_update_preserves_unmanaged_fields(tmp_path, config_cli):
    """Updating provider switches preserves the unrelated live fields."""
    invoke, api = config_cli
    wanted = {"enableGutendex": True}
    live = dict(id=593, enableLoc=True, enableGutendex=False, enableMetadataApi=False, hardcoverAuth="", hasHardcoverAuth=True,
                clearHardcoverAuth=False)
    api.state["config/metadataprovider"] = dict(live)
    desired = tmp_path / "wanted-fixture.json"
    desired.write_text(json.dumps({"config/metadataprovider": wanted}))
    assert invoke("apply", desired, "--yes", "--backup", str(tmp_path / "snapshot-fixture.json"))[0] == 0
    assert [body for method, _, body in api.requests if method == "PUT"] == [dict(live, **wanted)]


@pytest.mark.parametrize("section", [
    "config/downloadclient", "config/indexer", "config/wantedversions", "config/shelfrouting", "config/metadataprovider",
])
def test_missing_optional_section_reports_one_plan_error_and_refuses_all_writes(tmp_path, config_cli, section):
    invoke, api = config_cli
    desired = tmp_path / "wanted-fixture.json"
    desired.write_text(json.dumps({"tag": [{"label": "preflight"}], section: {"test": True}}))
    backup = tmp_path / "snapshot-fixture.json"
    rc, lines, summary = invoke("apply", desired, "--yes", "--backup", str(backup))
    assert rc == 4
    [message] = lines
    assert message.startswith(f"ERROR {section} ") and "unavailable on this Chaptarr image" in message
    assert summary["errors"] == 1
    assert all(method == "GET" for method, _, _ in api.requests)
    assert not backup.exists()


def test_budget_stays_disabled_if_dry_run_does_not_persist(tmp_path, config_cli):
    invoke, api = config_cli
    budget = "config/downloadclient"
    api.state[budget] = {"id": 571, "grabBudgetDryRun": False, "grabBudgetEnabled": False}
    api.persist = False
    desired = tmp_path / "wanted-fixture.json"
    desired.write_text(json.dumps({budget: {"grabBudgetDryRun": True, "grabBudgetEnabled": True}}))
    backup = tmp_path / "snapshot-fixture.json"
    rc, lines, summary = invoke("apply", desired, "--yes", "--backup", str(backup))
    assert rc == 3 and summary["written"] == 1
    assert lines[-2].startswith(f"APPLY-FAILED PUT {budget}/571 ")
    assert [body for method, _, body in api.requests if method == "PUT"] == [
        dict(api.state[budget], grabBudgetDryRun=True)
    ]
