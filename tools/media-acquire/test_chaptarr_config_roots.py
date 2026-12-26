"""Regression tests for the Chaptarr configuration tool."""
import json

import pytest

def _writes(server):
    return [r for r in server.requests_log if r["method"] != "GET"]


import chaptarr_config
from chaptarr_config_test_support import fake_chaptarr, run_cli

@pytest.fixture
def root_settings(fake_chaptarr):
    server = fake_chaptarr["server"]
    server.state.update({
        "qualityprofile": [{"id": 632, "name": "Narration Mosaic"}, {"id": 627, "name": "Reading Canvas"}],
        "metadataprofile": [{"id": 645, "name": "Spoken Vellum"}, {"id": 649, "name": "Reading Linen"}],
        "tag": [{"id": 407, "label": "amber"}],
        "rootfolder": [{
            "id": 672, "name": "Unmanaged Intake", "path": "/fixture-depot/narration", "folderType": 0,
            "audiobookMonitored": False, "audiobookMonitorExistingMode": "none",
            "audiobookMonitorNewItems": "new",
        }],
        "config/mediamanagement": {"id": 401, "recycleBin": ""},
        "config/naming": {"id": 401, "ebookRenameBooks": True},
    })
    desired = {
        "tag": [{"label": "amber"}, {"label": "silver"}],
        "rootfolder": [{
            "name": "Quartz Alcove", "path": "/fixture-depot/narration/cedar",
            "folderType": 1, "audiobookQualityProfileId": "@qualityprofile:Narration Mosaic",
            "audiobookMetadataProfileId": "@metadataprofile:Spoken Vellum",
            "audiobookTags": ["amber", "silver"],
        }],
        "config/mediamanagement": {"recycleBin": "/fixture-depot/recycle"},
        "config/naming": {"ebookRenameBooks": False},
    }
    return server, chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "fixture-chaptarr-auth"), desired


def _library_apply(tmp_path, fake_chaptarr, desired):
    """Exercise the confirmed CLI path with a backup and fake API key."""
    keys, desired_file = tmp_path / "credentials-fixture.json", tmp_path / "wanted-fixture.json"
    keys.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    desired_file.write_text(json.dumps(desired))
    return run_cli("apply", "--yes", "--backup", str(tmp_path / "snapshot-fixture.json"),
                   "--desired", str(desired_file), "--keys-file", str(keys), url=fake_chaptarr["url"])


@pytest.mark.parametrize("new_profile", [False, True])
def test_rootfolder_create_resolves_profiles_and_tags_in_order(tmp_path, fake_chaptarr, root_settings, new_profile):
    server, client, desired = root_settings
    expected_prefix = [("POST", "tag")]
    profile_name = "Spoken Vellum"
    if new_profile:
        profile_name = "Spoken Harp"
        desired["metadataprofile"] = [{"name": profile_name, "allowedLanguages": "ces,nld"}]
        desired["rootfolder"][0]["audiobookMetadataProfileId"] = f"@metadataprofile:{profile_name}"
        expected_prefix.append(("POST", "metadataprofile"))
    plan = client.plan(desired)
    assert not plan.errors
    assert ("rootfolder", "Quartz Alcove") in plan.creates
    assert ("rootfolder", "Unmanaged Intake") in plan.unmanaged
    assert "UNMANAGED rootfolder Unmanaged Intake" in plan.lines
    assert any(line.startswith("CREATE rootfolder") and profile_name in line for line in plan.lines)
    result = _library_apply(tmp_path, fake_chaptarr, desired)
    assert result.returncode == 0, result.stdout
    writes = _writes(server)
    assert [(r["method"], r["path"]) for r in writes] == expected_prefix + [
        ("POST", "rootfolder"), ("PUT", "config/mediamanagement/401"), ("PUT", "config/naming/401"),
    ]
    assert {r["method"] for r in server.requests_log if r["path"] == "qualityprofile"} == {"GET"}
    payload = writes[len(expected_prefix)]["body"]
    assert payload["audiobookQualityProfileId"] == 632
    assert payload["audiobookMetadataProfileId"] == (writes[1]["body"]["id"] if new_profile else 645)
    assert payload["audiobookTags"] == [407, writes[0]["body"]["id"]]
    assert payload["outputProfile"] == "default"


@pytest.mark.parametrize("section,key", [
    ("qualityprofile", "audiobookQualityProfileId"), ("metadataprofile", "audiobookMetadataProfileId"),
])
@pytest.mark.parametrize("problem", ["unknown", "ambiguous", "no-prefix", "no-name", "wrong-prefix"])
def test_rootfolder_bad_profile_name_refuses_all_writes(
    tmp_path, fake_chaptarr, root_settings, section, key, problem
):
    server, client, desired = root_settings
    if problem == "ambiguous":
        server.state[section].append(dict(server.state[section][0], id=499))
    else:
        other_section = "metadataprofile" if section == "qualityprofile" else "qualityprofile"
        desired["rootfolder"][0][key] = {
            "unknown": f"@{section}:Missing profile",
            "no-prefix": "Citrine Capsule",
            "no-name": f"@{section}:",
            "wrong-prefix": f"@{other_section}:Example",
        }[problem]
    expected_error = {"ambiguous": "ambiguous|duplicate name", "unknown": "unknown"}.get(problem, "requires")
    with pytest.raises(chaptarr_config.PlanError, match=rf"(?i)({expected_error}).*{section}"):
        client.plan(desired)
    result = _library_apply(tmp_path, fake_chaptarr, desired)
    assert result.returncode == 4, result.stdout
    assert _writes(server) == []


@pytest.mark.parametrize("field,value", [("path", "/fixture-depot/old"), ("folderType", 0)])
def test_rootfolder_immutable_fields(tmp_path, fake_chaptarr, root_settings, field, value):
    server, client, desired = root_settings
    server.state["rootfolder"].append({"id": 409, **desired["rootfolder"][0], field: value})
    with pytest.raises(chaptarr_config.PlanError, match=rf"(?i){field}.*immutable"):
        client.plan(desired)
    result = _library_apply(tmp_path, fake_chaptarr, desired)
    assert result.returncode == 4, result.stdout
    assert _writes(server) == []


def test_rootfolder_put_resolves_ebook_profiles_and_tags(tmp_path, fake_chaptarr, root_settings):
    server, client, desired = root_settings
    root = {"name": "Linen Cabinet", "path": "/fixture-depot/ebooks/books", "folderType": 2}
    live_root = {
        "id": 409, **root,
        "defaultQualityProfileId": 604, "defaultMetadataProfileId": 605,
        "defaultMonitorOption": "none", "defaultNewItemMonitorOption": "all", "defaultTags": [],
        "isCalibreLibrary": False, "reapCalibreDuplicates": False, "autoPushCalibreMetadata": False,
        "host": None, "port": 0, "urlBase": None, "username": None, "password": "",
        "library": None, "outputFormat": None, "outputProfile": "default", "useSsl": False,
        "placeEbooksWithAudiobooks": False, "defaultSyncMonitoredAcrossFormats": False,
        "isEffectiveDefaultAudiobook": False, "isEffectiveDefaultEbook": True, "hasAssignedAuthors": True,
        "accessible": True, "freeSpace": 1370000000, "totalSpace": 2890000000,
    }
    for media, quality, metadata, tags in (("audiobook", 632, 645, [407]), ("ebook", 604, 605, [])):
        live_root[media] = {
            "qualityProfileId": quality, "metadataProfileId": metadata, "tags": tags,
            "monitored": False, "monitorExistingMode": "none", "monitorExistingBooks": False,
            "monitorExisting": 0, "monitorFuture": True, "monitorNewItems": "all",
            "writeAudioBookShelfMetadataJson": False, "writeAudioBookShelfCover": False,
        }
        live_root.update({
            media + field[0].upper() + field[1:]: value for field, value in live_root[media].items()
        })
    server.state["rootfolder"].append(live_root)
    desired["rootfolder"] = [{
        **root, "ebookQualityProfileId": "@qualityprofile:Reading Canvas",
        "ebookMetadataProfileId": "@metadataprofile:Reading Linen", "ebookTags": ["amber"],
    }]
    plan = client.plan(desired)
    assert any("ebookQualityProfileId" in line and "Reading Canvas" in line for line in plan.lines)
    assert any("ebookMetadataProfileId" in line and "Reading Linen" in line for line in plan.lines)
    result = _library_apply(tmp_path, fake_chaptarr, desired)
    assert result.returncode == 0, result.stdout
    root_writes = [r for r in _writes(server) if r["path"].startswith("rootfolder")]
    assert [(r["method"], r["path"]) for r in root_writes] == [("PUT", "rootfolder/409")]
    payload = root_writes[0]["body"]
    assert payload == dict(live_root, ebookQualityProfileId=627, ebookMetadataProfileId=649, ebookTags=[407])
    assert not any(line.startswith("WARN rootfolder ") for line in result.stdout.splitlines())
    assert not client.plan(desired).writes


def test_rootfolder_failed_post_stops_before_settings(tmp_path, fake_chaptarr, root_settings):
    server, _, desired = root_settings
    server.fail_write_after = 1  # The tag POST succeeds before the root POST fails.
    result = _library_apply(tmp_path, fake_chaptarr, desired)
    assert result.returncode == 3, result.stdout
    assert "APPLY-FAILED POST rootfolder after 1 writes" in result.stdout
    assert [r["path"] for r in _writes(server)] == ["tag", "rootfolder"]
    assert server.state["config/mediamanagement"]["recycleBin"] == ""


@pytest.mark.parametrize("section,settings,needle", [
    ("config/naming", {"renameBooks": True}, "renameBooks"),
    ("config/naming", {"ebookRenameBooks": True}, "ebookRenameBooks"),
    ("config/mediamanagement", None, "recycleBin"),
    ("config/mediamanagement", {}, "recycleBin"),
    ("config/mediamanagement", {"recycleBin": ""}, "recycleBin"),
    ("config/mediamanagement", {"recycleBin": "  "}, "recycleBin"),
    ("config/mediamanagement", {"recycleBin": "library/recycle"}, "recycleBin"),
    ("config/mediamanagement", {"recycleBin": "/fixture-depot/shelf/"}, "recycleBin"),
    ("config/mediamanagement", {"recycleBin": "/fixture-depot"}, "recycleBin"),
    ("config/mediamanagement", {"recycleBin": "/fixture-depot/shelf/recycle"}, "recycleBin"),
    ("config/mediamanagement", {"recycleBin": "/fixture-depot/shelf-other/../shelf"}, "recycleBin"),
])
def test_rootfolder_safety_guards(tmp_path, fake_chaptarr, root_settings, section, settings, needle):
    server, client, desired = root_settings
    server.state["config/mediamanagement"]["recycleBin"] = "/fixture-depot/recycle"
    if section == "config/naming":
        del desired["rootfolder"]
    else:
        desired["rootfolder"][0]["path"] = "/fixture-depot/shelf"
    if settings is None:
        del desired[section]
    else:
        desired[section] = settings
    with pytest.raises(chaptarr_config.PlanError, match=needle):
        client.plan(desired)
    result = _library_apply(tmp_path, fake_chaptarr, desired)
    assert result.returncode == 4, result.stdout
    assert _writes(server) == []


def test_rootfolder_export_includes_live_roots(tmp_path, fake_chaptarr, root_settings):
    server, _, _ = root_settings
    root = server.state["rootfolder"][0]
    root["password"] = "fixture-reader-credential"
    keys, out = tmp_path / "credentials-fixture.json", tmp_path / "export-fixture.json"
    keys.write_text(json.dumps({"CHAPTARR_API": "fixture-chaptarr-auth"}))
    result = run_cli("export", "--out", str(out), "--keys-file", str(keys), url=fake_chaptarr["url"])
    assert result.returncode == 0, result.stdout
    assert json.loads(out.read_text())["rootfolder"] == [dict(root, password="<redacted>")]
    assert json.loads(result.stdout.splitlines()[-1])["sections"]["rootfolder"] == 1
    assert all(r["path"] != "qualityprofile" for r in server.requests_log)


@pytest.mark.parametrize("recycle", ["/fixture-depot/narration/", "/fixture-depot", "/fixture-depot/narration/recycle"])
def test_rootfolder_recycle_overlap_with_unmanaged_live_root(tmp_path, fake_chaptarr, root_settings, recycle):
    server, client, desired = root_settings
    desired["rootfolder"][0]["path"] = "/shelves/cedar"
    desired["config/mediamanagement"]["recycleBin"] = recycle
    with pytest.raises(chaptarr_config.PlanError, match="rootfolder Unmanaged Intake: .*overlaps.*recycleBin"):
        client.plan(desired)
    assert _library_apply(tmp_path, fake_chaptarr, desired).returncode == 4
    assert _writes(server) == []


def test_rootfolder_refuses_another_live_name_at_same_path(tmp_path, fake_chaptarr, root_settings):
    server, client, desired = root_settings
    desired["rootfolder"][0]["path"] = "/fixture-depot/narration/child/../"
    with pytest.raises(chaptarr_config.PlanError, match="rootfolder Quartz Alcove: .*Unmanaged Intake"):
        client.plan(desired)
    assert _library_apply(tmp_path, fake_chaptarr, desired).returncode == 4
    assert _writes(server) == []


def test_rootfolder_refuses_two_desired_names_at_same_path(tmp_path, fake_chaptarr, root_settings):
    server, client, desired = root_settings
    first_root = desired["rootfolder"][0]
    desired["rootfolder"].append(dict(first_root, name="Second Cabinet", path=first_root["path"] + "/"))
    with pytest.raises(chaptarr_config.PlanError, match="rootfolder Second Cabinet: .*Quartz Alcove"):
        client.plan(desired)
    assert _library_apply(tmp_path, fake_chaptarr, desired).returncode == 4
    assert _writes(server) == []


@pytest.mark.parametrize("field,naming_input", [
    ("renameBooks", "missing section"), ("ebookRenameBooks", "missing flag"),
    ("renameBooks", "null"), ("ebookRenameBooks", "null"),
])
def test_rootfolder_refuses_effective_live_rename_flag(tmp_path, fake_chaptarr, root_settings, field, naming_input):
    server, client, desired = root_settings
    server.state["config/naming"][field] = True
    if naming_input == "null":
        desired["config/naming"][field] = None
    elif naming_input == "missing flag":
        del desired["config/naming"][field]
    else:
        del desired["config/naming"]
    with pytest.raises(chaptarr_config.PlanError, match=rf"{field} must stay false"):
        client.plan(desired)
    assert _library_apply(tmp_path, fake_chaptarr, desired).returncode == 4
    assert _writes(server) == []


def test_rootfolder_preserves_disabled_live_rename_flags_when_desired_is_null(root_settings):
    server, client, desired = root_settings
    server.state["config/naming"].update(renameBooks=False, ebookRenameBooks=False)
    desired["config/naming"] = {"renameBooks": None, "ebookRenameBooks": None}
    plan = client.plan(desired)
    assert not plan.errors
    assert all(not path.startswith("config/naming") for _, path, _ in plan.writes)


def test_rootfolder_empty_list_does_not_inherit_live_rename_flags(root_settings):
    _, client, desired = root_settings
    desired["rootfolder"] = []
    del desired["config/naming"]
    plan = client.plan(desired)
    assert not plan.errors
    assert all(section != "rootfolder" for section, _ in plan.creates + plan.updates)


def test_rootfolder_duplicate_live_names_only_error_when_managed(root_settings):
    server, client, desired = root_settings
    server.state["rootfolder"].append({"id": 409, "name": "Unmanaged Intake", "path": "/other", "folderType": 0})
    unmanaged_desired = {section: items for section, items in desired.items() if section != "rootfolder"}
    assert not client.plan(unmanaged_desired).errors
    with pytest.raises(chaptarr_config.PlanError, match="Duplicate name 'Unmanaged Intake' in live rootfolder"):
        client.plan(desired)


@pytest.mark.parametrize("media", ["audiobook", "ebook"])
def test_rootfolder_refuses_nested_media_settings(tmp_path, fake_chaptarr, root_settings, media):
    server, client, desired = root_settings
    desired["rootfolder"][0][media] = {"monitored": True}
    with pytest.raises(chaptarr_config.PlanError, match=rf"'{media}'.*top-level.*{media}QualityProfileId"):
        client.plan(desired)
    assert _library_apply(tmp_path, fake_chaptarr, desired).returncode == 4
    assert _writes(server) == []
