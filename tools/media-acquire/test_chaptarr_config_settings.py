"""Public settings and export boundary tests for the configuration CLI."""
import json
from pathlib import Path

import pytest

from chaptarr_config_test_support import fake_chaptarr, run_cli


@pytest.mark.parametrize("setting", ["CHAPTARR_URL", "CHAPTARR_API", "invalid URL", "invalid keys"])
def test_invalid_connection_settings_exit_before_access(tmp_path, fake_chaptarr, monkeypatch, setting):
    """Report startup errors without requesting Chaptarr or writing an export."""
    monkeypatch.setenv("CHAPTARR_URL", fake_chaptarr["url"])
    monkeypatch.setenv("CHAPTARR_API", "example-auth-value")
    out = tmp_path / "export-fixture.json"
    args = ["export", "--out", str(out)]
    if setting == "invalid URL":
        args += ["--url", "http://example-auth-value@catalogue-fixture.example.invalid"]
    elif setting == "invalid keys":
        keys = tmp_path / "invalid.json"
        keys.write_text("invalid example-auth-value", encoding="utf-8")
        args += ["--keys-file", str(keys)]
    else:
        monkeypatch.delenv(setting)
    result = run_cli(*args)
    assert result.returncode == 2 and result.stderr
    assert "example-auth-value" not in result.stderr + result.stdout
    assert not out.exists() and not fake_chaptarr["server"].requests_log


@pytest.mark.parametrize("field", ["apiKey", "api_key", "password", "passkey", "token", "secret"])
@pytest.mark.parametrize("shape", ["key", "field name"])
def test_export_secret_by_name(tmp_path, fake_chaptarr, monkeypatch, field, shape):
    """Exercise all patterns in the export rule with nested keys and field names."""
    live = {field: "example-sensitive-value"} if shape == "key" else {
        "fields": [{"name": field, "value": "example-sensitive-value"}]
    }
    assert_export_scrubbed(tmp_path, fake_chaptarr, monkeypatch, live)


@pytest.mark.parametrize(("marker", "kind"), [
    ("privacy", "apikey"), ("privacy", "password"), ("type", "apikey"), ("type", "password"),
])
def test_export_secret_by_metadata(tmp_path, fake_chaptarr, monkeypatch, marker, kind):
    """Recognize opaque field names through each secret metadata marker."""
    live = {"fields": [{"name": "opaque", "value": "example-sensitive-value", marker: kind}]}
    assert_export_scrubbed(tmp_path, fake_chaptarr, monkeypatch, live)


def assert_export_scrubbed(tmp_path, fake_chaptarr, monkeypatch, live):
    """Check that the public CLI writes only redacted field values."""
    monkeypatch.setenv("CHAPTARR_API", "example-auth-value")
    fake_chaptarr["server"].state["notification"] = [{"name": "Citrine Capsule", "nested": live}]
    out = tmp_path / "export-fixture.json"
    result = run_cli("export", "--out", str(out), url=fake_chaptarr["url"])
    assert result.returncode == 0
    data = out.read_text(encoding="utf-8")
    assert "example-sensitive-value" not in data and "<redacted>" in data


def test_example_orders_dependencies_and_is_idempotent(tmp_path, fake_chaptarr, monkeypatch):
    """Apply the published example after a read-only preview."""
    monkeypatch.setenv("CHAPTARR_URL", fake_chaptarr["url"])
    monkeypatch.setenv("CHAPTARR_API", "example-auth-value")
    server = fake_chaptarr["server"]
    server.state["qualityprofile"] = [{"id": 431, "name": "Example spoken"}]
    desired = Path(__file__).with_name("chaptarr_config.example.json")
    args = ("--desired", str(desired))
    assert run_cli("diff", *args).returncode == 1
    assert run_cli("apply", *args).returncode == 0
    assert all(r["method"] == "GET" for r in server.requests_log)

    backup = tmp_path / "snapshot-fixture.json"
    result = run_cli("apply", *args, "--yes", "--backup", str(backup))
    assert result.returncode == 0, result.stdout
    writes = [(r["path"], r["body"]) for r in server.requests_log if r["method"] != "GET"]
    assert [path for path, _ in writes] == [
        "tag", "tag", "tag", "metadataprofile", "rootfolder", "rootfolder", "rootfolder",
        "rootfolder", "config/mediamanagement/401", "config/naming/401",
    ]
    assert [body["audiobookTags"] for path, body in writes if path == "rootfolder"] == [
        [3], [1], [2, 3], [1, 2],
    ]
    assert json.loads(backup.read_text(encoding="utf-8"))["rootfolder"] == []
    assert run_cli("diff", *args).returncode == 0


def test_diff_redacts_nested_secrets(tmp_path, fake_chaptarr, monkeypatch):
    """Format changed nested API data without exposing credentials."""
    monkeypatch.setenv("CHAPTARR_API", "example-auth-value")
    fake_chaptarr["server"].state["notification"] = [
        {"id": 402, "name": "Citrine Capsule", "options": {"password": "prior-confidential-value", "level": 1}}
    ]
    desired = tmp_path / "wanted-fixture.json"
    desired.write_text(json.dumps({
        "notification": [{"name": "Citrine Capsule",
                          "options": {"password": "next-confidential-value", "level": 2}}]
    }), encoding="utf-8")
    result = run_cli("diff", "--desired", str(desired), url=fake_chaptarr["url"])
    assert result.returncode == 1
    assert "confidential-value" not in result.stdout + result.stderr
    assert "<redacted>" in result.stdout


def test_diff_preserves_values_from_unused_key_entries(tmp_path, fake_chaptarr):
    """Only credentials in use should be withheld from the plan."""
    keys = tmp_path / "credentials-fixture.json"
    keys.write_text(json.dumps({"CHAPTARR_API": "credential-for-fixture", "WORKSPACE": "cobalt-aisle"}))
    desired = tmp_path / "wanted-fixture.json"
    desired.write_text(json.dumps({"config/mediamanagement": {"recycleBin": "/demo/cobalt-aisle"}}))
    fake_chaptarr["server"].state["config/mediamanagement"]["recycleBin"] = "/demo/old-bin"
    result = run_cli("diff", "--keys-file", str(keys), "--desired", str(desired), url=fake_chaptarr["url"])
    assert result.returncode == 1
    assert "/demo/cobalt-aisle" in result.stdout


@pytest.mark.parametrize("credential", ["CHAPTARR_API", "SABNZBD_API"])
def test_diff_redacts_dedicated_api_credentials(tmp_path, fake_chaptarr, credential):
    """Mask a configured API credential if it appears in a plan line."""
    keys = tmp_path / "credentials-fixture.json"
    values = {"CHAPTARR_API": "cello-access-fixture", "SABNZBD_API": "marimba-access-fixture"}
    keys.write_text(json.dumps(values), encoding="utf-8")
    desired = tmp_path / "wanted-fixture.json"
    desired.write_text(json.dumps({"config/mediamanagement": {
        "recycleBin": f"/demo/{values[credential]}",
    }}), encoding="utf-8")
    result = run_cli("diff", "--keys-file", str(keys), "--desired", str(desired), url=fake_chaptarr["url"])
    assert result.returncode == 1
    assert "/demo/<redacted>" in result.stdout
    assert values[credential] not in result.stdout + result.stderr
