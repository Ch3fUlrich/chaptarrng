#!/usr/bin/env python3
"""Tests for chaptarr_versions.py (hermetic fake Chaptarr)."""
import http.server
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from chaptarr_test_http import invoke, mount

HERE = Path(__file__).resolve().parent
APP = HERE
SCRIPT = APP / "chaptarr_versions.py"
sys.path.insert(0, str(APP))

KEY = "fixture-versions-key"


def test_staged_versions_starts_with_shared_modules(tmp_path):
    """The manual CLI runs from a directory containing its runtime dependencies."""
    shutil.copyfile(SCRIPT, tmp_path / SCRIPT.name)
    for module in ("chaptarr_core", "chaptarr_api", "chaptarr_lookup",
                   "chaptarr_titles", "chaptarr_title_matching"):
        shutil.copyfile(APP / f"{module}.py", tmp_path / f"{module}.py")
    result = subprocess.run(
        [sys.executable, "-I", str(tmp_path / SCRIPT.name), "--help"],
        cwd=tmp_path, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "--keys-file" in result.stdout


class Fake:
    def __init__(self, no_edition=(), used=0, budget=True, cfg_enabled=False, fail_search=False,
                 fail_wanted=False, no_wanted_field=False, wanted_status=None, wanted_body=None,
                 cfg_body=None, status_body=None, err_wanted=()):
        self.no_edition = set(no_edition)         # (bookId, mediaType, lang) -> 422
        self.err_wanted = set(err_wanted)         # (bookId, mediaType, lang) -> 500 on editions/wanted
        self.rows = {}                            # (bookId, mediaType, lang) -> row id
        self.used, self.budget, self.fail_search = used, budget, fail_search
        self.fail_wanted = fail_wanted
        self.no_wanted_field, self.wanted_status = no_wanted_field, wanted_status
        self.status_body = status_body            # (json value,) replaces the GET grabbudget/status body
        self.cfg_body = cfg_body                  # (json value,) replaces the GET config/downloadclient body
        self.wanted_body = wanted_body            # (json value,) replaces the whole 200 body
        # Server-side grab-budget caps used by the fake.
        self.cfg = {"id": 1, "grabBudgetEnabled": cfg_enabled, "grabBudgetMaxPerDay": 40,
                    "grabBudgetMaxPerRun": 5, "grabBudgetDryRun": False,
                    "allowUnknownReleaseLanguage": True}
        self.log = []
        self.seen_keys = set()


def serve(state):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj):
            raw = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n)) if n else None

        def do_GET(self):
            state.seen_keys.add(self.headers.get("X-Api-Key"))
            state.log.append(("GET", self.path))
            if self.path == "/api/v1/grabbudget/status":
                if not state.budget:
                    return self._send(404, {"message": "NotFound"})
                if state.status_body is not None:
                    return self._send(200, state.status_body[0])
                return self._send(200, {"enabled": state.cfg["grabBudgetEnabled"], "grabsInLastDay": state.used,
                                        "maxPerDay": state.cfg["grabBudgetMaxPerDay"],
                                        "maxPerRun": state.cfg["grabBudgetMaxPerRun"]})
            if self.path == "/api/v1/config/downloadclient":
                if state.cfg_body is not None:
                    return self._send(200, state.cfg_body[0])
                return self._send(200, [dict(state.cfg)])
            self._send(404, {})

        def do_PUT(self):
            b = self._body()
            state.log.append(("PUT", self.path, b))
            if self.path.startswith("/api/v1/config/downloadclient/"):
                state.cfg.update(b)
            self._send(200, b or {})

        def do_POST(self):
            b = self._body()
            state.log.append(("POST", self.path, b))
            if self.path.endswith("/editions/wanted"):
                if state.fail_wanted:
                    return self._send(state.wanted_status or 500, {"message": "boom"})
                bid = int(self.path.split("/")[-3])
                k = (bid, b["mediaType"], b["language"])
                if k in state.err_wanted:
                    return self._send(500, {"message": "boom"})
                if k in state.no_edition:
                    return self._send(422, {"reason": "no_edition_in_language",
                                            "message": f"No {b['mediaType']} edition of book {bid} matches language '{b['language']}'",
                                            "bookId": bid, "mediaType": b["mediaType"], "language": b["language"]})
                existing = k in state.rows
                state.rows.setdefault(k, 1000 + len(state.rows))
                if state.wanted_body is not None:
                    return self._send(200, state.wanted_body[0])
                body = {"id": state.rows[k]}
                if not state.no_wanted_field:
                    body["wantedVersion"] = "existing" if existing else "created"
                return self._send(200, body)
            if self.path == "/api/v1/command":
                if state.fail_search:
                    return self._send(500, {"message": "boom"})
                state.used += 1
                return self._send(201, {"id": 1})
            self._send(404, {})

    return H


@pytest.fixture
def env(tmp_path, monkeypatch):
    def make(**kw):
        st = Fake(**kw)
        url = mount(monkeypatch, serve(st), "versions.example.test")
        keys = tmp_path / "keys.json"
        keys.write_text(json.dumps({"CHAPTARR_API": KEY}), encoding="utf-8")
        return st, url, keys

    return make


def run_cli(url, keys, *extra):
    import chaptarr_versions as cv

    p = invoke(cv.main, ["--keys-file", str(keys), "--url", url, "--pause", "0", *extra])
    lines = p.stdout.strip().splitlines()
    try:
        summ = json.loads(lines[-1])
    except (IndexError, ValueError):
        summ = None
    return p.returncode, lines, summ, p.stdout + p.stderr


def posts(st, suffix):
    return [e for e in st.log if e[0] == "POST" and e[1].endswith(suffix)]


def test_dry_run_makes_no_writes(env):
    st, url, keys = env()
    rc, lines, summ, _ = run_cli(url, keys, "--book-id", "7")
    assert rc == 0 and summ["action"] == "dry-run" and summ["cells"] == 4
    assert [e for e in st.log if e[0] != "GET"] == []
    assert sum("PLAN" in l for l in lines) == 4
    assert any(l.startswith("BUDGET status") for l in lines)


def test_apply_all_four_cells_and_budget_enabled(env):
    st, url, keys = env(cfg_enabled=True)
    before = dict(st.cfg)
    rc, lines, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply", "--day-cap", "40", "--run-cap", "4")
    assert rc == 0
    assert summ["created"] == 4 and summ["searched"] == 4 and summ["no_version"] == 0
    #  the global grab-budget config is never written, whatever the caps say
    assert st.cfg == before
    assert [e for e in st.log if e[0] in ("PUT", "POST") and "/config/" in e[1]] == []
    cells = {(b["mediaType"], b["language"]) for _, _, b in posts(st, "/editions/wanted")}
    assert cells == {("ebook", "deu"), ("ebook", "eng"), ("audiobook", "deu"), ("audiobook", "eng")}
    # search targets the variant rows only, one BookSearch each, never an all-missing search
    cmds = [b for _, _, b in posts(st, "/command")]
    assert len(cmds) == 4 and all(c["name"] == "BookSearch" and len(c["bookIds"]) == 1 for c in cmds)
    assert all(not b["searchForNewBook"] for _, _, b in posts(st, "/editions/wanted"))


def test_422_is_logged_with_reason_and_skipped(env):
    st, url, keys = env(cfg_enabled=True, no_edition=[(7, "ebook", "deu")])
    rc, lines, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply", "--run-cap", "4")
    assert rc == 0
    assert summ["no_version"] == 1 and summ["created"] == 3 and summ["searched"] == 3
    nv = [l for l in lines if "NO_VERSION" in l]
    assert len(nv) == 1 and "media=ebook lang=de" in nv[0] and "reason=no_edition_in_language" in nv[0]
    assert "matches language 'deu'" in nv[0]


def test_budget_exhausted_skips_search_but_keeps_rows(env):
    st, url, keys = env(cfg_enabled=True, used=40)
    rc, lines, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply", "--day-cap", "40")
    assert rc == 0 and summ["created"] == 4 and summ["searched"] == 0 and summ["skipped_budget"] == 4
    assert posts(st, "/command") == []
    assert all("SKIP-BUDGET" in l for l in lines if l.startswith("CELL"))


def test_budget_runs_out_midway(env):
    st, url, keys = env(cfg_enabled=True, used=38)
    _, _, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply", "--day-cap", "40")
    assert summ["searched"] == 2 and summ["skipped_budget"] == 2


def test_server_day_cap_below_local_cap_limits_searches(env):
    st, url, keys = env(cfg_enabled=True, used=16)
    st.cfg["grabBudgetMaxPerDay"] = 17
    rc, _, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply", "--run-cap", "4")
    assert rc == 0 and summ["created"] == 4 and summ["skipped_budget"] == 3
    assert summ["searched"] == len(posts(st, "/command")) == 1


def test_local_run_cap_limits_searches(env):
    st, url, keys = env(cfg_enabled=True)
    rc, _, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply", "--run-cap", "1")
    assert rc == 0 and summ["created"] == 4 and summ["skipped_run_cap"] == 3
    assert summ["searched"] == len(posts(st, "/command")) == 1


def test_idempotent_rerun_does_not_research_existing(env):
    st, url, keys = env(cfg_enabled=True)
    run_cli(url, keys, "--book-id", "7", "--apply")
    n_cmds = len(posts(st, "/command"))
    rc, _, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply")
    assert rc == 0 and summ["existing"] == 4 and summ["created"] == 0 and summ["searched"] == 0
    assert len(posts(st, "/command")) == n_cmds
    _, _, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply", "--search-existing", "--run-cap", "4")
    assert summ["searched"] == 4


def test_no_budget_endpoint_refuses_to_search(env):
    st, url, keys = env(budget=False)
    rc, lines, _, _ = run_cli(url, keys, "--book-id", "7", "--apply")
    assert rc == 4 and posts(st, "/command") == [] and posts(st, "/editions/wanted") == []
    rc, _, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply", "--no-search")
    assert rc == 0 and summ["created"] == 4 and summ["searched"] == 0


def test_search_error_is_recorded_and_run_continues(env):
    st, url, keys = env(cfg_enabled=True, fail_search=True)
    rc, lines, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply", "--run-cap", "4")
    assert rc == 3 and summ["errors"] == 4 and summ["created"] == 4


def test_budget_config_line_carries_server_max_per_run(env):
    # The budget report shows the server's maxPerRun for either local run cap.
    st, url, keys = env(cfg_enabled=True)
    for cap in ("5", "2"):
        before = dict(st.cfg)
        _, lines, _, _ = run_cli(url, keys, "--book-id", "7", "--run-cap", cap)
        same = [l for l in lines if l.startswith("BUDGET status")][0]
        assert '"maxPerRun": 5' in same and "CHANGED" not in same and st.cfg == before


@pytest.mark.parametrize("body", [[], {}, "x", [5], {"grabBudgetEnabled": False}])
def test_apply_refuses_disabled_budget_whatever_the_config_body(env, body):
    # A disabled budget refuses apply before any write, regardless of the download client config.
    st, url, keys = env(cfg_enabled=False, cfg_body=(body,))
    rc, lines, _, _ = run_cli(url, keys, "--book-id", "7", "--apply")
    assert rc == 4 and lines[-2].startswith("REASON ToolError:")
    assert [e for e in st.log if e[0] != "GET"] == []


def test_all_cells_failing_exits_nonzero(env):
    st, url, keys = env(cfg_enabled=True, fail_wanted=True, wanted_status=404)      # endpoint replaced -> 404
    rc, lines, summ, out = run_cli(url, keys, "--book-id", "7", "--apply")
    assert rc == 4 and summ["errors"] == summ["cells"] == 4 and summ["created"] == 0
    assert lines[-2].startswith("REASON CellsFailed: every cell failed")


def test_partially_failing_run_exits_3(env):
    st, url, keys = env(cfg_enabled=True, no_edition={(7, "ebook", "deu"), (7, "ebook", "eng")}, fail_search=True)
    rc, lines, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply")
    assert rc == 3 and summ["no_version"] == 2 and summ["created"] == 2 and summ["errors"] == 2


@pytest.mark.parametrize("body", [[], None, {"wantedVersion": "created"}, {"id": 5},
                                  {"id": 5, "wantedVersion": "deleted"}, 5, "created"])
def test_malformed_wanted_body_is_an_error_cell_not_a_traceback(env, body):
    st, url, keys = env(cfg_enabled=True, wanted_body=(body,))
    rc, lines, summ, out = run_cli(url, keys, "--book-id", "7", "--apply")
    assert rc == 4 and summ is not None and summ["errors"] == summ["cells"] == 4 and summ["created"] == 0
    assert "Traceback" not in out and lines[-2].startswith("REASON CellsFailed:")
    assert posts(st, "/command") == []


def test_missing_wantedversion_field_fails_closed(env):
    st, url, keys = env(cfg_enabled=True, no_wanted_field=True)
    rc, _, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply")
    assert rc == 4 and summ["created"] == 0 and summ["existing"] == 0 and summ["errors"] == 4
    assert posts(st, "/command") == []


def test_media_lang_selection_and_key_never_printed(env):
    st, url, keys = env(cfg_enabled=True)
    rc, lines, summ, out = run_cli(url, keys, "--book-id", "7", "--book-id", "8", "--media", "audio",
                                   "--lang", "de", "--apply")
    assert summ["cells"] == 2 and summ["created"] == 2
    assert KEY not in out and st.seen_keys == {KEY}


def test_bad_args(env):
    st, url, keys = env()
    rc, lines, _, _ = run_cli(url, keys, "--book-id", "7", "--lang", "fr")
    assert rc == 4 and lines[-2].startswith("REASON BadArgs:")


def test_parse_no_version_tolerates_truncated_body():
    import chaptarr_versions as cv

    exc = cv.core.ToolError(['ERROR HTTP 422 POST /api/v1/book/7/editions/wanted: {"reason":"unknown_language","message":"Unknown lang'])
    reason, msg = cv.parse_no_version(exc)
    assert reason == "unknown_language" and msg.startswith("Unknown lang")


def test_apply_never_writes_the_budget_config(env):
    #  --apply must never write the global grab-budget config
    st, url, keys = env(cfg_enabled=True)
    before = dict(st.cfg)
    rc, lines, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply", "--day-cap", "40", "--run-cap", "4")
    assert rc == 0 and summ["created"] == 4 and summ["searched"] == 4
    assert st.cfg == before
    assert [e for e in st.log if e[0] in ("PUT", "POST") and "/config/" in e[1]] == []
    # the tool reads grabbudget/status only: not even a GET of the downloadclient config on --apply
    assert [e for e in st.log if "/config/" in e[1]] == []


def test_apply_refuses_when_budget_disabled(env):
    # grabbudget/status says disabled -> --apply with search refuses before anything mutates
    st, url, keys = env(cfg_enabled=False)
    rc, lines, _, out = run_cli(url, keys, "--book-id", "7", "--apply")
    assert rc == 4 and "ERROR budget: grab budget not enabled; refusing to search" in out
    assert [e for e in st.log if e[0] != "GET"] == []


def test_apply_refuses_on_unreadable_budget_status(env):
    # a status body that is not an object cannot prove the budget is on -> fail closed
    st, url, keys = env(status_body=("x",))
    rc, lines, _, out = run_cli(url, keys, "--book-id", "7", "--apply")
    assert rc == 4 and "ERROR budget: grab budget not enabled; refusing to search" in out
    assert [e for e in st.log if e[0] != "GET"] == []


def test_no_ensure_budget_is_a_deprecated_noop(env):
    # the flag is kept for argparse compat only and changes nothing
    st, url, keys = env(cfg_enabled=True)
    before = dict(st.cfg)
    rc, lines, _, out = run_cli(url, keys, "--book-id", "7", "--apply", "--no-ensure-budget", "--run-cap", "4")
    assert rc == 0
    assert any(l.startswith("DEPRECATED --no-ensure-budget") for l in lines)
    assert st.cfg == before
    assert [e for e in st.log if e[0] in ("PUT", "POST") and "/config/" in e[1]] == []


def test_one_cell_error_exits_3(env):
    st, url, keys = env(cfg_enabled=True, err_wanted={(7, "ebook", "deu")})
    rc, lines, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply", "--run-cap", "4")
    assert rc == 3 and summ["errors"] == 1 and summ["created"] == 3


def test_422_only_run_exits_0(env):
    # HTTP 422 represents an unavailable edition.
    st, url, keys = env(cfg_enabled=True, no_edition={(7, "ebook", "deu"), (7, "ebook", "eng"),
                                                       (7, "audiobook", "deu"), (7, "audiobook", "eng")})
    rc, lines, summ, _ = run_cli(url, keys, "--book-id", "7", "--apply")
    assert rc == 0 and summ["cells"] == 4 and summ["no_version"] == 4 and summ["errors"] == 0


def test_dry_run_never_mutates_and_exits_0(env):
    # Dry-run only reads the budget status.
    st, url, keys = env()
    rc, lines, summ, _ = run_cli(url, keys, "--book-id", "7")
    assert rc == 0 and summ["action"] == "dry-run"
    assert [e for e in st.log if e[0] != "GET"] == []
    assert [e for e in st.log if "/config/" in e[1]] == []
