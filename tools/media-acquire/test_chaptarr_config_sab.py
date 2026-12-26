"""Regression tests for the Chaptarr configuration tool."""
import json

import pytest

import chaptarr_config
from chaptarr_config_test_support import (
    fake_chaptarr, fake_sab, run_cli, sab_categories, sab_fields,
)

@pytest.mark.parametrize("missing_port", [False, True])
def test_partial_sab_preflight_uses_effective_port(tmp_path, fake_chaptarr, fake_sab, missing_port):
    server = fake_chaptarr["server"]
    fields = sab_fields(fake_sab)
    if missing_port:
        fields = [f for f in fields if f["name"] != "port"]
    fields.append({"name": "password"})    # a live client gives an empty field back without "value"
    server.state["downloadclient"] = [{
        "id": 410, "name": "Incomplete Relay", "implementation": "Sabnzbd",
        "enable": False, "fields": fields,
    }]
    desired = {
        "downloadclient": [{"name": "Incomplete Relay", "enable": True,
                            "fields": [{"name": "host", "value": "127.0.0.1"}]}],
        "sab_categories": sab_categories(),
        "tag": [{"label": "preflight-before-any-write"}],
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth", "SABNZBD_API": "fake"}))
    result = run_cli("apply", "--desired", str(desired_file), "--keys-file", str(keys_file),
                     "--yes", "--backup", str(tmp_path / "snapshot-fixture.json"), url=fake_chaptarr["url"])
    writes = [r for r in server.requests_log if r["method"] in ("POST", "PUT", "DELETE")]
    if missing_port:
        assert result.returncode == 4
        assert "missing config key port" in result.stdout
        assert writes == []
        assert fake_sab.calls == []
    else:
        assert result.returncode == 0, result.stdout
        assert len(fake_sab.calls) == 1
        payload = next(r["body"] for r in writes if r["method"] == "PUT")
        assert {f["name"]: f.get("value") for f in payload["fields"]}["port"] == fake_sab.server_port


def test_diff_lacking_sabnzbd_api_against_masked_returns_0(tmp_path, fake_chaptarr):
    """diff with keys lacking SABNZBD_API against a masked live value plans nothing -> rc 0, no exception."""
    server = fake_chaptarr["server"]
    server.state["downloadclient"] = [
        {
            "id": 401,
            "name": "Example spoken downloader",
            "enable": True,
            "fields": [
                {"name": "host", "value": "queue-fixture.example.invalid"},
                {"name": "apiKey", "value": "********", "privacy": "apiKey"},
            ],
        }
    ]

    desired = {
        "downloadclient": [
            {
                "name": "Example spoken downloader",
                "enable": True,
                "fields": [
                    {"name": "host", "value": "queue-fixture.example.invalid"},
                    {"name": "apiKey", "value": "@secret:SABNZBD_API"},
                ],
            }
        ]
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))

    # Keys file without SABNZBD_API
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))

    res = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res.returncode == 0
    assert res.stderr == ""
    assert "UPDATE" not in res.stdout
    last_line = json.loads(res.stdout.strip().splitlines()[-1])
    assert last_line == {"action": "diff", "creates": 0, "updates": 0, "unmanaged": 0, "written": 0}


def test_diff_lacking_sabnzbd_api_against_non_masked_returns_1(tmp_path, fake_chaptarr):
    """diff with keys lacking SABNZBD_API against a non-masked live value prints UPDATE ... <secret?> -> <secret> -> rc 1, no exception."""
    server = fake_chaptarr["server"]
    server.state["downloadclient"] = [
        {
            "id": 401,
            "name": "Example spoken downloader",
            "enable": True,
            "fields": [
                {"name": "host", "value": "queue-fixture.example.invalid"},
                {"name": "apiKey", "value": "old_plaintext_key", "privacy": "apiKey"},
            ],
        }
    ]

    desired = {
        "downloadclient": [
            {
                "name": "Example spoken downloader",
                "enable": True,
                "fields": [
                    {"name": "host", "value": "queue-fixture.example.invalid"},
                    {"name": "apiKey", "value": "@secret:SABNZBD_API"},
                ],
            }
        ]
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))

    # Keys file without SABNZBD_API
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))

    res = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res.returncode == 1
    assert res.stderr == ""
    assert "UPDATE downloadclient Example spoken downloader fields.apiKey: <secret?> -> <secret>" in res.stdout
    last_line = json.loads(res.stdout.strip().splitlines()[-1])
    assert last_line == {"action": "diff", "creates": 0, "updates": 1, "unmanaged": 0, "written": 0}


def test_diff_lacking_sabnzbd_api_toplevel_secret(tmp_path, fake_chaptarr):
    """diff with keys lacking a top-level secret against masked plans nothing (rc 0), against non-masked prints diff (rc 1)."""
    server = fake_chaptarr["server"]
    server.state["downloadclient"] = [
        {
            "id": 401,
            "name": "Orbit Queue",
            "apiKey": "********",
        }
    ]

    desired = {
        "downloadclient": [
            {
                "name": "Orbit Queue",
                "apiKey": "@secret:SABNZBD_API",
            }
        ]
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))

    # Masked live value -> rc 0, no exception
    res_masked = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_masked.returncode == 0
    assert "UPDATE" not in res_masked.stdout

    # Non-masked live value -> rc 1, prints UPDATE ... <secret?> -> <secret>
    server.state["downloadclient"][0]["apiKey"] = "plain_unmasked_value"
    res_unmasked = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_unmasked.returncode == 1
    assert "UPDATE downloadclient Orbit Queue apiKey: <secret?> -> <secret>" in res_unmasked.stdout


def test_apply_lacking_sabnzbd_api_raises_zero_writes(tmp_path, fake_chaptarr):
    """apply with keys lacking SABNZBD_API raises an error before writing, resulting in zero writes."""
    server = fake_chaptarr["server"]
    server.state["downloadclient"] = [
        {
            "id": 401,
            "name": "Example spoken downloader",
            "enable": True,
            "fields": [
                {"name": "host", "value": "queue-fixture.example.invalid"},
                {"name": "apiKey", "value": "********", "privacy": "apiKey"},
            ],
        }
    ]

    desired = {
        "downloadclient": [
            {
                "name": "Example spoken downloader",
                "enable": True,
                "fields": [
                    {"name": "host", "value": "queue-fixture.example.invalid"},
                    {"name": "apiKey", "value": "@secret:SABNZBD_API"},
                ],
            }
        ]
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))

    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    backup_file = tmp_path / "snapshot-fixture.json"

    # 1. Live apply with --yes and --backup
    server.requests_log.clear()
    res_live = run_cli(
        "apply", "--desired", str(desired_file), "--keys-file", str(keys_file),
        "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"]
    )
    assert res_live.returncode == 4
    assert "ERROR downloadclient Example spoken downloader: Secret 'SABNZBD_API' is missing or empty in keys file" in res_live.stdout
    assert not backup_file.exists()
    non_get = [r for r in server.requests_log if r["method"] != "GET"]
    assert len(non_get) == 0, f"Expected 0 writes, got: {non_get}"

    # 2. Dry-run apply (without --yes)
    server.requests_log.clear()
    res_dry = run_cli(
        "apply", "--desired", str(desired_file), "--keys-file", str(keys_file),
        url=fake_chaptarr["url"]
    )
    assert res_dry.returncode == 4
    assert "ERROR downloadclient Example spoken downloader: Secret 'SABNZBD_API' is missing or empty in keys file" in res_dry.stdout
    non_get = [r for r in server.requests_log if r["method"] != "GET"]
    assert len(non_get) == 0, f"Expected 0 writes, got: {non_get}"


def test_export_lacking_sabnzbd_api_succeeds(tmp_path, fake_chaptarr):
    """export needs only CHAPTARR_API; keys lacking SABNZBD_API succeeds with rc 0."""
    server = fake_chaptarr["server"]
    server.state["downloadclient"] = [
        {
            "id": 401,
            "name": "Example spoken downloader",
            "fields": [{"name": "apiKey", "value": "some_secret_key", "privacy": "apiKey"}],
        }
    ]

    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    out_file = tmp_path / "export-fixture.json"

    res = run_cli("export", "--out", str(out_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res.returncode == 0
    assert out_file.exists()
    data = json.loads(out_file.read_text())
    assert "downloadclient" in data


def test_diff_lacking_non_sabnzbd_secret_raises(tmp_path, fake_chaptarr):
    """diff mode tolerates ONLY missing SABNZBD_API; any other missing secret raises in diff too."""
    server = fake_chaptarr["server"]
    server.state["downloadclient"] = [
        {
            "id": 401,
            "name": "Running Kite",
            "fields": [
                {"name": "apiKey", "value": "********", "privacy": "apiKey"},
                {"name": "password", "value": "********", "privacy": "password"},
            ],
        }
    ]

    # Desired has missing SABNZBD_API (tolerated in diff) AND missing QUARTZ_SECRET (must raise in diff)
    desired = {
        "downloadclient": [
            {
                "name": "Running Kite",
                "fields": [
                    {"name": "apiKey", "value": "@secret:SABNZBD_API"},
                    {"name": "password", "value": "@secret:QUARTZ_SECRET"},
                ],
            }
        ]
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))

    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))

    res = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res.returncode == 4
    assert "ERROR downloadclient Running Kite: Secret 'QUARTZ_SECRET' is missing or empty in keys file" in res.stdout

    # Also test empty non-SABNZBD_API secret in keys
    keys_empty = tmp_path / "keys_empty.json"
    keys_empty.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth", "QUARTZ_SECRET": ""}))
    res_empty = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_empty), url=fake_chaptarr["url"])
    assert res_empty.returncode == 4
    assert "ERROR downloadclient Running Kite: Secret 'QUARTZ_SECRET' is missing or empty in keys file" in res_empty.stdout


def test_diff_tolerate_only_missing_sabnzbd_api_unit(fake_chaptarr):
    """Unit test for resolve_val and plan: diff mode tolerates ONLY SABNZBD_API; others raise."""
    keys = {"CHAPTARR_API": "fixture-chaptarr-auth"}
    client_diff = chaptarr_config.ChaptarrClient(
        fake_chaptarr["url"], "fixture-chaptarr-auth", keys=keys, action="diff"
    )

    # resolve_val behavior in diff mode
    assert client_diff.resolve_val("@secret:SABNZBD_API") is None
    with pytest.raises(ValueError) as exc1:
        client_diff.resolve_val("@secret:FLINT_GATEWAY")
    assert "FLINT_GATEWAY" in str(exc1.value)

    # plan with only SABNZBD_API succeeds in diff mode
    desired_sab_only = {
        "downloadclient": [
            {
                "name": "Orbit Queue",
                "fields": [{"name": "apiKey", "value": "@secret:SABNZBD_API"}],
            }
        ]
    }
    fake_chaptarr["server"].state["downloadclient"] = [
        {"id": 401, "name": "Orbit Queue", "fields": [{"name": "apiKey", "value": "********", "privacy": "apiKey"}]}
    ]
    # No error raised during plan:
    client_diff.plan(desired_sab_only)

    # plan with FLINT_GATEWAY collects error in diff mode
    desired_other = {
        "downloadclient": [
            {
                "name": "Orbit Queue",
                "fields": [{"name": "password", "value": "@secret:ONYX_CREDENTIAL"}],
            }
        ]
    }
    client_diff.plan(desired_other)
    assert any("ONYX_CREDENTIAL" in err.message for err in client_diff.errors)

    # In apply mode: SABNZBD_API is NOT tolerated when missing
    client_apply = chaptarr_config.ChaptarrClient(
        fake_chaptarr["url"], "fixture-chaptarr-auth", keys=keys, action="apply"
    )
    with pytest.raises(ValueError) as exc3:
        client_apply.resolve_val("@secret:SABNZBD_API")
    assert "SABNZBD_API" in str(exc3.value)

    client_apply.plan(desired_sab_only)
    assert any("SABNZBD_API" in err.message for err in client_apply.errors)


def test_effective_sab_clients_maps_an_unnamed_put_by_live_id():
    live = [{"id": 410, "name": "Queue Flute", "fields": [{"name": "port", "value": 1}]}]
    payload = {"fields": [{"name": "port", "value": 2}]}  # name only in the path
    out = chaptarr_config.effective_sab_clients({"downloadclient": [{"name": "Queue Flute"}]}, live,
                                                [("PUT", "downloadclient/410", payload)])
    assert out == [payload]


def test_effective_sab_clients_refuses_an_unnamed_write_it_cannot_map():
    with pytest.raises(ValueError, match="unnamed downloadclient write"):
        chaptarr_config.effective_sab_clients({"downloadclient": []}, [],
                                              [("POST", "downloadclient", {"fields": []})])


def test_effective_sab_clients_refuses_a_desired_client_neither_planned_nor_live():
    with pytest.raises(ValueError, match="no planned or live client"):
        chaptarr_config.effective_sab_clients({"downloadclient": [{"name": "Queue Absent"}]}, [], [])


@pytest.mark.parametrize("write", [("DELETE", "downloadclient/410", {}), ("PUT", "downloadclient/410", None),
                                   ("PUT", "downloadclient/410", ["not", "a", "mapping"])])
def test_effective_sab_clients_refuses_unexpected_writes(write):
    live = [{"id": 410, "name": "Queue Flute", "fields": []}]
    with pytest.raises(ValueError, match="unexpected downloadclient write"):
        chaptarr_config.effective_sab_clients({"downloadclient": [{"name": "Queue Flute"}]}, live, [write])
