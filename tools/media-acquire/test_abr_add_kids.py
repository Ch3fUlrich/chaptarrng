"""Offline request traces for the ABR audiobook seed CLI."""
from http.client import IncompleteRead
import io
import json
import os
import stat
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

import abr_add_kids as cli
from chaptarr_test_http import invoke


def book(asin, title, series="Copper Comets", **changes):
    return {"asin": asin, "title": title, "subtitle": series,
            "runtime_length_min": 41, "authors": ["Orla Quill"], **changes}


class Reply(io.BytesIO):
    def __init__(self, value, status=200):
        super().__init__(json.dumps(value).encode())
        self.status = status


@pytest.fixture
def acquisition(tmp_path, monkeypatch):
    seed = tmp_path / "seed.tsv"
    seed.write_text("Copper Comets\tOrla Quill\tKIDS\t2\n"
                    "Velvet Rockets\tOrla Quill\tKIDS\t2\n")
    library = tmp_path / "shelf"
    library.mkdir()
    (library / "Parked Velvet Lantern Copper Comets").mkdir()
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"ABR_API": "synthetic-bearer"}))
    log = tmp_path / "added.tsv"
    args = ["--url", "https://requests.example.invalid", "--keys-file", str(keys),
            "--seed", str(seed), "--library", str(library), "--lang", "en", "--pages", "2",
            "--limit", "3", "--per-series", "0", "--default-per-series", "20",
            "--min-runtime", "5", "--sleep", "0", "--added-log", str(log)]
    monkeypatch.delenv("ABR_URL", raising=False)
    monkeypatch.delenv("ABR_API", raising=False)
    monkeypatch.setattr("time.sleep", lambda _: None)
    return args, log, seed


@pytest.mark.parametrize("setting,diagnostic", [
    ("--url", "--url"), ("--keys-file", "ABR_API"), ("--seed", "--seed"),
    ("--library", "--library"), ("--lang", "--lang"), ("--pages", "--pages"),
    ("--limit", "--limit"), ("--per-series", "--per-series"),
    ("--default-per-series", "--default-per-series"), ("--min-runtime", "--min-runtime"),
])
def test_missing_settings_are_rejected_before_requests(acquisition, monkeypatch, setting, diagnostic):
    args, _, _ = acquisition
    pos = args.index(setting)
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: pytest.fail("unexpected request"))
    result = invoke(cli.main, [*args[:pos], *args[pos + 2:], "--apply"])
    assert result.returncode == 2 and diagnostic in result.stderr


@pytest.mark.parametrize("setting", ["--library", "--keys-file", "--added-log"])
def test_unusable_paths_are_rejected_before_requests(acquisition, monkeypatch, setting):
    args, log, _ = acquisition
    args[args.index(setting) + 1] = str(log / "missing")
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: pytest.fail("unexpected request"))
    result = invoke(cli.main, [*args, "--apply"])
    assert result.returncode == 2 and setting in result.stderr


def install_responses(monkeypatch, *, statuses=None):
    calls = []
    attempts = {}
    first = [
        book("short", "Miniature", runtime_length_min=2),
        book("outside", "Unrelated Tales", "Ivory Pond"),
        book("foreign", "Cuaderno para niños"),
        book("wrong-author", "Clocktower Maps", authors=["Mina Sedge"]),
        book("prior-id", "Some Different Title"),
        book("on-disk", "Parked Velvet Lantern"),
        book("prior-title", "Ancient Quartz Compass"),
    ]
    first += [book(f"noise-{i}", "Unrelated Tales", "Ivory Pond")
              for i in range(50 - len(first))]
    second = [book("write-one", "Amber Airship"), book("write-two", "Jade Telescope"),
              book("write-three", "Ruby Trestle"), book("write-four", "Maple Pavilion")]
    other = [book("write-five", "Scarlet Orchard", "Velvet Rockets"),
             book("write-six", "Platinum Gateway", "Velvet Rockets")]

    def respond(request, timeout):
        parsed = urlsplit(request.full_url)
        query = parse_qs(parsed.query)
        method = request.get_method()
        calls.append((method, parsed.path, query))
        assert request.get_header("Authorization") == "Bearer synthetic-bearer"
        assert parsed.netloc == "requests.example.invalid"
        if parsed.path == "/api/requests":
            assert method == "GET" and query == {"filter": ["all"]}
            prior = "Ancient Quartz Compass Copper Comets"
            return Reply([{"book": book("prior-id", prior)}])
        if parsed.path == "/api/search":
            assert method == "GET" and query["region"] == ["us"] and query["num_results"] == ["50"]
            term, page = query["q"][0], query["page"][0]
            key = (term, page)
            attempts[key] = attempts.get(key, 0) + 1
            if key == ("Copper Comets", "0") and attempts[key] == 1:
                raise HTTPError(request.full_url, 500, "", {}, None)
            pages = {("Copper Comets", "0"): first, ("Copper Comets", "1"): second,
                     ("Velvet Rockets", "0"): other}
            return Reply(pages.get(key, []))
        assert method == "POST" and query == {"region": ["us"]}
        asin = parsed.path.rsplit("/", 1)[1]
        status = (statuses or {}).get(asin, [201]).pop(0)
        if status >= 400:
            raise HTTPError(request.full_url, status, "", {}, None)
        return Reply({}, status)

    monkeypatch.setattr("urllib.request.urlopen", respond)
    return calls


def posted(calls):
    return [path.rsplit("/", 1)[1] for method, path, _ in calls if method == "POST"]


def test_preview_is_default_and_apply_enforces_guards(acquisition, monkeypatch):
    args, log, _ = acquisition
    calls = install_responses(monkeypatch)
    preview = invoke(cli.main, args)
    assert preview.returncode == 0
    assert posted(calls) == [] and not log.exists()
    assert [line.split("asin=")[1][:-1] for line in preview.stdout.splitlines()
            if line.startswith("WOULD-ADD")] == ["write-one", "write-two", "write-five"]
    assert "skip_requested=2 skip_present=1 errors=0" in preview.stdout
    search = [(q["q"][0], q["page"][0]) for _, route, q in calls if route == "/api/search"]
    assert search[:3] == [("Copper Comets", "0"), ("Copper Comets", "0"), ("Copper Comets", "1")]

    statuses = {"write-one": [409], "write-two": [500, 409], "write-three": [403]}
    calls = install_responses(monkeypatch, statuses=statuses)
    applied = invoke(cli.main, [*args, "--apply"])
    assert applied.returncode == 0
    assert posted(calls) == ["write-one", "write-two", "write-two", "write-three",
                             "write-four", "write-five"]
    assert "added=3 skip_requested=3 skip_present=1 errors=1" in applied.stdout
    assert log.read_text().splitlines() == [
        "write-two\tCopper Comets\tJade Telescope\tCopper Comets",
        "write-four\tCopper Comets\tMaple Pavilion\tCopper Comets",
        "write-five\tVelvet Rockets\tScarlet Orchard\tVelvet Rockets",
    ]


def test_non_list_requests_response_never_reaches_search_or_write(acquisition, monkeypatch):
    args, log, _ = acquisition
    calls = []

    def respond(request, timeout):
        calls.append(request.get_method())
        assert urlsplit(request.full_url).path == "/api/requests"
        return Reply({"unexpected": "envelope"})

    monkeypatch.setattr("urllib.request.urlopen", respond)
    result = invoke(cli.main, [*args, "--apply"])
    assert result.returncode == 1 and calls == ["GET"] and not log.exists()


def test_rebuild_uses_existing_requests_and_requires_apply_to_replace_log(acquisition, monkeypatch):
    args, log, seed = acquisition
    seed.write_text("Ivory Loop\tOrla Quill\tKIDS\n"
                    "Copper Comets\tOrla Quill\tKIDS\n"
                    "Copper Comets ???\tMina Sedge\tKIDS\t\tanyauthor\n")
    log.write_text("previous contents\n")
    args = args[:args.index("--library")] + ["--lang", "en", "--abr-log", str(log)]
    calls = []

    def respond(request, timeout):
        calls.append((request.get_method(), urlsplit(request.full_url).path, timeout))
        return Reply([
            {"book": book("aa", "Lantern Drift", "Ivory Loop 4")},
            {"book": book("bb", "Lantern Rift", "Ivory Loops")},
            {"book": book("cc", "Nickel Dust", "Ivory Loop 5", authors=["Mina Sedge"])},
            {"book": book("dd", "Quartz Riddle", "Copper Comets Fragezeichen")},
            {"book": book("ee", "Quartz Return", "Copper Comets !!!", authors=["Mina Sedge"])},
        ])

    monkeypatch.setattr("urllib.request.urlopen", respond)
    preview = invoke(cli.main, args)
    assert preview.returncode == 0 and "would write 2 rows" in preview.stdout
    assert log.read_text() == "previous contents\n"
    applied = invoke(cli.main, [*args, "--apply"])
    assert applied.returncode == 0
    assert calls == [("GET", "/api/requests", 120)] * 2
    assert log.read_text() == ("aa\tIvory Loop\tLantern Drift\tIvory Loop 4\n"
                               "dd\tCopper Comets ???\tQuartz Riddle\tCopper Comets Fragezeichen\n")


def test_rebuild_bad_output_path_is_rejected_before_fetch(acquisition, monkeypatch):
    args, log, _ = acquisition
    args += ["--abr-log", str(log / "does-not-exist")]
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: pytest.fail("unexpected request"))
    result = invoke(cli.main, [*args, "--apply"])
    assert result.returncode == 2 and "--abr-log" in result.stderr.splitlines()[-1]


def test_empty_library_option_is_a_settings_error(acquisition, monkeypatch):
    args, _, _ = acquisition
    args[args.index("--library") + 1] = ""
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: pytest.fail("unexpected request"))
    result = invoke(cli.main, [*args, "--apply"])
    assert result.returncode == 2 and "--library" in result.stderr.splitlines()[-1]


@pytest.mark.parametrize("output_option", ["--added-log", "--abr-log"])
def test_audit_output_cannot_overwrite_input(acquisition, monkeypatch, output_option):
    args, _, seed = acquisition
    args.extend([output_option, str(seed), "--apply"])
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: pytest.fail("unexpected request"))
    result = invoke(cli.main, args)
    assert result.returncode == 2 and output_option in result.stderr.splitlines()[-1]
    assert seed.read_text().startswith("Copper Comets")


def test_page_cap_applies_even_when_the_first_page_is_full(acquisition, monkeypatch):
    args, _, _ = acquisition
    args[args.index("--pages") + 1] = "1"
    calls = install_responses(monkeypatch)
    result = invoke(cli.main, args)
    assert result.returncode == 0
    assert {q["page"][0] for _, path, q in calls if path == "/api/search"} == {"0"}
    assert "write-one" not in result.stdout and "write-five" in result.stdout


class InterruptedReply(Reply):
    def read(self):
        raise IncompleteRead(b"[")


@pytest.mark.parametrize("transport", ["http-status", "cutoff"])
def test_repeated_search_error_moves_to_the_next_variant(acquisition, monkeypatch, transport):
    args, _, _ = acquisition
    calls = []

    def respond(request, timeout):
        parsed = urlsplit(request.full_url)
        if parsed.path == "/api/requests":
            return Reply([])
        assert request.get_method() == "GET" and parsed.path == "/api/search"
        query = parse_qs(parsed.query)["q"][0]
        calls.append(query)
        if query == "Copper Comets":
            if transport == "cutoff":
                return InterruptedReply([])
            raise HTTPError(request.full_url, 500, "", {}, None)
        if query == "Copper Comets audiobook":
            return Reply([book("recovered", "Jade Telescope")])
        return Reply([])

    monkeypatch.setattr("urllib.request.urlopen", respond)
    result = invoke(cli.main, [*args, "--series", "copper", "--per-series", "1"])
    assert calls[:4] == ["Copper Comets"] * 3 + ["Copper Comets audiobook"]
    assert result.returncode == 0 and "search_errors=1" in result.stdout
    assert "asin=recovered" in result.stdout

@pytest.mark.parametrize("outcome,expected", [
    ("landed", ["GET", "POST", "GET"]),
    ("absent", ["GET", "POST", "GET", "POST"]),
    ("unknown", ["GET", "POST", "GET"]),
    ("cutoff twice", ["GET", "POST", "GET", "POST", "GET"]),
])
def test_cutoff_post_is_checked_before_retry(acquisition, monkeypatch, outcome, expected):
    args, log, _ = acquisition
    actions = []
    candidate = book("interrupted", "Jade Telescope", "Copper Comets Velvet Rockets")
    later = book("later", "Maple Pavilion", "Velvet Rockets")

    def respond(request, timeout):
        path = urlsplit(request.full_url).path
        if path == "/api/search":
            return Reply([candidate, later])
        if path == "/api/requests":
            actions.append("GET")
            if len(actions) == 1 or outcome in {"absent", "cutoff twice"}:
                return Reply([])
            if outcome == "unknown":
                return InterruptedReply([])
            return Reply([{"book": candidate}])
        assert request.get_method() == "POST"
        if path.endswith("/later"):
            actions.append("NEXT")
            return Reply({}, 201)
        assert path.endswith("/interrupted")
        actions.append("POST")
        if actions.count("POST") == 1 or outcome == "cutoff twice":
            return InterruptedReply({})
        return Reply({}, 201)

    monkeypatch.setattr("urllib.request.urlopen", respond)
    result = invoke(cli.main, [*args, "--apply"])
    assert result.returncode == 0 and actions == [*expected, "NEXT"]
    logged = [line.split("\t")[0] for line in log.read_text().splitlines()]
    if outcome in {"unknown", "cutoff twice"}:
        assert logged == ["later"]
        assert "UNCLEAR" in result.stdout and "asin=interrupted" in result.stdout
        assert "errors=1" in result.stdout
    else:
        assert logged == ["interrupted", "later"]
        assert "errors=0" in result.stdout


@pytest.mark.parametrize("mode", [0o640, 0o664])
def test_rebuild_preserves_log_mode(acquisition, monkeypatch, mode):
    args, log, _ = acquisition
    log.write_text("previous contents\n")
    log.chmod(mode)
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: Reply([]))
    assert invoke(cli.main, [*args, "--abr-log", str(log), "--apply"]).returncode == 0
    assert log.read_text() == ""
    assert stat.S_IMODE(log.stat().st_mode) == mode


def test_rebuild_preserves_log_owner_and_group(acquisition, monkeypatch):
    args, log, _ = acquisition
    log.write_text("previous contents\n")
    original_stat = type(log).stat
    copied = []

    def stat_log(path, *, follow_symlinks=True):
        info = original_stat(path, follow_symlinks=follow_symlinks)
        if path == log and not follow_symlinks:
            return SimpleNamespace(st_mode=info.st_mode, st_uid=info.st_uid + 1,
                                   st_gid=info.st_gid + 1)
        return info

    def copy_owner(fd, uid, gid):
        assert log.read_text() == "previous contents\n"
        assert os.fstat(fd).st_ino != original_stat(log).st_ino
        copied.append((uid, gid))

    monkeypatch.setattr(type(log), "stat", stat_log)
    monkeypatch.setattr(os, "fchown", copy_owner)
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: Reply([]))
    original = log.stat(follow_symlinks=False)
    assert invoke(cli.main, [*args, "--abr-log", str(log), "--apply"]).returncode == 0
    assert copied == [(original.st_uid, original.st_gid)]


@pytest.mark.parametrize("rebuild", [True, False])
def test_cutoff_initial_request_list_has_a_cli_diagnostic(acquisition, monkeypatch, rebuild):
    args, log, _ = acquisition
    if rebuild:
        args += ["--abr-log", str(log)]

    def respond(request, timeout):
        assert request.get_method() == "GET"
        assert urlsplit(request.full_url).path == "/api/requests"
        return InterruptedReply([])

    monkeypatch.setattr("urllib.request.urlopen", respond)
    result = invoke(cli.main, [*args, "--apply"])
    assert result.returncode == 1 and "IncompleteRead" in result.stderr
    assert not log.exists()
