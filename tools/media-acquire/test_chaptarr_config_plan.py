"""Regression tests for the Chaptarr configuration tool."""
import json

import pytest

import chaptarr_config
from chaptarr_config_test_support import fake_chaptarr, run_cli

def test_tag_names_resolve_to_ids_and_unknown_names_fail(tmp_path, fake_chaptarr):
    """tag names resolved to live ids; unknown tag collects error, exits 4, never crashes."""
    server = fake_chaptarr["server"]
    server.state["tag"] = [
        {"id": 410, "label": "amber"},
        {"id": 420, "label": "silver"},
    ]
    server.state["downloadclient"] = [
        {
            "id": 401,
            "name": "Running Carousel",
            "tags": [],
            "fields": [],
        }
    ]

    client = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "fixture-chaptarr-auth")

    # Unknown tag in desired collects error instead of crashing
    desired_unknown = {
        "downloadclient": [
            {"name": "Running Carousel", "tags": ["absent-brass"]}
        ]
    }
    client.plan(desired_unknown)
    assert len(client.errors) == 1
    err = client.errors[0]
    assert err.section == "downloadclient"
    assert err.name == "Running Carousel"
    assert "unknown tag absent-brass (create it in Chaptarr first)" in err.message

    # CLI diff reports ERROR line and exits 4 with errors count in JSON
    desired_file = tmp_path / "desired_unknown.json"
    desired_file.write_text(json.dumps(desired_unknown))
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    res_diff = run_cli("diff", "--desired", str(desired_file), "--keys-file", str(keys_file), url=fake_chaptarr["url"])
    assert res_diff.returncode == 4
    assert "ERROR downloadclient Running Carousel: unknown tag absent-brass (create it in Chaptarr first)" in res_diff.stdout
    last_line = json.loads(res_diff.stdout.strip().splitlines()[-1])
    assert last_line["errors"] == 1

    # Valid tag resolution for UPDATE and CREATE
    desired = {
        "downloadclient": [
            {"name": "Running Carousel", "tags": ["amber", "silver"]},
            {
                "name": "Proposed Carousel",
                "implementation": "Sabnzbd",
                "configContract": "SabnzbdSettings",
                "tags": ["amber"],
            },
        ]
    }
    creates, updates, unmanaged, lines, writes = client.plan(desired)

    # Check writes payloads: tags must be lists of integers!
    put_write = next(w for w in writes if w[0] == "PUT")
    assert put_write[2]["tags"] == [410, 420]

    post_write = next(w for w in writes if w[0] == "POST")
    assert post_write[2]["tags"] == [410]


def test_diff_write_equality_and_fields_copy(tmp_path, fake_chaptarr):
    """write only diffed keys; fields[] copies value only; ADD fields.<n>; equal diff vs writes."""
    server = fake_chaptarr["server"]
    server.state["downloadclient"] = [
        {
            "id": 410,
            "name": "SpindleRelay",
            "enable": False,
            "priority": 1,
            "unlistedTop": "keep_top",
            "fields": [
                {"name": "host", "value": "queue-fixture.example.invalid", "order": 1},
                {"name": "port", "value": 18371, "order": 2},
                {"name": "unlistedField", "value": "keep_nested", "order": 3},
            ],
        }
    ]
    desired = {
        "downloadclient": [
            {
                "name": "SpindleRelay",
                "enable": True,   # modified
                "priority": 1,   # unchanged
                "fields": [
                    {"name": "host", "value": "queue-fixture.example.invalid"}, # unchanged
                    {"name": "port", "value": 19463, "order": 999}, # modified: order must NOT be copied
                    {"name": "newField", "value": "added_val", "order": 555}, # added: only name+value copied
                ],
            }
        ]
    }

    client = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "fixture-chaptarr-auth")
    creates, updates, unmanaged, lines, writes = client.plan(desired)

    # Check diff lines
    diff_keys = set()
    for l in lines:
        parts = l.split()
        op, sec, name, field = parts[0], parts[1], parts[2], parts[3].rstrip(":")
        diff_keys.add(field)

    assert "enable" in diff_keys
    assert "fields.port" in diff_keys
    assert "fields.newField" in diff_keys
    assert any("ADD" in l and "fields.newField" in l for l in lines)

    # Check write payload
    assert len(writes) == 1
    method, path, body = writes[0]
    assert method == "PUT"
    assert path == "downloadclient/410"

    # Top-level preservation and modification
    assert body["enable"] is True
    assert body["priority"] == 1
    assert body["unlistedTop"] == "keep_top"

    # Fields preservation and modification
    body_fields = {f["name"]: f for f in body["fields"]}
    # unchanged field
    assert body_fields["host"]["value"] == "queue-fixture.example.invalid"
    assert body_fields["host"]["order"] == 1
    # unlisted field
    assert body_fields["unlistedField"]["value"] == "keep_nested"
    assert body_fields["unlistedField"]["order"] == 3
    # updated field (order 999 must NOT be copied, original order 2 preserved)
    assert body_fields["port"]["value"] == 19463
    assert body_fields["port"]["order"] == 2
    # new field (only name and value)
    assert body_fields["newField"] == {"name": "newField", "value": "added_val"}

    # Equality check: keys changed in payload vs printed diffs
    orig_obj = server.state["downloadclient"][0]
    changed_payload_keys = set()
    for k in ("enable", "priority", "unlistedTop"):
        if body[k] != orig_obj[k]:
            changed_payload_keys.add(k)
    orig_fields = {f["name"]: f["value"] for f in orig_obj["fields"]}
    for f in body["fields"]:
        fn = f["name"]
        if fn not in orig_fields:
            changed_payload_keys.add(f"fields.{fn}")
        elif f["value"] != orig_fields[fn]:
            changed_payload_keys.add(f"fields.{fn}")

    assert changed_payload_keys == diff_keys


def test_config_singleton_without_id_errors(fake_chaptarr):
    """if live config singleton has no id, error instead of PUT collection path."""
    server = fake_chaptarr["server"]
    server.state["config/mediamanagement"] = {"renameBooks": True} # Missing 'id'
    client = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "fixture-chaptarr-auth")

    with pytest.raises(RuntimeError) as exc:
        client.plan({"config/mediamanagement": {"renameBooks": False}})
    assert "has no 'id'" in str(exc.value)


def test_create_requires_implementation_and_configcontract(fake_chaptarr):
    """CREATE missing implementation or configContract errors at plan time."""
    client = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "fixture-chaptarr-auth")

    # Missing configContract
    with pytest.raises(ValueError) as exc:
        client.plan({"downloadclient": [{"name": "Proposed Wheel", "implementation": "Sabnzbd"}]})
    assert "requires both 'implementation' and 'configContract'" in str(exc.value)

    # Missing implementation
    with pytest.raises(ValueError) as exc:
        client.plan({"downloadclient": [{"name": "Proposed Wheel", "configContract": "SabnzbdSettings"}]})
    assert "requires both 'implementation' and 'configContract'" in str(exc.value)

    # Notification missing contract
    with pytest.raises(ValueError) as exc:
        client.plan({"notification": [{"name": "Ntfy", "implementation": "Ntfy"}]})
    assert "requires both 'implementation' and 'configContract'" in str(exc.value)

    # Valid create
    creates, updates, unmanaged, lines, writes = client.plan({
        "downloadclient": [{"name": "Proposed Wheel", "implementation": "Sabnzbd", "configContract": "SabnzbdSettings"}]
    })
    assert len(creates) == 1


def test_duplicate_names_in_section_error(fake_chaptarr):
    """duplicate names in desired or live within a section raise plan error."""
    client = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "fixture-chaptarr-auth")

    # Duplicate in desired
    desired_dup = {
        "downloadclient": [
            {"name": "Twin Spoke", "implementation": "Sabnzbd", "configContract": "SabnzbdSettings"},
            {"name": "Twin Spoke", "implementation": "Sabnzbd", "configContract": "SabnzbdSettings"},
        ]
    }
    with pytest.raises(ValueError) as exc:
        client.plan(desired_dup)
    assert "Duplicate name 'Twin Spoke' in desired downloadclient" in str(exc.value)

    # Duplicate in live
    fake_chaptarr["server"].state["downloadclient"] = [
        {"id": 401, "name": "Twin Hub"},
        {"id": 402, "name": "Twin Hub"},
    ]
    with pytest.raises(ValueError) as exc:
        client.plan({"downloadclient": []})
    assert "Duplicate name 'Twin Hub' in live downloadclient" in str(exc.value)


def test_nameless_list_items_in_desired_and_live(fake_chaptarr):
    """nameless list items in desired or live (name/label/host all falsy)
    raise plan error naming the section and index.
    """
    client = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "fixture-chaptarr-auth")

    # A. Desired nameless items:
    # 1. Missing name/label/host
    with pytest.raises(ValueError) as exc:
        client.plan({"downloadclient": [{"enable": True}]})
    msg = str(exc.value)
    assert "Nameless item at index 0 in desired downloadclient" in msg

    # 2. Empty string name (falsy) at index 1
    with pytest.raises(ValueError) as exc:
        client.plan({"tag": [{"label": "valid-tag"}, {"label": ""}]})
    msg = str(exc.value)
    assert "Nameless item at index 1 in desired tag" in msg

    # 3. None name (falsy)
    with pytest.raises(ValueError) as exc:
        client.plan({"downloadclient": [{"name": None}]})
    assert "Nameless item at index 0 in desired downloadclient" in str(exc.value)

    # 4. Non-dict item in list
    with pytest.raises(ValueError) as exc:
        client.plan({"downloadclient": ["invalid-string"]})
    assert "Nameless item at index 0 in desired downloadclient" in str(exc.value)

    # B. Live nameless items:
    # 1. Live downloadclient nameless at index 0
    fake_chaptarr["server"].state["downloadclient"] = [{"id": 401, "enable": True}]
    with pytest.raises(ValueError) as exc:
        client.plan({"downloadclient": []})
    assert "Nameless item at index 0 in live downloadclient" in str(exc.value)

    # 2. Live tag nameless at index 1
    fake_chaptarr["server"].state["downloadclient"] = []
    fake_chaptarr["server"].state["tag"] = [{"id": 410, "label": "books"}, {"id": 420}]
    with pytest.raises(ValueError) as exc:
        client.plan({"tag": []})
    assert "Nameless item at index 1 in live tag" in str(exc.value)

    # 3. Live remotepathmapping nameless (no host) at index 0
    fake_chaptarr["server"].state["tag"] = []
    fake_chaptarr["server"].state["remotepathmapping"] = [{"remotePath": "/a", "localPath": "/b"}]
    with pytest.raises(ValueError) as exc:
        client.plan({"remotepathmapping": []})
    assert "Nameless item at index 0 in live remotepathmapping" in str(exc.value)

    # C. Valid items with name, label, or host pass without nameless error
    fake_chaptarr["server"].state["remotepathmapping"] = [{"id": 401, "host": "relay-fixture.example.invalid"}]
    fake_chaptarr["server"].state["tag"] = [{"id": 410, "label": "books"}]
    fake_chaptarr["server"].state["downloadclient"] = [{"id": 500, "name": "queue-hub"}]
    creates, updates, unmanaged, lines, writes = client.plan({
        "remotepathmapping": [{"host": "relay-fixture.example.invalid"}],
        "tag": [{"label": "books"}],
        "downloadclient": [{"name": "queue-hub"}],
    })
    # No error raised


def test_remotepathmapping_keyed_by_host_and_remotepath(fake_chaptarr):
    """remotepathmapping items carry no name/label: keyed by (host, remotePath) so
    two mappings on one host diff/apply independently."""
    server = fake_chaptarr["server"]
    client = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "fixture-chaptarr-auth")
    m1 = {"host": "relay-fixture.example.invalid", "remotePath": "/incoming/fir", "localPath": "/stage/fir"}
    m2 = {"host": "relay-fixture.example.invalid", "remotePath": "/incoming/linden", "localPath": "/stage/linden"}

    # 1. Two mappings on one host are NOT duplicates: both created independently
    creates, updates, unmanaged, lines, writes = client.plan({"remotepathmapping": [m1, m2]})
    assert len(creates) == 2 and updates == [] and unmanaged == []
    assert [(w[0], w[1]) for w in writes] == [("POST", "remotepathmapping"), ("POST", "remotepathmapping")]
    assert "CREATE remotepathmapping relay-fixture.example.invalid /incoming/fir" in lines
    assert "CREATE remotepathmapping relay-fixture.example.invalid /incoming/linden" in lines

    # 2. One changed (localPath) -> exactly one PUT for the right id
    server.state["remotepathmapping"] = [dict(m1, id=401), dict(m2, id=402)]
    desired = {"remotepathmapping": [dict(m1, localPath="/stage/fir-next"), m2]}
    creates, updates, unmanaged, lines, writes = client.plan(desired)
    assert creates == [] and unmanaged == [] and updates == [("remotepathmapping", "relay-fixture.example.invalid /incoming/fir")]
    (method, path, target), = writes
    assert (method, path) == ("PUT", "remotepathmapping/401")
    assert target["localPath"] == "/stage/fir-next"
    assert "UPDATE remotepathmapping relay-fixture.example.invalid /incoming/fir localPath: /stage/fir -> /stage/fir-next" in lines

    # 3. Live has two, desired one -> the other is UNMANAGED (no write)
    creates, updates, unmanaged, lines, writes = client.plan({"remotepathmapping": [m2]})
    assert creates == [] and updates == [] and writes == []
    assert unmanaged == [("remotepathmapping", "relay-fixture.example.invalid /incoming/fir")]
    assert "UNMANAGED remotepathmapping relay-fixture.example.invalid /incoming/fir" in lines

    # 4. Duplicate host+remotePath in desired -> error
    with pytest.raises(ValueError) as exc:
        client.plan({"remotepathmapping": [m1, dict(m1, localPath="/other")]})
    assert "Duplicate name 'relay-fixture.example.invalid /incoming/fir' in desired remotepathmapping" in str(exc.value)


def test_remotepathmapping_apply_puts_only_changed_item(tmp_path, fake_chaptarr):
    """Apply touches only the changed mapping: exactly one PUT, for its own id."""
    server = fake_chaptarr["server"]
    server.state["remotepathmapping"] = [
        {"id": 401, "host": "relay-fixture.example.invalid", "remotePath": "/incoming/fir", "localPath": "/stage/fir"},
        {"id": 402, "host": "relay-fixture.example.invalid", "remotePath": "/incoming/linden", "localPath": "/stage/linden"},
    ]
    desired = {"remotepathmapping": [
        {"host": "relay-fixture.example.invalid", "remotePath": "/incoming/fir", "localPath": "/stage/fir-next"},
        {"host": "relay-fixture.example.invalid", "remotePath": "/incoming/linden", "localPath": "/stage/linden"},
    ]}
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
    assert res.returncode == 0, res.stdout + res.stderr
    write_reqs = [r for r in server.requests_log if r["method"] in ("PUT", "POST")]
    assert len(write_reqs) == 1
    assert write_reqs[0]["method"] == "PUT"
    assert write_reqs[0]["path"] == "remotepathmapping/401"
    assert write_reqs[0]["body"]["localPath"] == "/stage/fir-next"


def test_unknown_top_level_section_in_desired(fake_chaptarr):
    """unknown top-level section keys in desired (not in SECTIONS,
    ignoring _comment) raise plan error.
    """
    client = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "fixture-chaptarr-auth")

    # 1. Unknown section key raises plan error naming the unknown section
    with pytest.raises(ValueError) as exc:
        client.plan({"unknown_section": []})
    assert "Unknown section 'unknown_section' in desired state" in str(exc.value)

    with pytest.raises(ValueError) as exc:
        client.plan({"bad_key": {"foo": "bar"}})
    assert "Unknown section 'bad_key' in desired state" in str(exc.value)

    # 2. Top-level _comment is ignored and does not raise
    creates, updates, unmanaged, lines, writes = client.plan({
        "_comment": "This is a top-level comment explaining the config",
        "config/naming": {},
    })
    assert len(creates) == 0

    # 3. Valid sections in SECTIONS are all accepted
    fake_chaptarr["server"].state.update({sec: {"id": 401} for sec in chaptarr_config.OPTIONAL_CONFIG_SECTIONS})
    valid_desired = {sec: ({} if sec in chaptarr_config.CONFIG_SECTIONS else []) for sec in chaptarr_config.SECTIONS}
    creates, updates, unmanaged, lines, writes = client.plan(valid_desired)
    # No error raised
