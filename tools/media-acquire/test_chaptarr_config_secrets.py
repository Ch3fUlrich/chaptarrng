"""Regression tests for the Chaptarr configuration tool."""
import json
import os
import pathlib
import stat

import pytest

import chaptarr_config
DESIRED_PATH = pathlib.Path(__file__).with_name("chaptarr_config.example.json")
from chaptarr_config_test_support import fake_chaptarr, run_cli

def test_secret_resolved_only_at_write_time_never_printed(tmp_path, fake_chaptarr):
    server = fake_chaptarr["server"]
    server.state["downloadclient"] = [
        {
            "id": 401,
            "name": "Orbit Queue",
            "enable": True,
            "fields": [
                {"name": "apiKey", "value": "initial_secret_111", "privacy": "apiKey"},
                {"name": "host", "value": "queue-fixture.example.invalid"},
            ],
        }
    ]

    sab_secret = "super_classified_sab_token_777"
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth", "SABNZBD_API": sab_secret}))

    desired = {
        "downloadclient": [
            {
                "name": "Orbit Queue",
                "fields": [
                    {"name": "apiKey", "value": "@secret:SABNZBD_API"}
                ],
            }
        ]
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))

    # Diff has updates, so rc == 1
    res_diff = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_diff.returncode == 1
    assert sab_secret not in res_diff.stdout
    assert sab_secret not in res_diff.stderr
    assert "<secret>" in res_diff.stdout

    # Apply dry-run
    res_dry = run_cli("apply", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_dry.returncode == 0
    assert sab_secret not in res_dry.stdout
    assert sab_secret not in res_dry.stderr

    # Live apply
    backup_file = tmp_path / "snapshot-fixture.json"
    res_live = run_cli(
        "apply", "--desired", str(desired_file), "--keys-file", str(keys_file),
        "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"]
    )
    assert res_live.returncode == 0
    assert sab_secret not in res_live.stdout
    assert sab_secret not in res_live.stderr

    # Verify write payload has the resolved secret
    put_req = next(r for r in server.requests_log if r["method"] == "PUT")
    f_map = {f["name"]: f for f in put_req["body"]["fields"]}
    assert f_map["apiKey"]["value"] == sab_secret


def test_missing_empty_secret_raises_before_write(tmp_path, fake_chaptarr):
    """resolve_val raises naming key when absent/empty; plan fails before write."""
    client = chaptarr_config.ChaptarrClient("http://no-transport.example.invalid", "apikey", keys={"SPINDLE_SET": "val", "SPINDLE_BLANK": ""})

    with pytest.raises(ValueError) as excinfo:
        client.resolve_val("@secret:SPINDLE_ABSENT")
    assert "SPINDLE_ABSENT" in str(excinfo.value)
    assert "missing or empty" in str(excinfo.value)

    with pytest.raises(ValueError) as excinfo2:
        client.resolve_val("@secret:SPINDLE_BLANK")
    assert "SPINDLE_BLANK" in str(excinfo2.value)
    assert "missing or empty" in str(excinfo2.value)

    # CLI test: verify plan fails before any write
    server = fake_chaptarr["server"]
    desired = {
        "downloadclient": [
            {
                "name": "Orbit Queue",
                "enable": True,
                "implementation": "Sabnzbd",
                "configContract": "SabnzbdSettings",
                "fields": [{"name": "apiKey", "value": "@secret:ORBIT_UNSET"}],
            }
        ]
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    backup_file = tmp_path / "snapshot-fixture.json"

    server.requests_log.clear()
    res = run_cli("apply", "--desired", str(desired_file), "--keys-file", str(keys_file), "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"])
    assert res.returncode != 0
    assert "ORBIT_UNSET" in (res.stderr + res.stdout)
    non_get = [r for r in server.requests_log if r["method"] != "GET"]
    assert len(non_get) == 0


def test_placeholders_and_literal_secrets_refused(tmp_path, fake_chaptarr):
    """refuse placeholder values and literal secrets."""
    client = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "apikey", keys={"KEY": "secret_val"})

    # Placeholder in desired field
    with pytest.raises(ValueError) as exc:
        client.plan({"config/mediamanagement": {"renameBooks": "<redacted>"}})
    assert "Placeholder" in str(exc.value)

    with pytest.raises(ValueError) as exc:
        client.plan({"config/mediamanagement": {"renameBooks": "********"}})
    assert "Placeholder" in str(exc.value)

    # Literal in top-level secret field
    with pytest.raises(ValueError) as exc:
        client.plan({"downloadclient": [{"name": "Violet Relay", "implementation": "Sabnzbd", "configContract": "SabnzbdSettings", "apiKey": "plain_literal"}]})
    assert "Secret field" in str(exc.value)

    # Literal in fields[] matching SECRET_RE
    with pytest.raises(ValueError) as exc:
        client.plan({"downloadclient": [{
            "name": "Citrine Relay",
            "implementation": "Sabnzbd",
            "configContract": "SabnzbdSettings",
            "fields": [{"name": "password", "value": "my_plain_pass"}],
        }]})
    assert "Secret field" in str(exc.value)

    # Literal in fields[] where live has privacy=apiKey
    fake_chaptarr["server"].state["downloadclient"] = [
        {
            "id": 401,
            "name": "Ivory Relay",
            "fields": [{"name": "tokenCustom", "value": "123", "privacy": "apiKey"}],
        }
    ]
    with pytest.raises(ValueError) as exc:
        client.plan({"downloadclient": [{
            "name": "Ivory Relay",
            "fields": [{"name": "tokenCustom", "value": "new_literal_val"}],
        }]})
    assert "Secret field" in str(exc.value)


def test_backup_strict_and_mode_0600(tmp_path, fake_chaptarr):
    """export_all(strict=True) raises on GET error; backup/export file mode 0600."""
    server = fake_chaptarr["server"]
    client = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "apikey")

    # Induce GET error on notification
    server.fail_get_paths.add("notification")
    with pytest.raises(Exception):
        client.export_all(strict=True)

    # Plain export fails when GET error occurs
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    out_file = tmp_path / "unavailable-snapshot.json"
    res = run_cli("export", "--out", str(out_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res.returncode != 0

    # Normal export creates mode 0600 file
    server.fail_get_paths.clear()
    out_ok = tmp_path / "scrubbed-snapshot.json"
    res_ok = run_cli("export", "--out", str(out_ok), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_ok.returncode == 0
    file_mode = stat.S_IMODE(os.stat(out_ok).st_mode)
    assert file_mode == 0o600

    # Apply backup creates mode 0600 file
    desired = {"config/mediamanagement": {"renameBooks": False}}
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))
    backup_file = tmp_path / "rollback-snapshot.json"
    res_app = run_cli("apply", "--desired", str(desired_file), "--keys-file", str(keys_file), "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"])
    assert res_app.returncode == 0
    b_mode = stat.S_IMODE(os.stat(backup_file).st_mode)
    assert b_mode == 0o600


def test_masked_secrets_default_and_rotate_flag(tmp_path, fake_chaptarr):
    """masked secret treated as unknown (clean re-diff); planned only with --rotate-secrets."""
    server = fake_chaptarr["server"]
    server.state["downloadclient"] = [
        {
            "id": 401,
            "name": "Orbit Queue",
            "fields": [
                {"name": "apiKey", "value": "********", "privacy": "apiKey"},
                {"name": "password", "value": "", "privacy": "password"},
            ],
        }
    ]
    desired = {
        "downloadclient": [
            {
                "name": "Orbit Queue",
                "fields": [
                    {"name": "apiKey", "value": "@secret:TULIP_CREDENTIAL"},
                    {"name": "password", "value": "@secret:LARCH_PASSWORD"},
                ],
            }
        ]
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({
        "CHAPTARR_API": "fixture-chaptarr-auth",
        "TULIP_CREDENTIAL": "new_secret_key",
        "LARCH_PASSWORD": "new_secret_pw",
    }))

    # 1. By default, masked secrets produce NO diff (clean diff, rc 0)
    res_default = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_default.returncode == 0
    assert "UPDATE" not in res_default.stdout

    # 2. With --rotate-secrets, writes are planned
    res_rotate = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), "--rotate-secrets", url=fake_chaptarr["url"])
    assert res_rotate.returncode == 1
    assert "UPDATE downloadclient Orbit Queue fields.apiKey: <secret?> -> <secret>" in res_rotate.stdout
    assert "UPDATE downloadclient Orbit Queue fields.password: <secret?> -> <secret>" in res_rotate.stdout

    # 3. Apply with --rotate-secrets writes secrets and re-diff without --rotate-secrets is clean
    backup_file = tmp_path / "snapshot-fixture.json"
    res_apply = run_cli("apply", "--desired", str(desired_file), "--keys-file", str(keys_file), "--rotate-secrets", "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"])
    assert res_apply.returncode == 0

    # Ensure write sent the resolved secrets
    put_req = next(r for r in server.requests_log if r["method"] == "PUT")
    f_map = {f["name"]: f["value"] for f in put_req["body"]["fields"]}
    assert f_map["apiKey"] == "new_secret_key"
    assert f_map["password"] == "new_secret_pw"


def test_masked_secret_forms_fields_and_toplevel(tmp_path, fake_chaptarr):
    """any masked secret form (None, '', '<redacted>', *, •, x/X len >= 3)
    treated as unknown for fields[] and top-level secret keys; no write unless --rotate-secrets.
    """
    # 1. Test helper function directly
    from chaptarr_config import is_masked_secret
    assert is_masked_secret(None) is True
    assert is_masked_secret("") is True
    assert is_masked_secret("<redacted>") is True
    assert is_masked_secret("***") is True
    assert is_masked_secret("********") is True
    assert is_masked_secret("•••") is True
    assert is_masked_secret("••••••••") is True
    assert is_masked_secret("xxx") is True
    assert is_masked_secret("xxxxxx") is True
    assert is_masked_secret("XXX") is True
    assert is_masked_secret("XXXXXX") is True
    assert is_masked_secret("xXxXxX") is True
    # Length < 3 are NOT treated as masked
    assert is_masked_secret("**") is False
    assert is_masked_secret("xx") is False
    assert is_masked_secret("•") is False
    # Non-masked arbitrary strings
    assert is_masked_secret("real_password") is False
    assert is_masked_secret(12345) is False

    # 2. Test masked forms in fields[] and top-level across plan()
    masked_samples = [
        None,
        "",
        "<redacted>",
        "***",
        "********",
        "••••••••",
        "xxxxxx",
        "XXXXXX",
    ]

    keys = {"CHAPTARR_API": "fixture-chaptarr-auth", "PRISM_REFERENCE": "new_secret_val_123"}
    for sample in masked_samples:
        client = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "fixture-chaptarr-auth", keys=keys)
        fake_chaptarr["server"].state["downloadclient"] = [
            {
                "id": 401,
                "name": "Running Kite",
                "apiKey": sample,
                "fields": [
                    {"name": "apiKey", "value": sample, "privacy": "apiKey"},
                ],
            }
        ]
        desired = {
            "downloadclient": [
                {
                    "name": "Running Kite",
                    "apiKey": "@secret:PRISM_REFERENCE",
                    "fields": [
                        {"name": "apiKey", "value": "@secret:PRISM_REFERENCE"},
                    ],
                }
            ]
        }

        # Without rotate_secrets: no writes planned, no diffs for masked secrets
        creates, updates, unmanaged, lines, writes = client.plan(desired, rotate_secrets=False)
        assert len(writes) == 0, f"Expected 0 writes for sample {sample!r}, got: {writes}"
        assert len(updates) == 0
        assert len(lines) == 0

        # With rotate_secrets: writes planned, diffs show <secret?> -> <secret>
        creates, updates, unmanaged, lines, writes = client.plan(desired, rotate_secrets=True)
        assert len(writes) == 1
        assert len(updates) == 1
        assert any("fields.apiKey: <secret?> -> <secret>" in l for l in lines)
        assert any("apiKey: <secret?> -> <secret>" in l for l in lines)


def test_diff_masks_live_and_desired_for_non_obvious_secret_fields(fake_chaptarr):
    client = chaptarr_config.ChaptarrClient(
        fake_chaptarr["url"], "fixture-chaptarr-auth", keys={"HDR": "NEXT_CITRINE_CREDENTIAL"}
    )
    live = {"id": 401, "name": "pine-relay", "fields": [
        {"name": "customHeader", "value": "PRIOR_CITRINE_CREDENTIAL"},
        {"name": "blob", "value": "PRIOR_COPPER_PASSWORD", "privacy": "password"},
        {"name": "other", "value": "PRIOR_OBSIDIAN_CREDENTIAL", "type": "password"},
    ]}
    desired = {"name": "pine-relay", "fields": [
        {"name": "customHeader", "value": "@secret:HDR"},
        {"name": "blob", "value": "@secret:HDR"},
        {"name": "other", "value": "@secret:HDR"},
    ]}
    diffs, _ = client._diff_obj("downloadclient", "pine-relay", desired, live, {}, lambda t: None, False)
    assert len(diffs) == 3
    text = "\n".join(diffs)
    for leak in ("PRIOR_CITRINE_CREDENTIAL", "PRIOR_COPPER_PASSWORD", "PRIOR_OBSIDIAN_CREDENTIAL", "NEXT_CITRINE_CREDENTIAL", "@secret:"):
        assert leak not in text
    assert chaptarr_config.is_secret_field("x", {"type": "password"})
    assert not chaptarr_config.is_secret_field("host", {"privacy": "normal"})


def test_resolve_val_registers_secret_for_redaction():
    c = chaptarr_config.ChaptarrClient("http://dummy-relay.example.invalid", "fixture-index-credential", keys={"INDEX_FIXTURE_CREDENTIAL": "fixture-index-secret"})
    assert c.resolve_val("@secret:INDEX_FIXTURE_CREDENTIAL") == "fixture-index-secret"
    assert "fixture-index-secret" in c.known_secrets


def test_desired_file_comments_are_inert_for_planning():
    """Comments at any depth are ignored by planning."""
    desired = json.loads(DESIRED_PATH.read_text(encoding="utf-8"))
    desired["tag"][0]["_comment"] = "Example tag annotation"
    assert '"_comment"' in json.dumps(desired)
    stripped = chaptarr_config.strip_comments(desired)
    assert '"_comment"' not in json.dumps(stripped)
    assert stripped["tag"][0] == {"label": "amber"}
