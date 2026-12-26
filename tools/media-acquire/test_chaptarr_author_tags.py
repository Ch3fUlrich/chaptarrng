"""Exercise diff and apply through the CLI with an offline Chaptarr transport."""

import io
import json
import re
import sqlite3
import stat
import urllib.request
from http.client import responses
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from urllib.response import addinfourl

import pytest


API_KEY = "test-key"
TAGS = [{"id": 11, "label": "de"}, {"id": 12, "label": "kids"}, {"id": 13, "label": "kids-de"}]
DE_ADULT = {"title": "Der Nebelturm Hörbuch", "overview": ""}
DE_KIDS = {"title": "Tilda Tintenfisch Hörbuch", "overview": ""}
EN_KIDS = {"title": "Milo Mooncart and the Copper Map", "overview": ""}
EN_PLAIN = {"title": "The Moth Compass", "overview": ""}


class ChaptarrTransport(urllib.request.BaseHandler):
    """Respond to the tagger's actual HTTP requests without opening sockets."""

    handler_order = 100

    def http_open(self, request):
        """Record the request and model Chaptarr's reads, writes and redirects."""
        state = self.state
        parts = urlsplit(request.full_url)
        path = parts.path
        method = request.get_method()
        body = json.loads(request.data) if request.data else None
        state.log.append((method, request.selector if method == "PUT" else path, body))
        state.keys_seen.add(request.get_header("X-api-key"))
        if path == "/api/v1/tag" and state.http_status:
            headers = {"location": "http://other.invalid/outside"} if state.http_status == 302 else None
            return self.respond(request, state.http_status, {}, headers)
        if state.fail:
            raise OSError(API_KEY)
        if path == "/api/v1/tag":
            return self.respond(request, 200, state.tags)
        if path == "/api/v1/author":
            return self.respond(request, 200, state.authors)
        if path == "/api/v1/book":
            author_id = int(parse_qs(parts.query)["authorId"][0])
            return self.respond(request, 200, state.books.get(author_id, []))
        match = re.fullmatch(r"/api/v1/author/(\d+)", path)
        if match:
            for index, item in enumerate(state.authors):
                if item["id"] == int(match[1]):
                    if method == "PUT" and parts.query == "moveFiles=false":
                        if state.backup_at_first_put is None:
                            state.backup_at_first_put = bool(state.backup_path and Path(state.backup_path).exists())
                        if state.persist:
                            state.authors[index] = body
                        return self.respond(request, 200, {})
                    return self.respond(request, 200, item)
        return self.respond(request, 404, {})

    @staticmethod
    def respond(request, code, payload, headers=None):
        """Create a response accepted by urllib's normal HTTP error processing."""
        response = addinfourl(io.BytesIO(json.dumps(payload).encode()), headers or {},
                              request.full_url, code)
        response.msg = responses[code]
        return response


@pytest.fixture
def fake(monkeypatch, capsys, tmp_path):
    """Inject the HTTP transport and deployment settings at the CLI boundary."""
    rules = tmp_path / "audience.json"
    rules.write_text(json.dumps({
        "german": ["tilda[ ._-]*tintenfisch", "milo[ ._-]*mooncart"],
        "english": ["milo[ ._-]*mooncart"],
        "german_seed": [r"luma[ ._-]*(?:folge|\d)"],
    }), encoding="utf-8")
    monkeypatch.setenv("CHAPTARR_URL", "http://chaptarr.invalid")
    monkeypatch.setenv("BOOK_REQUESTS_DB", str(tmp_path / "no-ledger.db"))
    monkeypatch.delenv("CHAPTARR_API", raising=False)
    monkeypatch.delenv("APPS_ROOT", raising=False)
    build_opener = urllib.request.build_opener

    def start(authors, books, tags=TAGS):
        state = SimpleNamespace(
            authors=authors, books=books, tags=tags, log=[], keys_seen=set(),
            backup_path=None, backup_at_first_put=None, persist=True,
            http_status=None, fail=False, capsys=capsys, rules=rules,
        )
        transport = ChaptarrTransport()
        transport.state = state
        monkeypatch.setattr(urllib.request, "build_opener",
                            lambda *handlers: build_opener(
                                transport, urllib.request.ProxyHandler({}), *handlers))
        return state

    return start


@pytest.fixture
def keys(tmp_path):
    """Create a named private keys file with a synthetic credential."""
    path = tmp_path / "keys.json"
    path.write_text(json.dumps({"CHAPTARR_API": API_KEY}), encoding="utf-8")
    path.chmod(0o600)
    return str(path)


def run(state, keys, action, *options, ledger=None, rules=True):
    """Invoke the parser and command, capturing its exit code and output."""
    import chaptarr_author_tags as tags

    args = [action, *options]
    if keys is not None:
        args.extend(("--keys-file", keys))
    if ledger is not None:
        args.extend(("--ledger", str(ledger)))
    if rules:
        args.extend(("--audience-rules", str(state.rules)))
    try:
        code = tags.main(args)
    except SystemExit as exc:
        code = exc.code
    output = state.capsys.readouterr()
    return SimpleNamespace(returncode=code, stdout=output.out, stderr=output.err), output.out.splitlines()


def author(i, name, tags=(), ebook=()):
    return {"id": i, "authorName": name, "tags": list(tags) + list(ebook),
            "audiobookTags": list(tags), "ebookTags": list(ebook), "monitored": True}


def test_kids_de_rule_and_unmatched_without_verbose(fake, keys):
    st = fake([author(1, "Nella Mistral"), author(2, "Perrin Dusk")],
              {1: [DE_KIDS], 2: [EN_PLAIN]})
    p, lines = run(st, keys, "diff")
    assert p.returncode == 1
    assert lines[0] == "TAG 1 Nella Mistral: +de +kids +kids-de"
    assert not any(m == "PUT" for m, _, _ in st.log)
    assert "UNMATCHED 2 Perrin Dusk: de_votes=0 en_votes=0 abstain=1 kids=no" in lines
    assert json.loads(lines[-1]) == {"action": "diff", "tag": 1, "unmatched": 1, "written": 0}


def test_no_signal_exit_0(fake, keys):
    st = fake([author(2, "Perrin Dusk")], {2: [EN_PLAIN]})
    p, lines = run(st, keys, "diff")
    assert p.returncode == 0
    assert json.loads(lines[-1])["tag"] == 0


def test_en_kids_and_de_adult(fake, keys):
    st = fake([author(1, "Arlo Pennant"), author(2, "Ivo Kingfisher")],
              {1: [EN_KIDS], 2: [DE_ADULT]})
    p, lines = run(st, keys, "diff")
    assert "TAG 1 Arlo Pennant: +kids" in lines
    assert "TAG 2 Ivo Kingfisher: +de" in lines


def test_missing_tag_label_exit_4(fake, keys):
    st = fake([author(1, "A")], {1: [DE_KIDS]}, tags=TAGS[:2])
    p, lines = run(st, keys, "diff")
    assert p.returncode == 4
    assert "ERROR missing tag label kids-de" in lines
    assert not any(m == "PUT" for m, _, _ in st.log)


def test_apply_backup_before_put_add_only_and_idempotent(fake, keys, tmp_path):
    st = fake([author(1, "Nella Mistral", [99], [55]), author(2, "Ivo Kingfisher")],
              {1: [DE_KIDS], 2: [DE_ADULT]})
    backup = str(tmp_path / "bk.json")
    st.backup_path = backup
    before = json.loads(json.dumps(st.authors))
    p, lines = run(st, keys, "apply", "--yes", "--backup", backup)
    assert p.returncode == 0, p.stderr
    assert st.backup_at_first_put is True
    bk = json.loads(Path(backup).read_text(encoding="utf-8"))
    assert bk == {"1": {"name": "Nella Mistral", "audiobookTags": [99], "ebookTags": [55]},
                  "2": {"name": "Ivo Kingfisher", "audiobookTags": [], "ebookTags": []}}
    assert stat.S_IMODE(Path(backup).stat().st_mode) == 0o600
    puts = {int(pth.split("/")[4].split("?")[0]): b for m, pth, b in st.log if m == "PUT"}
    assert set(puts) == {1, 2}
    # Add-only: the PUT body == GET body except audiobookTags
    assert puts[1] == dict(before[0], audiobookTags=[11, 12, 13, 99])
    assert puts[1]["ebookTags"] == [55]
    assert json.loads(lines[-1]) == {"action": "apply", "tag": 2, "unmatched": 0, "written": 2}
    p, lines = run(st, keys, "diff")
    assert p.returncode == 0
    assert json.loads(lines[-1])["tag"] == 0
    assert not any(l.startswith("TAG") for l in lines)


def test_never_calls_author_editor(fake, keys, tmp_path):
    st = fake([author(1, "A")], {1: [DE_ADULT]})
    run(st, keys, "apply", "--yes", "--backup", str(tmp_path / "bk.json"))
    assert not any("editor" in pth for _, pth, _ in st.log)


def test_unpersisted_put_fails_verify_exit_3(fake, keys, tmp_path):
    st = fake([author(1, "A"), author(2, "B")], {1: [DE_ADULT], 2: [DE_ADULT]})
    st.persist = False
    p, lines = run(st, keys, "apply", "--yes", "--backup", str(tmp_path / "bk.json"))
    assert p.returncode == 3
    assert "VERIFY-FAILED 1 A: want de have " in lines
    assert "Traceback" not in p.stderr
    assert json.loads(lines[-1])["written"] == 0
    p, lines = run(st, keys, "diff")
    assert "TAG 1 A: +de" in lines


def test_partial_existing_tags_only_missing_listed(fake, keys):
    st = fake([author(1, "Nella Mistral", [11])], {1: [DE_KIDS]})
    p, lines = run(st, keys, "diff")
    assert lines[0] == "TAG 1 Nella Mistral: +kids +kids-de"


def test_apply_without_yes_or_backup_no_write(fake, keys, tmp_path):
    st = fake([author(1, "A")], {1: [DE_ADULT]})
    p, lines = run(st, keys, "apply", "--backup", str(tmp_path / "bk.json"))
    assert p.returncode == 0
    assert json.loads(lines[-1])["written"] == 0
    p2, _ = run(st, keys, "apply", "--yes")
    assert p2.returncode == 2
    assert not any(m == "PUT" for m, _, _ in st.log)
    assert not (tmp_path / "bk.json").exists()


def test_no_secret_leak(fake, keys, tmp_path):
    st = fake([author(1, "A")], {1: [DE_ADULT]})
    backup = str(tmp_path / "bk.json")
    p, _ = run(st, keys, "apply", "--yes", "--backup", backup)
    assert API_KEY not in p.stdout and API_KEY not in p.stderr
    assert API_KEY not in Path(backup).read_text(encoding="utf-8")
    assert API_KEY in st.keys_seen              # header was actually sent


@pytest.mark.parametrize(
    "title,language,labels",
    [("The Moth Compass", "de", "+de"), ("Luma Folge 3: Über dem Nebel", "en", "+de +kids +kids-de")],
)
def test_ledger_de_signal_read_only(fake, keys, tmp_path, monkeypatch, title, language, labels):
    """Read the ledger in read-only mode and classify its language and seed signals."""
    db = tmp_path / "ledger.db"
    import book_requests_ledger as led
    conn = led.connect(db)
    led.record(conn, request_key="k1", source=led.SOURCES[0], state=led.STATES[0],
               title=title, author="Ledgerauthor", language=language)
    conn.close()
    before = db.read_bytes()
    connect = Mock(wraps=sqlite3.connect)
    monkeypatch.setattr(sqlite3, "connect", connect)
    st = fake([author(1, "Ledgerauthor")], {1: [EN_PLAIN]})
    p, lines = run(st, keys, "diff", ledger=str(db))
    assert f"TAG 1 Ledgerauthor: {labels}" in lines
    connect.assert_called_once_with(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    assert db.read_bytes() == before
    # missing ledger path => silently skipped
    p, lines = run(st, keys, "diff", ledger=str(tmp_path / "absent.db"))
    assert p.returncode == 0


def _mostly_signal_less_books():
    return ([{"title": f"Folge {i}", "overview": ""} for i in range(30)]
            + [{"title": "Tilda Tintenfisch in der Küche", "overview": ""},
               {"title": "Tilda Tintenfisch und der Nebel", "overview": ""}])


def test_signal_less_books_abstain_and_german_kids_regex(fake, keys):
    st = fake([author(1, "Lina Loom")], {1: _mostly_signal_less_books()})
    p, lines = run(st, keys, "diff")
    assert "TAG 1 Lina Loom: +de +kids +kids-de" in lines


def test_language_votes_abstain_logic():
    import chaptarr_author_tags as t
    en_ov = "A long enough English overview about a detective in London who solves crimes."
    de_ov = "Der Kommissar und die Frau sind in der Stadt, das ist ein Fall für ihn."
    books = [{"title": "x", "overview": ""}, {"title": "y", "overview": "short"},
             {"title": "z", "overview": en_ov}, {"title": "w", "overview": de_ov},
             {"title": "Über", "overview": ""}]
    assert t.language_votes(books) == (2, 1, 2)
    de, kids, votes = t.classify([{"title": "z", "overview": en_ov}] * 2 + [{"title": "Über"}], [])
    assert not de and votes == (1, 2, 0)
    de, _, _ = t.classify([{"title": "q"}], [{"language": "de", "title": "q"}])
    assert de


def test_override_replaces_classifier(fake, keys, tmp_path):
    ov = tmp_path / "ov.json"
    ov.write_text(json.dumps({"_comment": "c", "authors": {"lina loom": ["de", "kids"]}}))
    st = fake([author(1, "Lina Loom")], {1: [EN_PLAIN]})
    p, lines = run(st, keys, "diff", "--override", str(ov))
    assert "TAG 1 Lina Loom: +de +kids +kids-de" in lines


def test_override_unknown_label_exit_4(fake, keys, tmp_path):
    """Report the author and invalid label from the override file."""
    ov = tmp_path / "ov.json"
    ov.write_text(json.dumps({"authors": {"A": ["kids-de"]}}))
    st = fake([author(1, "A")], {1: [EN_PLAIN]})
    p, lines = run(st, keys, "diff", "--override", str(ov))
    assert p.returncode == 4
    assert "ERROR override A: unknown label kids-de" in lines


@pytest.mark.parametrize("title", ["Luma 5", "Luma Folge 3", "Luma 8"])
def test_english_seed_only_is_kids_not_de(fake, keys, title):
    st = fake([author(1, "Some English Author")], [])
    st.books = {1: [{"title": title, "overview": ""}]}
    p, lines = run(st, keys, "diff")
    assert "TAG 1 Some English Author: +kids" in lines


def test_an_english_series_name_keeps_a_german_seed_hit_from_making_the_author_german(fake):
    import book_audience
    import chaptarr_author_tags as tags

    rules = book_audience.load_rules(fake([], {}).rules)
    title = "Luma 5 und Milo Mooncart f\u00fcr alle"
    assert tags.classify([], [{"title": title}], rules)[:2] == (False, True)
    assert tags.classify([], [{"title": title.replace("Milo Mooncart", "Freunde")}], rules)[:2] == (True, True)


def test_german_kids_and_english_series_overlap(fake, keys):
    st = fake([author(1, "A"), author(2, "B")],
              {1: [{"title": "Tilda Tintenfisch in der Küche", "overview": ""}],
               2: [{"title": "Milo Mooncart und der Stein", "overview": ""}]})
    p, lines = run(st, keys, "diff")
    assert "TAG 1 A: +de +kids +kids-de" in lines
    assert "TAG 2 B: +kids" in lines


def test_override_line_and_unmatched_only_when_empty(fake, keys, tmp_path):
    ov = tmp_path / "ov.json"
    ov.write_text(json.dumps({"authors": {"a": ["de"], "b": []}}))
    st = fake([author(1, "A"), author(2, "B")], {1: [EN_KIDS], 2: [DE_ADULT]})
    p, lines = run(st, keys, "diff", "--override", str(ov), "--verbose")
    assert "OVERRIDE 1 A: de=True kids=False" in lines
    assert "OVERRIDE 2 B: de=False kids=False" in lines
    assert "TAG 1 A: +de" in lines
    assert not any(l.startswith("UNMATCHED") for l in lines)
