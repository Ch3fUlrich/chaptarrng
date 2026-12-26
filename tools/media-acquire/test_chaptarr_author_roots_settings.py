"""Check caller settings and the default read-only behavior."""
import json

import pytest

from chaptarr_author_roots_test_support import fake_clock, BACKUP_FIELDS, ORCHARD, SHADOW, URL, author, run
from chaptarr_test_http import invoke


@pytest.mark.parametrize("required", [
    "CHAPTARR_URL", "CHAPTARR_API", "--desired", "--hold-root", "--shadow-root", "--shadow-dir",
])
def test_unset_deployment_settings_exit_2(tmp_path, monkeypatch, required):
    """Refuse to infer deployment settings before opening a connection."""
    from chaptarr_author_roots import main

    args = {
        "--desired": str(tmp_path / "wanted-fixture.json"),
        "--hold-root": SHADOW,
        "--shadow-root": SHADOW,
        "--shadow-dir": str(tmp_path),
    }
    monkeypatch.setenv("CHAPTARR_URL", URL)
    monkeypatch.setenv("CHAPTARR_API", "test-only-author-key")
    if required.startswith("--"):
        args.pop(required)
    else:
        monkeypatch.delenv(required)
    result = invoke(main, [part for pair in args.items() for part in pair])
    assert result.returncode == 2 and required in result.stderr
    assert "test-only-author-key" not in result.stderr + result.stdout


@pytest.mark.parametrize("action", ["apply", "mixed-unmonitor-apply", "rollback"])
def test_writing_actions_default_to_preview(run, action):
    """Each action that can submit a PUT requires --yes."""
    call, client, _, backup, _ = run
    client.authors[801] = author(801, f"{ORCHARD}/Sample", (842,))
    client.authors[801].update(audiobookMonitored=True, audiobookMonitorNewItems="all")
    args = []
    if action == "rollback":
        saved = author(801, f"{SHADOW}/Sample")
        backup.write_text(json.dumps([{field: saved[field] for field in BACKUP_FIELDS}]), encoding="utf-8")
        args += ["--backup", str(backup)]
    rc, lines, summary = call(action, *args)
    assert rc == 0 and summary["written"] == 0
    assert client.puts == []
    if action == "rollback":
        assert any(line.startswith("ROLLBACK 801 ") for line in lines)
    else:
        assert not backup.exists()
        prefix = "CONFLICT " if action == "apply" else "UNMONITOR "
        assert any(line.startswith(prefix) for line in lines)


def test_rollback_requires_readable_shelf_map(run):
    """A missing explicit desired file fails before touching the API."""
    call, client, _, backup, desired = run
    desired.unlink()
    rc, _, summary = call("rollback", "--yes", "--backup", str(backup),
                          expected_progress=("ERROR Expected a readable UTF-8 JSON file for --desired.",))
    assert rc == 2 and summary["written"] == 0
    assert not client.gets and not client.puts


@pytest.mark.parametrize("kind", ["missing", "regular file"])
def test_apply_requires_local_scan_directory(run, kind):
    """Stop before API reads when the file-counting directory is unusable."""
    call, client, directory, backup, _ = run
    directory.rmdir()
    if kind == "regular file":
        directory.touch()
    rc, _, summary = call("apply", "--yes", "--backup", str(backup),
                          expected_progress=("ERROR --shadow-dir must be an existing directory",))
    assert rc == 2 and summary["written"] == 0
    assert not client.gets and not client.puts and not backup.exists()


def test_apply_rejects_invalid_shelf_map_before_access(run):
    """Reject an invalid map as a startup error before any API reads."""
    call, client, _, backup, desired = run
    desired.write_text(json.dumps({"rootfolder": []}), encoding="utf-8")
    rc, _, summary = call("apply", "--yes", "--backup", str(backup),
                          expected_progress=("ERROR expected four desired audiobook shelves",))
    assert rc == 2 and summary["written"] == 0
    assert not client.gets and not client.puts and not backup.exists()


@pytest.mark.parametrize("path", [SHADOW, ORCHARD])
def test_excluded_root_must_not_cover_a_configured_root(run, path):
    """An exclusion above a shelf would hold every author below it."""
    call, client, _, backup, _ = run
    rc, _, summary = call("apply", "--yes", "--backup", str(backup), "--excluded-root", path, expected_progress=(
        "ERROR --excluded-root must not contain --shadow-root, --hold-root or an audiobook shelf",))
    assert rc == 2 and summary["written"] == 0
    assert not client.gets and not client.puts and not backup.exists()
