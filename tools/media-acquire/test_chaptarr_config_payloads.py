"""Regression tests for the Chaptarr configuration tool."""
import json

import pytest

import chaptarr_config
from chaptarr_config_test_support import FakeChaptarrHandler, fake_chaptarr, run_cli

def test_no_literal_secret_in_create_payload_and_write_guard(tmp_path, fake_chaptarr):
    """The create planner resolves all field attributes without swallowing ValueError,
    ensures no literal @secret reaches payload, and write guard refuses @secret or deferred tags.
    """
    client = chaptarr_config.ChaptarrClient(
        fake_chaptarr["url"], "fixture-chaptarr-auth", keys={"ORBIT_VALID": "secret_123"}, allow_write=True
    )

    # 1. Non-value field attribute with missing secret collects PlanError and never writes literal @secret
    desired_create = {
        "downloadclient": [
            {
                "name": "Proposed Lantern",
                "implementation": "Sabnzbd",
                "configContract": "SabnzbdSettings",
                "fields": [
                    {"name": "host", "value": "localhost", "customHeader": "@secret:ORBIT_ABSENT"},
                ],
            }
        ]
    }
    creates, updates, unmanaged, lines, writes = client.plan(desired_create)
    assert len(client.errors) == 1
    assert client.errors[0].section == "downloadclient"
    assert client.errors[0].name == "Proposed Lantern"
    assert "ORBIT_ABSENT" in client.errors[0].message
    assert len(writes) == 0

    # Test direct _build_create output:
    resolve_tag_dummy = lambda t: t
    built = client._build_create("downloadclient", desired_create["downloadclient"][0], resolve_tag_dummy)
    field = built["fields"][0]
    assert field["customHeader"] == "<secret>"
    assert "@secret:" not in json.dumps(built)

    # 2. Non-value field attribute with known secret resolves properly
    desired_create_known = {
        "downloadclient": [
            {
                "name": "Proposed Lantern Known",
                "implementation": "Sabnzbd",
                "configContract": "SabnzbdSettings",
                "fields": [
                    {"name": "host", "value": "localhost", "customHeader": "@secret:ORBIT_VALID"},
                ],
            }
        ]
    }
    client.errors.clear()
    built_known = client._build_create("downloadclient", desired_create_known["downloadclient"][0], resolve_tag_dummy)
    assert built_known["fields"][0]["customHeader"] == "secret_123"

    # 3. Final guard before every write: refuse with ApplyError on @secret or deferred tag
    with pytest.raises(chaptarr_config.ApplyError) as exc_sec:
        client._write("POST", "downloadclient", {"name": "pine-relay", "token": "@secret:LEAKED"})
    assert isinstance(exc_sec.value.cause, ValueError)
    assert "unresolved marker" in str(exc_sec.value).lower()

    with pytest.raises(chaptarr_config.ApplyError) as exc_tag:
        client._write("POST", "downloadclient", {"name": "pine-relay", "tag": "__deferred_tag__:bad"})
    assert isinstance(exc_tag.value.cause, ValueError)
    assert "unresolved marker" in str(exc_tag.value).lower()

    with pytest.raises(chaptarr_config.ApplyError) as exc_marker:
        client._write("POST", "downloadclient", {"name": "pine-relay", "tag": "__deferred_tag__"})
    assert isinstance(exc_marker.value.cause, ValueError)
    assert "unresolved marker" in str(exc_marker.value).lower()

    # Apply_plan also raises ApplyError
    with pytest.raises(chaptarr_config.ApplyError):
        client.apply_plan([("POST", "downloadclient", {"name": "pine-relay", "api": "@secret:FOO"})])


def test_deferred_tag_runtime_error_is_apply_failed_exit_3(tmp_path, fake_chaptarr):
    """A deferred tag resolution failure inside per-write try produces
    APPLY-FAILED line + JSON line + exit 3 instead of unhandled traceback.
    """
    server = fake_chaptarr["server"]
    server.state["tag"] = []
    server.state["downloadclient"] = [
        {"id": 405, "name": "Station Flax", "tags": []}
    ]

    client = chaptarr_config.ChaptarrClient(
        fake_chaptarr["url"], "fixture-chaptarr-auth", allow_write=True
    )

    # Direct apply_plan call raises ApplyError wrapping the RuntimeError
    writes = [("PUT", "downloadclient/405", {"tags": ["__deferred_tag__:absent-zinc"]})]
    with pytest.raises(chaptarr_config.ApplyError) as exc:
        client.apply_plan(writes)
    assert exc.value.method == "PUT"
    assert exc.value.path == "downloadclient/405"
    assert exc.value.written == 0
    assert isinstance(exc.value.cause, RuntimeError)
    assert "Deferred tag 'absent-zinc' could not be resolved" in str(exc.value.cause)

    # CLI apply: returns exit 3 with APPLY-FAILED and last line JSON written=1
    desired_with_planned = {
        "tag": [{"label": "staged-leaf"}],
        "downloadclient": [
            {"name": "Station Flax", "tags": ["staged-leaf"]}
        ]
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired_with_planned))
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    backup_file = tmp_path / "snapshot-fixture.json"

    # Simulate tag creation returning success without adding 'staged-leaf' label to live tags
    orig_post = FakeChaptarrHandler.do_POST
    def custom_post(self_handler):
        if getattr(self_handler.server, "drop_tag_label", False) and "tag" in self_handler.path:
            self_handler.server.requests_log.append({"method": "POST", "path": "tag", "body": {}})
            self_handler._send_json(201, {"id": 1999, "label": "unrelated-leaf"})
            return
        orig_post(self_handler)

    FakeChaptarrHandler.do_POST = custom_post
    server.drop_tag_label = True
    try:
        res = run_cli(
            "apply", "--desired", str(desired_file), "--keys-file", str(keys_file),
            "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"]
        )
        assert res.returncode == 3
        assert "APPLY-FAILED PUT downloadclient/405 after 1 writes; restore from" in res.stdout
        assert "Traceback" not in res.stderr
        last_line = json.loads(res.stdout.strip().splitlines()[-1])
        assert last_line["action"] == "apply"
        assert last_line["written"] == 1
    finally:
        FakeChaptarrHandler.do_POST = orig_post


def test_unresolved_tag_skips_object_no_partial_write(tmp_path, fake_chaptarr):
    """When an object's tags cannot be resolved, plan no write for that object at all
    (including other keys), and print SKIP <section> <name>: unresolved tag <x> next to ERROR line.
    """
    server = fake_chaptarr["server"]
    server.state["tag"] = []
    server.state["downloadclient"] = [
        {
            "id": 401,
            "name": "Running Kite",
            "enable": False,
            "url": "http://retired-index.example.invalid",
            "tags": [],
        }
    ]

    client = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "fixture-chaptarr-auth")

    # Desired has changes on enable, url, AND an unresolvable tag
    desired = {
        "downloadclient": [
            {
                "name": "Running Kite",
                "enable": True,
                "url": "http://next-index.example.invalid",
                "tags": ["absent-tin"],
            }
        ]
    }

    # 1. Direct plan: no write planned at all, no partial updates
    creates, updates, unmanaged, lines, writes = client.plan(desired)
    assert len(writes) == 0
    assert len(updates) == 0
    assert len(creates) == 0
    assert len(client.errors) == 1
    assert client.errors[0].unresolved_tag == "absent-tin"

    # Direct diff_obj: returns empty diffs and unmodified target
    diffs, target = client._diff_obj(
        "downloadclient", "Running Kite", desired["downloadclient"][0],
        server.state["downloadclient"][0], {}, lambda t: None, False
    )
    assert diffs == []
    assert target["enable"] is False

    # 2. CLI diff: ERROR line followed immediately by SKIP line, exit 4, no UPDATE planned
    desired_file = tmp_path / "desired_unresolved.json"
    desired_file.write_text(json.dumps(desired))
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))

    res_diff = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_diff.returncode == 4
    stdout_lines = res_diff.stdout.strip().splitlines()
    error_idx = next(i for i, l in enumerate(stdout_lines) if l.startswith("ERROR downloadclient Running Kite:"))
    skip_line = stdout_lines[error_idx + 1]
    assert skip_line == "SKIP downloadclient Running Kite: unresolved tag absent-tin"
    assert "UPDATE downloadclient Running Kite" not in res_diff.stdout

    # 3. CLI apply: exits 4, writes nothing, prints SKIP next to ERROR
    backup_file = tmp_path / "snapshot-fixture.json"
    res_apply = run_cli(
        "apply", "--desired", str(desired_file), "--keys-file", str(keys_file),
        "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"]
    )
    assert res_apply.returncode == 4
    assert "SKIP downloadclient Running Kite: unresolved tag absent-tin" in res_apply.stdout
    assert not backup_file.exists()


def test_plan_error_carries_section_and_name_explicitly(tmp_path, fake_chaptarr):
    """ERROR line section label does not regex-parse exception text;
    carries section and name explicitly in PlanError.
    """
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))

    # 1. Unknown section in desired: previously regex extracted 'state' from 'in desired state'
    bad_sec_file = tmp_path / "bad_sec.json"
    bad_sec_file.write_text(json.dumps({"unknown_custom_section": []}))
    res = run_cli("diff", "--desired", str(bad_sec_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res.returncode == 4
    assert "ERROR unknown_custom_section config: Unknown section 'unknown_custom_section' in desired state" in res.stdout
    assert "ERROR state config:" not in res.stdout

    # 2. Nameless item in desired
    nameless_file = tmp_path / "nameless.json"
    nameless_file.write_text(json.dumps({"downloadclient": [{"enable": True}]}))
    res_nl = run_cli("diff", "--desired", str(nameless_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_nl.returncode == 4
    assert "ERROR downloadclient config: Nameless item at index 0 in desired downloadclient" in res_nl.stdout

    # 3. Duplicate name in desired
    dup_file = tmp_path / "dup.json"
    dup_file.write_text(json.dumps({
        "downloadclient": [
            {"name": "Relay Double", "implementation": "Sabnzbd", "configContract": "SabnzbdSettings"},
            {"name": "Relay Double", "implementation": "Sabnzbd", "configContract": "SabnzbdSettings"},
        ]
    }))
    res_dup = run_cli("diff", "--desired", str(dup_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_dup.returncode == 4
    assert "ERROR downloadclient Relay Double: Duplicate name 'Relay Double' in desired downloadclient" in res_dup.stdout

    # 4. PlanError class behavior: exception + tuple-like + section/name attrs
    err = chaptarr_config.PlanError("mysec", "myitem", "something failed")
    assert isinstance(err, ValueError)
    assert isinstance(err, Exception)
    assert err.section == "mysec"
    assert err.name == "myitem"
    assert err.message == "something failed"
    s, n, m = err
    assert (s, n, m) == ("mysec", "myitem", "something failed")
    assert str(err) == "ERROR mysec myitem: something failed"


# --- Follow-up: secret masking in diff, guarded re-plan, key guard, playbook plan lines ---


def test_payload_guard_scans_dict_keys():
    with pytest.raises(ValueError):
        chaptarr_config.check_payload_guard({"@secret:X": 1})
    with pytest.raises(ValueError):
        chaptarr_config.check_payload_guard({"a": [{"__deferred_tag__x": 1}]})


@pytest.mark.parametrize("section", ["qualityprofile", "metadataprofile"])
def test_rootfolder_payload_guard_refuses_profile_markers(section):
    with pytest.raises(ValueError, match="unresolved marker"):
        chaptarr_config.check_payload_guard({"settings": [f"@{section}:Example"]})
