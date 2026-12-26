"""Wanted-version CLI settings and dry-run filesystem behavior."""
import json
import os
import subprocess
import sys

import pytest

from chaptarr_test_http import invoke
from test_chaptarr_versions import KEY, SCRIPT, env, run_cli


@pytest.mark.parametrize(("setting", "args"), [
    ("CHAPTARR_URL", ()),
    ("CHAPTARR_API", ("--url", "http://example.test")),
    ("CHAPTARR_API in the keys file", ("--url", "http://example.test", "--keys-file", "keys.json")),
])
def test_missing_settings_exit_2(tmp_path, setting, args):
    (tmp_path / "keys.json").write_text("{}", encoding="utf-8")
    environ = {k: v for k, v in os.environ.items() if not k.startswith("CHAPTARR_")}
    p = subprocess.run([sys.executable, str(SCRIPT), "--book-id", "7", *args],
                       cwd=tmp_path, env=environ, capture_output=True, text=True)
    assert p.returncode == 2, p.stderr
    assert setting in p.stderr


def test_endpoint_and_key_from_environment(env, monkeypatch):
    import chaptarr_versions as cv

    state, url, _ = env()
    monkeypatch.setenv("CHAPTARR_URL", url)
    monkeypatch.setenv("CHAPTARR_API", KEY)
    p = invoke(cv.main, ["--book-id", "7"])
    assert p.returncode == 0, p.stderr
    assert state.seen_keys == {KEY}
    assert KEY not in p.stdout + p.stderr


@pytest.mark.parametrize("existing", [False, True])
def test_only_apply_writes_report(env, tmp_path, existing):
    state, url, keys = env()
    out = tmp_path / "report.json"
    if existing:
        out.write_text("original", encoding="utf-8")
    args = ("--book-id", "7", "--out", str(out))
    rc, _, summary, output = run_cli(url, keys, *args)
    assert rc == 0, output
    assert all(method == "GET" for method, *_ in state.log)
    if existing:
        assert out.read_text() == "original"
    else:
        assert not out.exists()
    assert summary["action"] == "dry-run"

    rc, _, summary, output = run_cli(url, keys, *args, "--apply", "--no-search")
    assert rc == 0, output
    assert json.loads(out.read_text()) == summary
