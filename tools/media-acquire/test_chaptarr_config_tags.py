"""Regression tests for the Chaptarr configuration tool."""
import json

import pytest

import chaptarr_config
from chaptarr_config_test_support import (
    fake_chaptarr, fake_sab, run_cli, sab_categories, sab_fields,
)

def test_desired_tags_planned_first_deferred_resolution_and_live_apply(tmp_path, fake_chaptarr, fake_sab):
    """Tags in desired are planned first; deferred tags resolved to live ids upon POST; apply executes."""
    server = fake_chaptarr["server"]
    server.state["tag"] = []
    server.state["downloadclient"] = []

    desired = {
        "tag": [{"label": "amber"}, {"label": "silver"}],
        "downloadclient": [
            {
                "name": "Queue Flutember",
                "enable": True,
                "implementation": "Sabnzbd",
                "configContract": "SabnzbdSettings",
                "tags": ["amber", "silver"],
                "fields": sab_fields(fake_sab),
            }
        ],
    }
    desired["sab_categories"] = sab_categories()
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth", "SABNZBD_API": "sabkey"}))

    # 1. Diff: verify order of lines: tags first, then downloadclient
    res_diff = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_diff.returncode == 1
    diff_lines = res_diff.stdout.strip().splitlines()
    assert "CREATE tag amber" in diff_lines
    assert "CREATE tag silver" in diff_lines
    assert "CREATE downloadclient Queue Flutember" in diff_lines
    first_tag_idx = diff_lines.index("CREATE tag amber")
    second_tag_idx = diff_lines.index("CREATE tag silver")
    client_idx = diff_lines.index("CREATE downloadclient Queue Flutember")
    assert first_tag_idx < client_idx
    assert second_tag_idx < client_idx

    last_line_diff = json.loads(diff_lines[-1])
    assert last_line_diff == {"action": "diff", "creates": 3, "updates": 0, "unmanaged": 0, "written": 0}

    # 2. Apply: execute writes and check payloads
    server.requests_log.clear()
    backup_file = tmp_path / "snapshot-fixture.json"
    res_apply = run_cli(
        "apply", "--desired", str(desired_file), "--keys-file", str(keys_file),
        "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"]
    )
    assert res_apply.returncode == 0
    assert backup_file.exists()

    # Check requests order and resolved payload
    write_reqs = [r for r in server.requests_log if r["method"] == "POST"]
    assert len(write_reqs) == 3
    assert write_reqs[0]["path"] == "tag"
    assert write_reqs[0]["body"]["label"] == "amber"
    assert write_reqs[1]["path"] == "tag"
    assert write_reqs[1]["body"]["label"] == "silver"
    assert write_reqs[2]["path"] == "downloadclient"
    # tags must be resolved integer ids, not deferred strings!
    assert write_reqs[2]["body"]["tags"] == [1, 2]

    # 3. Subsequent diff is clean (rc 0)
    res_re_diff = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_re_diff.returncode == 0
    last_line_rediff = json.loads(res_re_diff.stdout.strip().splitlines()[-1])
    assert last_line_rediff == {"action": "diff", "creates": 0, "updates": 0, "unmanaged": 0, "written": 0}


def test_plan_collects_multiple_errors_exit_4(tmp_path, fake_chaptarr):
    """Multiple plan errors are collected, printed as ERROR lines, and exit 4; apply writes zero."""
    server = fake_chaptarr["server"]
    server.state["tag"] = []
    server.state["downloadclient"] = []

    desired = {
        "downloadclient": [
            {
                "name": "Station Coral",
                "implementation": "Sabnzbd",
                "configContract": "SabnzbdSettings",
                "tags": ["absent-indigo"],
            },
            {
                "name": "Station Jade",
                "implementation": "Sabnzbd",
                "configContract": "SabnzbdSettings",
                "tags": ["absent-pewter"],
            },
        ]
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))

    # Diff collects both errors and exits 4
    res_diff = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_diff.returncode == 4
    assert "ERROR downloadclient Station Coral: unknown tag absent-indigo (create it in Chaptarr first)" in res_diff.stdout
    assert "ERROR downloadclient Station Jade: unknown tag absent-pewter (create it in Chaptarr first)" in res_diff.stdout
    last_line_diff = json.loads(res_diff.stdout.strip().splitlines()[-1])
    assert last_line_diff["errors"] == 2

    # Apply with errors exits 4, writes nothing, and creates no backup
    backup_file = tmp_path / "snapshot-fixture.json"
    server.requests_log.clear()
    res_apply = run_cli(
        "apply", "--desired", str(desired_file), "--keys-file", str(keys_file),
        "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"]
    )
    assert res_apply.returncode == 4
    assert not backup_file.exists()
    non_get = [r for r in server.requests_log if r["method"] != "GET"]
    assert len(non_get) == 0
    last_line_apply = json.loads(res_apply.stdout.strip().splitlines()[-1])
    assert last_line_apply["errors"] == 2


def test_deferred_tag_resolution_for_update_downloadclient(tmp_path, fake_chaptarr):
    """An existing download client updated to use planned tags resolves correctly upon apply."""
    server = fake_chaptarr["server"]
    server.state["tag"] = []
    server.state["downloadclient"] = [
        {
            "id": 410,
            "name": "Running Kite",
            "tags": [],
            "fields": [],
        }
    ]

    desired = {
        "tag": [{"label": "amber"}],
        "downloadclient": [
            {
                "name": "Running Kite",
                "tags": ["amber"],
            }
        ]
    }
    desired_file = tmp_path / "wanted-fixture.json"
    desired_file.write_text(json.dumps(desired))
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    backup_file = tmp_path / "snapshot-fixture.json"

    # 1. Diff: verify lines
    res_diff = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_diff.returncode == 1
    assert "CREATE tag amber" in res_diff.stdout
    assert "UPDATE downloadclient Running Kite tags: [] -> ['amber']" in res_diff.stdout

    # 2. Apply: verify PUT payload has integer id
    res_apply = run_cli(
        "apply", "--desired", str(desired_file), "--keys-file", str(keys_file),
        "--yes", "--backup", str(backup_file), url=fake_chaptarr["url"]
    )
    assert res_apply.returncode == 0
    put_req = next(r for r in server.requests_log if r["method"] == "PUT")
    assert put_req["path"] == "downloadclient/410"
    assert put_req["body"]["tags"] == [1]


MEDIA_TAG_KEYS = ("audiobookTags", "ebookTags")


def _tag_client(fake_chaptarr, **kw):
    return chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "k", keys={"SABNZBD_API": "sabsecret"}, **kw)


@pytest.mark.parametrize("key", MEDIA_TAG_KEYS)
def test_media_tags_label_resolved_on_update_with_diff_line(fake_chaptarr, key):
    server = fake_chaptarr["server"]
    server.state["tag"] = [{"id": 407, "label": "amber"}, {"id": 408, "label": "silver"}]
    server.state["downloadclient"] = [{"id": 410, "name": "Spiral Relay", key: [408], "fields": []}]
    res = _tag_client(fake_chaptarr).plan({"downloadclient": [{"name": "Spiral Relay", key: ["amber"]}]})
    assert res.errors == []
    assert f"UPDATE downloadclient Spiral Relay {key}: ['silver'] -> ['amber']" in res.lines
    assert res.writes == [("PUT", "downloadclient/410", {"id": 410, "name": "Spiral Relay", key: [407], "fields": []})]


@pytest.mark.parametrize("key", MEDIA_TAG_KEYS)
def test_media_tags_no_diff_when_equal(fake_chaptarr, key):
    server = fake_chaptarr["server"]
    server.state["tag"] = [{"id": 407, "label": "amber"}]
    server.state["downloadclient"] = [{"id": 410, "name": "Spiral Relay", key: [407], "fields": []}]
    res = _tag_client(fake_chaptarr).plan({"downloadclient": [{"name": "Spiral Relay", key: ["amber"]}]})
    assert not res.updates and not res.errors


@pytest.mark.parametrize("key", MEDIA_TAG_KEYS)
def test_media_tags_deferred_creation_and_create_payload(fake_chaptarr, key):
    server = fake_chaptarr["server"]
    server.state["tag"] = []
    desired = {
        "tag": [{"label": "silver"}],
        "downloadclient": [{"name": "N", "implementation": "Sabnzbd", "configContract": "SabnzbdSettings", key: ["silver"]}],
    }
    res = _tag_client(fake_chaptarr).plan(desired)
    assert res.errors == []
    post = next(w for w in res.writes if w[1] == "downloadclient")
    assert post[2][key] == ["__deferred_tag__:silver"]
    resolved = chaptarr_config.ChaptarrClient._resolve_deferred_tags(post[2], [{"id": 403, "label": "silver"}])
    assert resolved[key] == [403]
    chaptarr_config.check_payload_guard(resolved)


@pytest.mark.parametrize("key", MEDIA_TAG_KEYS)
def test_media_tags_unresolved_skips_update_and_create(fake_chaptarr, key):
    server = fake_chaptarr["server"]
    server.state["tag"] = []
    server.state["downloadclient"] = [{"id": 410, "name": "Spiral Relay", key: [], "fields": []}]
    desired = {"downloadclient": [
        {"name": "Spiral Relay", key: ["nope"]},
        {"name": "N", "implementation": "Sabnzbd", "configContract": "SabnzbdSettings", key: ["nope"]},
    ]}
    res = _tag_client(fake_chaptarr).plan(desired)
    assert len(res.errors) == 2
    assert all(e.unresolved_tag == "nope" for e in res.errors)
    assert res.writes == [] and not res.updates and not res.creates


@pytest.mark.parametrize("key", MEDIA_TAG_KEYS)
def test_media_tags_payload_guard_refuses_deferred_marker(fake_chaptarr, key):
    client = _tag_client(fake_chaptarr, allow_write=True)
    with pytest.raises(chaptarr_config.ApplyError):
        client._write("POST", "downloadclient", {key: ["__deferred_tag__:x"]})
    with pytest.raises(chaptarr_config.ApplyError):
        client.apply_plan([("POST", "downloadclient", {key: ["__deferred_tag__:missing"]})])
