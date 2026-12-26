"""Synthetic fixtures for the request handoff CLI."""

import http.client
import http.server
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

import book_requests_ledger as ledger
from chaptarr_test_http import invoke, mount

SCRIPT = Path(__file__).with_name("book_requests_chaptarr.py")
API_KEY = "fixture-handoff-key"
EBOOK_ROOT, AUDIO_ROOT = "/fixture/ebooks", "/fixture/audiobooks"
ROOTS = [{"id": 1, "path": EBOOK_ROOT, "name": "ebooks"},
         {"id": 2, "path": AUDIO_ROOT, "name": "audiobooks"}]
QPROFS = [{"id": 1, "name": "Fixture E-Book Quality", "profileType": "ebook"},
          {"id": 2, "name": "Fixture Audiobook Quality", "profileType": "audiobook"}]
MPROFS = [{"id": 2, "name": "Fixture Ebook Metadata", "profileType": "ebook"},
          {"id": 1, "name": "Fixture Audio Metadata", "profileType": "audiobook"}]
NOW = "2026-10-12T10:00:00Z"


def hit(title, author, fbid, faid=None, extra=None):
    au = {"authorName": author, "foreignAuthorId": faid or f"a{fbid}"}
    au.update(extra or {})
    return {"title": title, "foreignBookId": fbid, "author": au}


class State:
    def __init__(self, lookups, authors=(), books=(), indexers=(), fail=None):
        self.lookups, self.authors, self.books = lookups, list(authors), list(books)
        self.indexers = list(indexers)
        self.fail = dict(fail or {})        # "METHOD /path" -> HTTP status
        self.fail_detail = {}               # "METHOD /path" -> error body message (default "forced")
        self.log = []
        self.tags = [{"id": 11, "label": "de"}]
        self.drop = set()                   # "METHOD /path" -> close the socket, no response
        self.build_catalogue = True        # False: a new author's books are not there yet
        self.ignore_specific_book = False   # True: live Chaptarr ignores monitor=specificBook and
                                            # monitors the author's WHOLE lane on POST /author
        self.author_post_parked = False
        self.book_post_no_id = False        # True: POST /book is accepted but returns no id
        self.next_id = 100
        self.roots, self.qprofs = ROOTS, QPROFS
        self.mprofs = list(MPROFS)
        self.lookup_raw = {}
        self.lookup_bad_http = set()
        self.fail_nth = {}                  # "METHOD /path" -> (nth call, HTTP status)
        self.raw_response = {}              # "GET /full/path" -> (bytes, content-type) served as 200
        self.seen = {}


def make_server(st):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, payload, code=200):
            raw = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _failed(self, method, path):
            if f"{method} {path}" in st.drop:
                raise http.client.RemoteDisconnected("fixture connection closed")
            code = st.fail.get(f"{method} {path}")
            nth = st.fail_nth.get(f"{method} {path}")
            if nth:
                st.seen[f"{method} {path}"] = n = st.seen.get(f"{method} {path}", 0) + 1
                code = code or (nth[1] if n == nth[0] else None)
            if code:
                msg = st.fail_detail.get(f"{method} {path}", "forced")
                self._send([{"errorMessage": msg}], code)
            return bool(code)

        def do_GET(self):
            u = urlparse(self.path)
            st.log.append(("GET", self.path, None))
            raw = st.raw_response.get(f"GET {self.path}")
            if raw:
                data, ctype = raw
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self._failed("GET", u.path):
                return
            tbl = {"/api/v1/indexer": st.indexers, "/api/v1/rootfolder": st.roots,
                   "/api/v1/qualityprofile": st.qprofs, "/api/v1/metadataprofile": st.mprofs,
                   "/api/v1/tag": st.tags, "/api/v1/author": st.authors}
            if u.path in tbl:
                return self._send(tbl[u.path])
            m = re.fullmatch(r"/api/v1/author/(\d+)", u.path)
            if m:
                for a in st.authors:
                    if str(a.get("id")) == m.group(1):
                        return self._send(a)
                return self._send({}, 404)
            if u.path == "/api/v1/book":
                aid = parse_qs(u.query).get("authorId")
                rows = [b for b in st.books if not aid or str(b.get("authorId")) == aid[0]]
                return self._send(rows)
            if u.path == "/api/v1/book/lookup":
                term_val = parse_qs(u.query).get("term", [""])[0]
                if term_val in st.lookup_bad_http:
                    raise http.client.BadStatusLine("fixture bad status")
                if term_val in st.lookup_raw:
                    raw_data = st.lookup_raw[term_val]
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(raw_data)))
                    self.end_headers()
                    self.wfile.write(raw_data)
                    return
                return self._send(st.lookups.get(term_val, []))
            self._send({}, 404)

        def _body(self):
            return json.loads(self.rfile.read(int(self.headers["Content-Length"])))

        def do_PUT(self):
            body = self._body()
            st.log.append(("PUT", self.path, body))
            if self._failed("PUT", self.path):
                return
            for b in st.books:
                if b["id"] in body["bookIds"]:
                    b["monitored"] = body["monitored"]
            self._send({})

        def do_POST(self):
            body = self._body()
            st.log.append(("POST", self.path, body))
            if self._failed("POST", self.path):
                return
            if self.path == "/api/v1/author":
                if st.author_post_parked:
                    return self._send({}, 202)
                if not (body.get("ebookQualityProfileId") or body.get("audiobookQualityProfileId")):
                    return self._send([{"errorMessage": "quality profile"}], 400)
                body = dict(body, id=st.next_id)
                st.next_id += 1
                st.authors.append(body)
                want = {str(x) for x in body["addOptions"].get("booksToMonitor") or []}
                for hits in st.lookups.values():
                    for h in hits:
                        if h["author"]["foreignAuthorId"] != body["foreignAuthorId"]:
                            continue
                        if not st.build_catalogue:
                            continue
                        if any(b["foreignBookId"] == h["foreignBookId"] for b in st.books):
                            continue
                        # ignore_specific_book: monitor the WHOLE lane (live Chaptarr may not
                        # honour monitor=specificBook); else only the requested book, unmonitored.
                        ignore = st.ignore_specific_book
                        if not ignore and str(h["foreignBookId"]) not in want:
                            continue
                        st.books.append({"id": st.next_id, "foreignBookId": h["foreignBookId"],
                                         "title": h["title"], "authorId": body["id"],
                                         "mediaType": body["addOptions"]["mediaType"],
                                         "monitored": bool(ignore)})
                        st.next_id += 1
                return self._send(body)
            if self.path == "/api/v1/book":
                if st.book_post_no_id:      # accepted, but the id is not (yet) in the response
                    return self._send({})
                body = dict(body, id=st.next_id)
                st.next_id += 1
                st.books.append({"id": body["id"], "foreignBookId": body["foreignBookId"],
                                 "title": body["title"], "authorId": body["authorId"],
                                 "mediaType": body["mediaType"], "monitored": False})
                return self._send(body)
            self._send(dict(body, id=st.next_id))

    return H


@pytest.fixture
def fake(monkeypatch):
    next_host = iter(range(1000))

    def start(lookups, **kw):
        st = State(lookups, **kw)
        st.url = mount(monkeypatch, make_server(st), f"handoff-{next(next_host)}.example.test")
        return st

    return start


@pytest.fixture
def env(tmp_path):
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"CHAPTARR_API": API_KEY}))
    keys.chmod(0o600)
    return {"keys": str(keys), "db": tmp_path / "ledger.db"}


def add_request(env, key, title, author, media="ebook", state="requested", ts=NOW, **kw):
    conn = ledger.connect(env["db"])
    ledger.record(conn, key, state, "bridge", requester="u", media=media, title=title,
                  author=author, payload={"origin": "shelfmark"}, ts=ts, **kw)
    conn.close()


def state_of(env, key):
    conn = ledger.connect(env["db"])
    row = ledger.latest(conn, key)
    conn.close()
    return row


def events_of(env, key):
    conn = ledger.connect(env["db"])
    rows = [dict(r) for r in conn.execute("SELECT * FROM events WHERE request_key=? ORDER BY id", (key,))]
    conn.close()
    return rows


def run(st, env, *args, now=NOW):
    import book_requests_chaptarr as handoff

    p = invoke(handoff.main, ["--keys-file", env["keys"], "--url", st.url,
                             "--db", str(env["db"]), "--now", now, *args])
    return p, p.stdout.splitlines()


def summary(lines):
    return json.loads(lines[-1])


def calls(st, method):
    return [(p, b) for m, p, b in st.log if m == method]


def mutations(st):
    return [(m, p) for m, p, _ in st.log if m != "GET"]


def term(title, author):
    return f"{title} {author}"
