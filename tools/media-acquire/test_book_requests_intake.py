"""Tests for the book_requests_intake HTTP service."""

from io import BytesIO
from http import HTTPStatus
from http.client import HTTPConnection
from urllib.parse import urlencode
from unittest.mock import Mock

import pytest

import book_requests_intake as module
import book_requests_ledger as ledger


@pytest.fixture
def server(tmp_path, monkeypatch):
    db_path = tmp_path / "ledger.db"
    monkeypatch.setenv("BOOK_REQUESTS_DB", str(db_path))
    monkeypatch.setenv("INTAKE_TRUSTED_PROXIES", "127.0.0.1")
    return "127.0.0.1", 8000, db_path


class HandlerTransport:
    """Pass HTTP bytes between the standard client and the intake handler."""

    def __init__(self):
        self.request = BytesIO()
        self.response = BytesIO()

    def sendall(self, data):
        self.request.write(data)

    def makefile(self, mode):
        self.request.seek(0)
        peer = Mock()
        peer.makefile.return_value = self.request
        peer.sendall.side_effect = self.response.write
        module.IntakeHandler(peer, ("127.0.0.1", 0), None)
        self.response.seek(0)
        return self.response

    def close(self):
        pass


class IntakeConnection(HTTPConnection):
    def connect(self):
        self.sock = HandlerTransport()

def _make_conn(host, port):
    return IntakeConnection(host, port, timeout=5)


def test_valid_intake_flow(server):
    host, port, db_path = server
    # GET the form – should be 200
    conn = _make_conn(host, port)
    conn.request("GET", "/", headers={"Remote-User": "alice"})
    resp = conn.getresponse()
    assert resp.status == HTTPStatus.OK
    body = resp.read().decode()
    assert "Request a book" in body
    conn.close()

    # POST a valid request
    form = {
        "title": "My <b>Book</b>",
        "author": "John Doe",
        "isbn": "1234567890",
        "note": "Test note",
        "type": "ebook",
        "language": "en",
    }
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Content-Length": str(len(urlencode(form))),
        "Remote-User": "alice",
        # Origin must match Host header (host:port)
        "Origin": f"http://{host}:{port}",
    }
    conn = _make_conn(host, port)
    conn.request("POST", "/", body=urlencode(form), headers=headers)
    resp = conn.getresponse()
    # Expect redirect (303 See Other)
    assert resp.status == HTTPStatus.SEE_OTHER
    location = resp.getheader("Location")
    assert location == "/"
    conn.close()

    # Verify entry in ledger DB
    conn_ledger = ledger.connect(db_path)
    rows = ledger.current(conn_ledger)
    # Should have exactly one intake request for alice
    matching = [r for r in rows if r["requester"] == "alice" and r["title"] == "My <b>Book</b>"]
    assert len(matching) == 1
    rec = matching[0]
    assert rec["media"] == "ebook"
    assert rec["language"] == "en"
    assert rec["source"] == "intake"
    assert rec["state"] == "requested"
    conn_ledger.close()

    # GET again, the submitted title should appear escaped in the table
    conn = _make_conn(host, port)
    conn.request("GET", "/", headers={"Remote-User": "alice"})
    resp = conn.getresponse()
    assert resp.status == HTTPStatus.OK
    body = resp.read().decode()
    # HTML escaped version of the title should be present, not raw tags
    assert "My &lt;b&gt;Book&lt;/b&gt;" in body
    conn.close()


def test_missing_remote_user(server):
    host, port, _ = server
    conn = _make_conn(host, port)
    conn.request("GET", "/")  # No Remote-User header
    resp = conn.getresponse()
    assert resp.status == HTTPStatus.UNAUTHORIZED
    conn.close()


def test_untrusted_proxy(server, monkeypatch):
    host, port, db_path = server
    monkeypatch.setenv("INTAKE_TRUSTED_PROXIES", "192.0.2.1")
    assert _get(host, port, "bob")[0] == HTTPStatus.FORBIDDEN
    assert _post(host, port, "bob", {"title": "Title", "type": "ebook", "language": "de"})[0] == HTTPStatus.FORBIDDEN
    assert _rows(db_path) == 0


def test_csrf_origin_mismatch(server):
    host, port, _ = server
    # POST with Origin that does not match Host
    form = {"title": "Title", "type": "ebook", "language": "de"}
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Content-Length": str(len(urlencode(form))),
        "Remote-User": "carol",
        "Origin": "http://other.example.test",
    }
    conn = _make_conn(host, port)
    conn.request("POST", "/", body=urlencode(form), headers=headers)
    resp = conn.getresponse()
    assert resp.status == HTTPStatus.FORBIDDEN
    conn.close()


def test_validation_errors(server):
    host, port, _ = server
    # Missing required title -> should be 400 with error message
    form = {"title": "", "type": "ebook", "language": "de"}
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Content-Length": str(len(urlencode(form))),
        "Remote-User": "dave",
        "Origin": f"http://{host}:{port}",
    }
    conn = _make_conn(host, port)
    conn.request("POST", "/", body=urlencode(form), headers=headers)
    resp = conn.getresponse()
    assert resp.status == HTTPStatus.BAD_REQUEST
    body = resp.read().decode()
    assert "title length must be 1..200" in body
    conn.close()


def test_rate_limit_enforced(server):
    host, port, db_path = server
    # Insert 20 prior requests for user "eve"
    conn = ledger.connect(db_path)
    for i in range(20):
        ledger.record(
            conn,
            request_key=f"intake:{i}",
            state="requested",
            source="intake",
            requester="eve",
            media="ebook",
            title=f"Title {i}",
        )
    conn.close()

    # Now attempt the 21st request via POST – should receive 429
    form = {"title": "New Book", "type": "ebook", "language": "de"}
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Content-Length": str(len(urlencode(form))),
        "Remote-User": "eve",
        "Origin": f"http://{host}:{port}",
    }
    conn_http = _make_conn(host, port)
    conn_http.request("POST", "/", body=urlencode(form), headers=headers)
    resp = conn_http.getresponse()
    assert resp.status == HTTPStatus.TOO_MANY_REQUESTS
    conn_http.close()


# ---------------------------------------------------------------------------
# isolation, escaping, limits, refusals (every refusal must write 0 rows)
# ---------------------------------------------------------------------------

def _rows(db_path):
    if not db_path.exists():
        return 0
    c = ledger.connect(db_path)
    try:
        return c.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    finally:
        c.close()


def _post(host, port, user, form, extra=None, raw_len=None):
    body = urlencode(form)
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Content-Length": str(len(body) if raw_len is None else raw_len),
        "Remote-User": user,
        "Origin": f"http://{host}:{port}",
    }
    headers.update(extra or {})
    c = _make_conn(host, port)
    c.request("POST", "/", body=body, headers=headers)
    r = c.getresponse()
    out = (r.status, r.read().decode())
    c.close()
    return out


def _get(host, port, user, path="/"):
    c = _make_conn(host, port)
    c.request("GET", path, headers={"Remote-User": user} if user else {})
    r = c.getresponse()
    out = (r.status, r.read().decode())
    c.close()
    return out


def test_get_isolation_between_users(server):
    host, port, _ = server
    assert _post(host, port, "anna", {"title": "AnnaSecretBook"})[0] == HTTPStatus.SEE_OTHER
    assert _post(host, port, "bob", {"title": "BobBook"})[0] == HTTPStatus.SEE_OTHER
    assert "AnnaSecretBook" in _get(host, port, "anna")[1]
    assert "BobBook" not in _get(host, port, "anna")[1]
    bob = _get(host, port, "bob")[1]
    assert "BobBook" in bob and "AnnaSecretBook" not in bob


def test_script_in_title_is_escaped(server):
    host, port, _ = server
    _post(host, port, "anna", {"title": "<script>alert(1)</script>", "author": "<img src=x>"})
    body = _get(host, port, "anna")[1]
    assert "<script>alert" not in body
    assert "&lt;script&gt;" in body
    assert "<img src=x>" not in body


def test_healthz(server):
    host, port, _ = server
    assert _get(host, port, None, "/healthz") == (HTTPStatus.OK, "ok")


def test_rate_limit_ignores_abr_events_and_429_writes_nothing(server):
    host, port, db_path = server
    c = ledger.connect(db_path)
    for i in range(30):
        ledger.record(c, f"abr:{i}", "requested", "bridge", requester="eve", media="ebook", title=f"A{i}")
    for i in range(20):
        ledger.record(c, f"intake:{i}", "requested", "intake", requester="eve", media="ebook", title=f"T{i}")
    c.close()
    assert _post(host, port, "eve", {"title": "ok"})[0] == HTTPStatus.TOO_MANY_REQUESTS
    assert _rows(db_path) == 50
    # abr:-only user is not limited
    c = ledger.connect(db_path)
    for i in range(25):
        ledger.record(c, f"abr:z{i}", "requested", "bridge", requester="zed", media="ebook", title=f"Z{i}")
    c.close()
    assert _post(host, port, "zed", {"title": "fine"})[0] == HTTPStatus.SEE_OTHER


def test_oversize_content_length_413_no_row(server):
    host, port, db_path = server
    status, _ = _post(host, port, "anna", {"title": "x"}, raw_len=9000)
    assert status == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert _rows(db_path) == 0


def test_negative_content_length_400_no_row(server):
    host, port, db_path = server
    status, _ = _post(host, port, "anna", {"title": "x"}, raw_len=-1)
    assert status == HTTPStatus.BAD_REQUEST
    assert _rows(db_path) == 0


def test_bad_remote_user_401_no_row(server):
    host, port, db_path = server
    assert _post(host, port, "a b", {"title": "x"})[0] == HTTPStatus.UNAUTHORIZED
    assert _post(host, port, "x" * 65, {"title": "x"})[0] == HTTPStatus.UNAUTHORIZED
    assert _get(host, port, "a b")[0] == HTTPStatus.UNAUTHORIZED
    assert _rows(db_path) == 0


def test_validation_and_csrf_refusals_write_nothing(server):
    host, port, db_path = server
    assert _post(host, port, "anna", {"title": ""})[0] == HTTPStatus.BAD_REQUEST
    assert _post(host, port, "anna", {"title": "x", "type": "bogus"})[0] == HTTPStatus.BAD_REQUEST
    assert _post(host, port, "anna", {"title": "x"}, extra={"Origin": "http://other.example.test"})[0] == HTTPStatus.FORBIDDEN
    assert _rows(db_path) == 0


def test_null_ledger_fields_do_not_crash_render(server):
    host, port, db_path = server
    c = ledger.connect(db_path)
    ledger.record(c, "intake:nulls", "requested", "intake", requester="anna", title="OnlyTitle")
    c.close()
    status, body = _get(host, port, "anna")
    assert status == HTTPStatus.OK and "OnlyTitle" in body


def test_invalid_language_400_body_no_row(server):
    host, port, db_path = server
    status, body = _post(host, port, "anna", {"title": "Valid Title", "language": "zz"})
    assert status == HTTPStatus.BAD_REQUEST
    assert "invalid language" in body
    assert _rows(db_path) == 0


def test_field_length_limits_refused_no_rows(server):
    host, port, db_path = server

    # author of 201 chars -> 400, 0 rows
    status, body = _post(host, port, "anna", {"title": "Valid Title", "author": "a" * 201})
    assert status == HTTPStatus.BAD_REQUEST
    assert "author too long" in body
    assert _rows(db_path) == 0

    # isbn of 33 chars -> 400, 0 rows
    status, body = _post(host, port, "anna", {"title": "Valid Title", "isbn": "9" * 33})
    assert status == HTTPStatus.BAD_REQUEST
    assert "isbn too long" in body
    assert _rows(db_path) == 0

    # note of 501 chars -> 400, 0 rows
    status, body = _post(host, port, "anna", {"title": "Valid Title", "note": "n" * 501})
    assert status == HTTPStatus.BAD_REQUEST
    assert "note too long" in body
    assert _rows(db_path) == 0


def test_boundary_values_accepted_303(server):
    host, port, db_path = server

    # boundary values (author 200, isbn 32, note 500) -> accepted (303, 1 row each)
    status1, _ = _post(host, port, "anna", {"title": "Title Author 200", "author": "a" * 200})
    assert status1 == HTTPStatus.SEE_OTHER
    assert _rows(db_path) == 1

    status2, _ = _post(host, port, "anna", {"title": "Title ISBN 32", "isbn": "9" * 32})
    assert status2 == HTTPStatus.SEE_OTHER
    assert _rows(db_path) == 2

    status3, _ = _post(host, port, "anna", {"title": "Title Note 500", "note": "n" * 500})
    assert status3 == HTTPStatus.SEE_OTHER
    assert _rows(db_path) == 3

    c = ledger.connect(db_path)
    evs = c.execute("SELECT author, isbn, note FROM events ORDER BY id").fetchall()
    c.close()
    assert evs[0]["author"] == "a" * 200
    assert evs[1]["isbn"] == "9" * 32
    assert evs[2]["note"] == "n" * 500
