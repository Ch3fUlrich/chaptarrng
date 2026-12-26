"""Validate startup settings and credential handling at the CLI boundary."""

from pathlib import Path

import pytest

from test_chaptarr_author_tags import API_KEY, author, fake, keys, run


def test_environment_key_and_named_file_precedence(fake, keys, monkeypatch):
    state = fake([], {})
    monkeypatch.setenv("CHAPTARR_API", "environment-test-key")
    p, _ = run(state, None, "diff", rules=False)
    assert p.returncode == 0
    assert state.keys_seen == {"environment-test-key"}
    state.keys_seen.clear()
    p, _ = run(state, keys, "diff")
    assert p.returncode == 0
    assert state.keys_seen == {API_KEY}


@pytest.mark.parametrize(
    "setting,value",
    [("CHAPTARR_URL", None), ("CHAPTARR_URL", "http://test-key@chaptarr.invalid"),
     ("CHAPTARR_URL", "http://chaptarr.invalid/?key=test-key"),
     ("CHAPTARR_URL", "http://chaptarr.invalid/?"),
     ("CHAPTARR_URL", "http://chaptarr invalid"),
     ("CHAPTARR_API", None), ("CHAPTARR_API", " "),
     ("BOOK_REQUESTS_DB", None)],
)
def test_missing_or_invalid_settings_exit_2(fake, monkeypatch, setting, value):
    state = fake([], {})
    monkeypatch.setenv("CHAPTARR_API", API_KEY)
    if value is None:
        monkeypatch.delenv(setting)
    else:
        monkeypatch.setenv(setting, value)
    p, _ = run(state, None, "diff")
    assert p.returncode == 2
    assert setting in p.stderr
    assert API_KEY not in p.stderr
    assert not state.log


@pytest.mark.parametrize("contents", [None, "malformed test-key", "[]", "{}", '{"CHAPTARR_API": 42}'])
def test_bad_keys_file_exits_2_even_with_environment_key(fake, keys, monkeypatch, contents):
    state = fake([], {})
    monkeypatch.setenv("CHAPTARR_API", API_KEY)
    if contents is None:
        Path(keys).unlink()
    else:
        Path(keys).write_text(contents, encoding="utf-8")
    p, _ = run(state, keys, "diff")
    assert p.returncode == 2
    assert "keys file" in p.stderr
    assert API_KEY not in p.stderr
    assert not state.log


def test_bad_rules_file_exits_2_before_requests(fake, keys):
    state = fake([], {})
    state.rules.unlink()
    p, _ = run(state, keys, "diff")
    assert p.returncode == 2
    assert "audience rules" in p.stderr
    assert not state.log


def test_api_failure_output_excludes_exception_text(fake, keys):
    state = fake([], {})
    state.fail = True
    p, lines = run(state, keys, "diff")
    assert p.returncode == 4
    assert "OSError" in lines[0]
    assert API_KEY not in p.stdout + p.stderr


def test_redirect_is_refused_before_sending_another_request(fake, keys):
    """The redirect destination receives no request and the report gives its status."""
    state = fake([], {})
    state.http_status = 302
    p, lines = run(state, keys, "diff")
    assert p.returncode == 4
    assert state.log == [("GET", "/api/v1/tag", None)]
    assert state.keys_seen == {API_KEY}
    assert lines[0] == "ERROR HTTPError 302"
    assert API_KEY not in p.stdout + p.stderr


@pytest.mark.parametrize("status", [401, 500])
def test_http_failure_reports_status_without_request_details(fake, keys, status):
    """Distinguish HTTP failures without printing the endpoint or exception text."""
    state = fake([], {})
    state.http_status = status
    p, lines = run(state, keys, "diff")
    assert p.returncode == 4
    assert lines[0] == f"ERROR HTTPError {status}"
    assert "chaptarr.invalid" not in p.stdout + p.stderr
    assert API_KEY not in p.stdout + p.stderr


def test_explicit_ledger_wins_over_apps_root(fake, keys, monkeypatch, tmp_path):
    import book_requests_ledger as ledger

    db = tmp_path / "book-requests" / "ledger.db"
    with ledger.connect(db) as conn:
        ledger.record(conn, request_key="one", source="abr", state="requested",
                      title="The Moth Compass", author="Nella Mistral", language="de")
    state = fake([author(1, "Nella Mistral")], {})
    monkeypatch.delenv("BOOK_REQUESTS_DB")
    monkeypatch.setenv("APPS_ROOT", str(tmp_path))
    p, _ = run(state, keys, "diff")
    assert p.returncode == 1
    p, _ = run(state, keys, "diff", ledger=tmp_path / "absent.db")
    assert p.returncode == 0
