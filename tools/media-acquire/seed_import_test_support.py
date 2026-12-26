"""Synthetic responses for the seed importer, served through the shared HTTP fixture."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from chaptarr_test_http import invoke, mount


KEY = "synthetic seed key+/?"
HOST = "seed-import.example.invalid"
ROOT = "/fictional-bindery/digital"
QUALITY = "Fable PDF"
METADATA = "Invented Index"
AUTHOR = "Nerissa Vell"
TITLE = "The Porcelain Meridian"
ROW = "eb-kite"
FOREIGN = "work-kite"
LANGUAGE_TAG = "fictional-birch-text"


SECOND = "A Violin for the Tides"
SECOND_AUTHOR = "Elowen Skarn"
SECOND_ID = "eb-reef"


def another(service, seed, *, pending=False):
    """Add a distinct invented seed and its lookup and catalogue records."""
    book = candidate(SECOND, SECOND_AUTHOR, "work-reef", "person-reef")
    service.lookups[SECOND] = [book]
    service.new_catalogues[SECOND_AUTHOR] = [catalogue(SECOND, "work-reef", 8563)]
    with seed.open("a", encoding="utf-8") as file:
        file.write(f"{SECOND_ID}\t{SECOND}\t{SECOND_AUTHOR}\tebook\tda\n")
    if pending:
        service.pending.add(SECOND_AUTHOR)


def candidate(title=TITLE, author=AUTHOR, work=FOREIGN, person="person-kite", **extra):
    """Build a synthetic book lookup response."""
    return dict(title=title, foreignBookId=work,
                author={"authorName": author, "foreignAuthorId": person}, **extra)


def catalogue(title=TITLE, work=FOREIGN, book_id=8301, **extra):
    """Build a synthetic catalogue row, with the local author assigned by the service."""
    return {"title": title, "foreignBookId": work, "id": book_id, "monitored": False, **extra}


class Service:
    """An offline Chaptarr fixture with explicit per-author catalogues."""

    def __init__(self):
        self.lookups = {TITLE: [candidate()]}
        self.author_lookups = {}
        self.authors = {}
        self.books = {}
        self.new_catalogues = {AUTHOR: [catalogue()]}
        self.requests = []
        self.indexers = []
        self.roots = [{"mediaType": "ebook", "path": ROOT}]
        self.quality = [{"id": 697, "profileType": "ebook", "name": QUALITY}]
        self.metadata = [{"id": 481, "metadataProfileType": "ebook", "name": METADATA}]
        self.tags = [{"id": 974, "label": LANGUAGE_TAG}]
        self.pending = set()
        self.flip_author = False
        self.drop_tag = False
        self.monitor_persists = True
        self.queue = 0
        self.grabs = 0
        self.after_monitor = None
        self.reject_monitor = None

    def add_author(self, name=AUTHOR, person="person-kite", rows=None, **extra):
        """Install one live author with a copy of the supplied catalogue."""
        aid = 5140 + len(self.authors)
        self.authors[aid] = dict(id=aid, authorName=name, foreignAuthorId=person, **extra)
        self.books[aid] = [dict(row, authorId=aid) for row in
                           (self.new_catalogues.get(name, []) if rows is None else rows)]
        return aid

    def response(self, method, route, query, payload):
        """Handle the exact API surface that the importer uses."""
        self.requests.append((method, route, query, payload))
        if method == "GET":
            static = {"indexer": self.indexers, "author": list(self.authors.values()),
                      "rootfolder": self.roots, "qualityprofile": self.quality,
                      "metadataprofile": self.metadata, "tag": self.tags,
                      "queue": {"totalRecords": self.queue},
                      "history": {"totalRecords": self.grabs}}
            if route in static:
                return 200, static[route]
            if route == "book/lookup":
                term = query["term"][0]
                return 200, [record for record_list in self.lookups.values()
                             for record in record_list
                             if term == f"{record['title']} {record['author']['authorName']}"]
            if route == "author/lookup":
                return 200, self.author_lookups.get(query["term"][0], [])
            if route == "book" and "authorId" in query:
                return 200, self.books.get(int(query["authorId"][0]), [])
            if route.startswith("author/"):
                return 200, self.authors[int(route.split("/")[1])]
        if method == "POST" and route == "author":
            name = payload["authorName"]
            if name in self.pending:
                return 202, None
            fields = {k: v for k, v in payload.items() if k not in ("authorName", "foreignAuthorId")}
            if self.flip_author:
                fields["ebookMonitored"] = True
            if self.drop_tag:
                fields.pop("ebookTags", None)
            aid = self.add_author(name, payload["foreignAuthorId"], **fields)
            return 201, {"id": aid}
        if method == "PUT" and route.startswith("author/"):
            self.authors[int(route.split("/")[1])] = payload
            return 200, payload
        if method == "PUT" and route == "book/monitor":
            if self.reject_monitor is not None:
                return 400, {"detail": self.reject_monitor}
            if self.monitor_persists:
                for rows in self.books.values():
                    for row in rows:
                        if row["id"] in payload["bookIds"]:
                            row["monitored"] = payload["monitored"]
            if self.after_monitor:
                self.after_monitor(self)
            return 200, []
        return 500, {"detail": "unexpected route in fixture"}

    @property
    def writes(self):
        """Return writes in request order."""
        return [(method, route, payload) for method, route, _, payload in self.requests
                if method != "GET"]


@pytest.fixture
def seed_cli(tmp_path, monkeypatch):
    """Run the actual argument parser and API client against invented inputs."""
    service = Service()

    class Handler:
        def dispatch(self):
            assert self.headers["X-Api-Key"] == KEY
            url = urlsplit(self.path)
            assert url.path.startswith("/api/v1/")
            payload = json.loads(self.rfile.read()) if int(self.headers["Content-Length"]) else None
            status, body = service.response(self.command, url.path.removeprefix("/api/v1/"),
                                            parse_qs(url.query), payload)
            self.send_response(status)
            if body is not None:
                self.wfile.write(json.dumps(body).encode())

        def do_GET(self):
            self.command = "GET"
            self.dispatch()

        def do_POST(self):
            self.command = "POST"
            self.dispatch()

        def do_PUT(self):
            self.command = "PUT"
            self.dispatch()

    url = mount(monkeypatch, Handler, HOST)
    for var in ("CHAPTARR_URL", "CHAPTARR_API", "CHAPTARR_DATA_PATH",
                "CHAPTARR_AUTHOR_ALIASES", "CHAPTARR_TITLE_ALIASES"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("CHAPTARR_URL", url)
    monkeypatch.setenv("CHAPTARR_API", KEY)
    seed = tmp_path / "reading-list.tsv"
    seed.write_text(f"{ROW}\t{TITLE}\t{AUTHOR}\tebook\tfr\n", encoding="utf-8")
    backup = tmp_path / "before.json"
    state = tmp_path / "resume.json"
    metrics = tmp_path / "runs.jsonl"

    def run(action="diff", *options, confirmed=False, batch=False, aliases=False, include_seed=True,
            batch_profile_word="abridged"):
        """Invoke the CLI with synthetic settings and optional overrides."""
        from chaptarr_seed_import import main

        args = ["--poll-start", "0.001", action, "--sleep", "0", "--catalogue-wait", "0.04",
                "--author-wait", "0"]
        if include_seed:
            args += ["--seed", str(seed)]
        if not aliases:
            args += ["--no-aliases"]
        if batch:
            args += ["--author-batch", "3", "--state", str(state), "--metrics", str(metrics),
                     "--data-path", str(tmp_path), "--min-free-gb", "0", "--settle-interval", "0",
                     "--settle-wait", "0.2"]
            if batch_profile_word is not None:
                args += ["--refuse-metadata-profile-word", batch_profile_word]
        if confirmed:
            args += ["--yes", "--backup", str(backup)]
        return invoke(main, args + list(options))

    return service, run, seed, backup, state, metrics


def summary(result):
    """Decode the CLI's last stdout line."""
    return json.loads(result.stdout.splitlines()[-1])
