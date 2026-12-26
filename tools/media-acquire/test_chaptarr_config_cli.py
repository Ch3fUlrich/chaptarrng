"""Regression tests for the Chaptarr configuration tool."""
import json
import sys


import chaptarr_config
from chaptarr_config_test_support import (
    fake_chaptarr, fake_sab, run_cli, sab_categories, sab_fields,
)

def test_export_scrubs_secrets(tmp_path, fake_chaptarr):
    server = fake_chaptarr["server"]
    server.state["downloadclient"] = [
        {
            "id": 401,
            "name": "Running Kite",
            "apiKey": "super_secret_apikey_top",
            "password": "plain_password_123",
            "normalField": "plain_value",
            "fields": [
                {"name": "apiKey", "value": "field_secret_abc", "privacy": "apiKey"},
                {"name": "password", "value": "field_password_xyz", "privacy": "password"},
                {"name": "host", "value": "queue-fixture.example.invalid"},
                {"name": "port", "value": 18371},
            ],
        }
    ]
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    out_file = tmp_path / "export-fixture.json"

    res = run_cli("export", "--out", str(out_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res.returncode == 0
    data = json.loads(out_file.read_text())

    client = data["downloadclient"][0]
    assert client["apiKey"] == "<redacted>"
    assert client["password"] == "<redacted>"
    assert client["normalField"] == "plain_value"

    fields_map = {f["name"]: f for f in client["fields"]}
    assert fields_map["apiKey"]["value"] == "<redacted>"
    assert fields_map["password"]["value"] == "<redacted>"
    assert fields_map["host"]["value"] == "queue-fixture.example.invalid"
    assert fields_map["port"]["value"] == 18371

    last_line = json.loads(res.stdout.strip().splitlines()[-1])
    assert last_line["action"] == "export"


def test_diff_create_update_unmanaged_fields_by_name(tmp_path, fake_chaptarr):
    server = fake_chaptarr["server"]
    server.state["metadataprofile"] = [
        {
            "id": 401,
            "name": "Catalog Nimbus",
            "allowedLanguages": "mlt",
            "unlistedField": "preserve_this",
        }
    ]
    server.state["downloadclient"] = [
        {"id": 402, "name": "Spare Monorail", "enable": True}
    ]
    server.state["config/mediamanagement"] = {"id": 401, "renameBooks": True}

    desired = {
        "metadataprofile": [
            {"name": "Catalog Nimbus", "allowedLanguages": "fin,isl"}
        ],
        "downloadclient": [
            {
                "name": "Example spoken downloader",
                "enable": True,
                "implementation": "Sabnzbd",
                "configContract": "SabnzbdSettings",
                "fields": [{"name": "host", "value": "queue-fixture.example.invalid"}],
            }
        ],
        "config/mediamanagement": {"renameBooks": False},
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))

    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))

    res = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    # Changes are planned, so diff exits 1
    assert res.returncode == 1

    stdout = res.stdout
    assert "CREATE downloadclient Example spoken downloader" in stdout
    assert "UPDATE metadataprofile Catalog Nimbus allowedLanguages: mlt -> fin,isl" in stdout
    assert "UPDATE config/mediamanagement mediamanagement renameBooks: True -> False" in stdout
    assert "UNMANAGED downloadclient Spare Monorail" in stdout
    assert "unlistedField" not in stdout

    last_line = json.loads(stdout.strip().splitlines()[-1])
    assert last_line == {"action": "diff", "creates": 1, "updates": 2, "unmanaged": 1, "written": 0}


def test_dry_run_apply_zero_non_get_requests(tmp_path, fake_chaptarr):
    server = fake_chaptarr["server"]
    desired = {
        "downloadclient": [
            {
                "name": "Example spoken downloader",
                "enable": True,
                "implementation": "Sabnzbd",
                "configContract": "SabnzbdSettings",
            }
        ]
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))

    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))

    server.requests_log.clear()
    res = run_cli("apply", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res.returncode == 0

    non_get = [r for r in server.requests_log if r["method"] != "GET"]
    assert len(non_get) == 0, f"Expected 0 non-GET requests, got: {non_get}"

    last_line = json.loads(res.stdout.strip().splitlines()[-1])
    assert last_line == {"action": "apply", "creates": 1, "updates": 0, "unmanaged": 0, "written": 0}


def test_yes_without_backup_refused(tmp_path, fake_chaptarr):
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps({
        "downloadclient": [{
            "name": "Example spoken downloader",
            "implementation": "Sabnzbd",
            "configContract": "SabnzbdSettings",
        }]
    }))
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))

    res = run_cli("apply", "--desired", str(desired_file), "--keys-file", str(keys_file), "--yes", url=fake_chaptarr["url"])
    assert res.returncode != 0
    assert "backup" in (res.stderr + res.stdout).lower()


def test_yes_writes_planned_preserves_unlisted_never_delete(tmp_path, fake_chaptarr, fake_sab):
    server = fake_chaptarr["server"]
    server.state["downloadclient"] = [
        {
            "id": 410,
            "name": "Example spoken downloader",
            "enable": False,
            "topLevelUnlisted": "preserve_top",
            "fields": [
                {"name": "host", "value": "old_host"},
                {"name": "port", "value": 18371},
                {"name": "nestedUnlisted", "value": "preserve_nested"},
            ],
        }
    ]

    desired = {
        "downloadclient": [
            {
                "name": "Example spoken downloader",
                "enable": True,
                "fields": [
                    {"name": "host", "value": "queue-fixture.example.invalid"}
                ],
            },
            {
                "name": "Queue Flutember",
                "enable": True,
                "implementation": "Sabnzbd",
                "configContract": "SabnzbdSettings",
                "fields": [
                    *sab_fields(fake_sab)
                ],
            },
        ]
    }
    desired["sab_categories"] = sab_categories()
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))

    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    backup_file = tmp_path / "snapshot-fixture.json"

    server.requests_log.clear()
    res = run_cli(
        "apply", "--desired", str(desired_file), "--keys-file", str(keys_file),
        "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"]
    )
    assert res.returncode == 0
    assert backup_file.exists()

    # Never DELETE
    delete_reqs = [r for r in server.requests_log if r["method"] == "DELETE"]
    assert len(delete_reqs) == 0

    # Exactly planned writes: 1 PUT and 1 POST
    write_reqs = [r for r in server.requests_log if r["method"] in ("PUT", "POST")]
    assert len(write_reqs) == 2
    put_req = next(r for r in write_reqs if r["method"] == "PUT")
    post_req = next(r for r in write_reqs if r["method"] == "POST")

    assert put_req["path"] == "downloadclient/410"
    put_body = put_req["body"]
    assert put_body["topLevelUnlisted"] == "preserve_top"
    assert put_body["enable"] is True
    put_fields = {f["name"]: f for f in put_body["fields"]}
    assert put_fields["host"]["value"] == "queue-fixture.example.invalid"
    assert put_fields["port"]["value"] == 18371
    assert put_fields["nestedUnlisted"]["value"] == "preserve_nested"

    assert post_req["path"] == "downloadclient"
    assert post_req["body"]["name"] == "Queue Flutember"


def test_post_apply_rediff_clean_and_induced_drift(tmp_path, fake_chaptarr):
    server = fake_chaptarr["server"]
    server.state["config/mediamanagement"] = {"id": 401, "renameBooks": True}

    desired = {"config/mediamanagement": {"renameBooks": False}}
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))

    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    backup_file = tmp_path / "snapshot-fixture.json"

    # Clean apply
    res = run_cli(
        "apply", "--desired", str(desired_file), "--keys-file", str(keys_file),
        "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"]
    )
    assert res.returncode == 0

    # Induced drift: server returns 200 on PUT but does not persist state change
    server.induce_drift = True
    server.state["config/mediamanagement"] = {"id": 401, "renameBooks": True}

    res_drift = run_cli(
        "apply", "--desired", str(desired_file), "--keys-file", str(keys_file),
        "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"]
    )
    assert res_drift.returncode == 2
    assert "UPDATE config/mediamanagement" in res_drift.stdout


def test_comment_ignored(tmp_path, fake_chaptarr):
    server = fake_chaptarr["server"]
    server.state["config/mediamanagement"] = {"id": 401, "renameBooks": False}

    desired = {
        "_comment": "top-level note",
        "config/mediamanagement": {
            "renameBooks": False,
            "_comment": "section note",
        },
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))

    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))

    res = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res.returncode == 0
    assert "_comment" not in res.stdout
    last_line = json.loads(res.stdout.strip().splitlines()[-1])
    assert last_line == {"action": "diff", "creates": 0, "updates": 0, "unmanaged": 0, "written": 0}


def test_partial_apply_failure_keeps_backup_saved_before_first_write(tmp_path, fake_chaptarr):
    """Report partial failure with a backup of the pre-write state."""
    server = fake_chaptarr["server"]
    server.state["downloadclient"] = [
        {"id": 401, "name": "Violet Relay", "enable": False},
        {"id": 402, "name": "Citrine Relay", "enable": False},
    ]
    desired = {
        "downloadclient": [
            {"name": "Violet Relay", "enable": True},
            {"name": "Citrine Relay", "enable": True},
        ]
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    backup_file = tmp_path / "snapshot-fixture.json"

    backups_at_write = []
    server.before_write = lambda: backups_at_write.append(
        json.loads(backup_file.read_text()) if backup_file.is_file() else None
    )
    original = [row.copy() for row in server.state["downloadclient"]]

    # Allow 1st write to succeed, fail on 2nd write
    server.fail_write_after = 1

    res = run_cli("apply", "--desired", str(desired_file), "--keys-file", str(keys_file), "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"])
    assert res.returncode == 3
    assert "APPLY-FAILED PUT downloadclient/402 after 1 writes; restore from" in res.stdout
    last_line = json.loads(res.stdout.strip().splitlines()[-1])
    assert last_line["written"] == 1
    assert backup_file.is_file()
    assert [snapshot["downloadclient"] if snapshot else None for snapshot in backups_at_write] == [
        original, original,
    ]


def test_diff_exit_codes(tmp_path, fake_chaptarr):
    """diff returns 1 when changes planned, 0 when clean."""
    server = fake_chaptarr["server"]
    server.state["config/mediamanagement"] = {"id": 401, "renameBooks": True}

    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))

    # Clean diff -> rc 0
    desired_clean = {"config/mediamanagement": {"renameBooks": True}}
    d_clean_file = tmp_path / "same-state.json"
    d_clean_file.write_text(json.dumps(desired_clean))
    res_clean = run_cli("diff", "--desired", str(d_clean_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_clean.returncode == 0

    # Diff with planned change -> rc 1
    desired_dirty = {"config/mediamanagement": {"renameBooks": False}}
    d_dirty_file = tmp_path / "changed-state.json"
    d_dirty_file.write_text(json.dumps(desired_dirty))
    res_dirty = run_cli("diff", "--desired", str(d_dirty_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_dirty.returncode == 1


def test_export_reports_sections_drops_written(tmp_path, fake_chaptarr):
    """export reports sections dict with counts, drops written: 0, keeps key set for diff/apply."""
    server = fake_chaptarr["server"]
    server.state["tag"] = [{"id": 401, "label": "amber"}, {"id": 402, "label": "silver"}]
    server.state["downloadclient"] = [
        {"id": 401, "name": "Station Coral", "fields": []}
    ]
    server.state["config/mediamanagement"] = {"id": 401, "renameBooks": True}

    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    out_file = tmp_path / "export-fixture.json"

    res = run_cli("export", "--out", str(out_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res.returncode == 0
    last_line = json.loads(res.stdout.strip().splitlines()[-1])

    assert last_line["action"] == "export"
    assert "sections" in last_line
    assert last_line["sections"]["tag"] == 2
    assert last_line["sections"]["downloadclient"] == 1
    assert last_line["sections"]["config/mediamanagement"] == 1
    assert last_line["sections"]["remotepathmapping"] == 0
    assert "written" not in last_line


def test_post_apply_replan_failure_returns_3_with_restore_hint(tmp_path, fake_chaptarr, monkeypatch, capsys):
    desired_file = tmp_path / "d.json"
    desired_file.write_text(json.dumps({"config/mediamanagement": {"renameBooks": False}}))
    fake_chaptarr["server"].state["config/mediamanagement"] = {"id": 401, "renameBooks": True}
    keys_file = tmp_path / "k.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    backup = tmp_path / "b.json"

    orig = chaptarr_config.ChaptarrClient.plan
    calls = []

    def flaky(self, *a, **kw):
        calls.append(1)
        if len(calls) > 1:
            raise RuntimeError("boom")
        return orig(self, *a, **kw)

    monkeypatch.setattr(chaptarr_config.ChaptarrClient, "plan", flaky)
    monkeypatch.setattr(sys, "argv", [
        "chaptarr_config.py", "--url", fake_chaptarr["url"], "--keys-file", str(keys_file),
        "apply", "--desired", str(desired_file), "--yes", "--backup", str(backup)])
    assert chaptarr_config.main() == 3
    out = capsys.readouterr().out.strip().splitlines()
    assert f"restore from {backup}" in out[-2]
    assert json.loads(out[-1])["written"] >= 1
