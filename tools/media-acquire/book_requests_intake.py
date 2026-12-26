"""E‑book / comic / manga / magazine intake service.
Runs behind a reverse‑proxy that sets a ``Remote-User`` header.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_requests_ledger as ledger


def _trusted_proxies() -> set[str]:
    """Read the comma-separated allowlist of reverse-proxy addresses."""
    raw = os.getenv("INTAKE_TRUSTED_PROXIES", "")
    return {ip.strip() for ip in raw.split(",") if ip.strip()}


class IntakeHandler(BaseHTTPRequestHandler):
    server_version = "Intake/1.0"

    def _send(self, status: HTTPStatus, body: bytes = b"", headers: dict | None = None) -> None:
        self.send_response(status.value)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if headers:
            for k, v in headers.items():
                self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _reject(self, status: HTTPStatus, msg: str) -> None:
        self._send(status, msg.encode())

    def _require_trusted(self) -> bool:
        if self.client_address[0] not in _trusted_proxies():
            self._reject(HTTPStatus.FORBIDDEN, "Forbidden: untrusted client")
            return False
        return True

    def _require_user(self) -> str | None:
        user = self.headers.get("Remote-User")
        if not user:
            self._reject(HTTPStatus.UNAUTHORIZED, "Unauthorized: missing Remote-User")
            return None
        user = user.strip()
        if len(user) > 64 or not re.fullmatch(r"[A-Za-z0-9._@-]+", user):
            self._reject(HTTPStatus.UNAUTHORIZED, "Unauthorized: invalid Remote-User")
            return None
        return user

    def _csrf_check(self) -> bool:
        origin = self.headers.get("Origin")
        if origin:
            if urlparse(origin).netloc != self.headers.get("Host", ""):
                self._reject(HTTPStatus.FORBIDDEN, "Forbidden: CSRF check failed")
                return False
        return True

    def do_GET(self):
        if not self._require_trusted():
            return
        if self.path == "/healthz":
            self._send(HTTPStatus.OK, b"ok")
            return
        user = self._require_user()
        if not user:
            return
        if self.path != "/":
            self._reject(HTTPStatus.NOT_FOUND, "Not Found")
            return
        body = self._render_form(user).encode()
        self._send(HTTPStatus.OK, body)

    def do_POST(self):
        if not self._require_trusted():
            return
        if not self._csrf_check():
            return
        user = self._require_user()
        if not user:
            return
        if self.path != "/":
            self._reject(HTTPStatus.NOT_FOUND, "Not Found")
            return
        length_hdr = self.headers.get("Content-Length")
        if not length_hdr:
            self._reject(HTTPStatus.BAD_REQUEST, "Missing Content-Length")
            return
        try:
            length = int(length_hdr)
        except ValueError:
            self._reject(HTTPStatus.BAD_REQUEST, "Invalid Content-Length")
            return
        if length < 0:
            self._reject(HTTPStatus.BAD_REQUEST, "Invalid Content-Length")
            return
        if length > 8192:
            self._reject(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Payload Too Large")
            return
        fields = parse_qs(self.rfile.read(length).decode("utf-8", errors="replace"))
        def get(k: str) -> str:
            return fields.get(k, [""])[0].strip()
        title, author, isbn, note = get("title"), get("author"), get("isbn"), get("note")
        media_type, language = get("type") or "ebook", get("language") or "de"
        errors = []
        if not (1 <= len(title) <= 200):
            errors.append("title length must be 1..200")
        if len(author) > 200:
            errors.append("author too long")
        if len(isbn) > 32:
            errors.append("isbn too long")
        if len(note) > 500:
            errors.append("note too long")
        if media_type not in ledger.MEDIA:
            errors.append("invalid type")
        if language not in ("de", "en", "other"):
            errors.append("invalid language")
        conn = ledger.connect()
        try:
            now = datetime.now(timezone.utc)
            cutoff = (now - timedelta(days=1)).isoformat(timespec="seconds").replace("+00:00", "Z")
            cur = conn.execute(
                "SELECT COUNT(DISTINCT request_key) FROM events WHERE request_key LIKE 'intake:%' AND requester=? AND ts>=?",
                (user, cutoff),
            )
            if cur.fetchone()[0] >= 20:
                self._reject(HTTPStatus.TOO_MANY_REQUESTS, "Too Many Requests")
                return
            if errors:
                self._send(HTTPStatus.BAD_REQUEST, self._render_form(user, error="; ".join(errors)).encode())
                return
            key = "intake:" + uuid.uuid4().hex
            lang_val = None if language == "other" else language
            ledger.record(conn, key, "requested", "intake", requester=user, media=media_type, title=title, author=author, isbn=isbn, language=lang_val, note=note)
        finally:
            conn.close()
        self.send_response(HTTPStatus.SEE_OTHER.value)
        self.send_header("Location", "/")
        self.end_headers()

    def _render_form(self, user: str, error: str | None = None) -> str:
        import html
        conn = ledger.connect()
        try:
            rows = [r for r in ledger.current(conn) if r["request_key"].startswith("intake:") and r["requester"] == user]
        finally:
            conn.close()
        rows.sort(key=lambda r: r["first_ts"])
        css = "body{font-family:sans-serif;margin:2rem;}form{margin-bottom:2rem;}label{display:block;margin-top:0.5rem;}input,select,textarea{width:100%;max-width:400px;}table{border-collapse:collapse;width:100%;max-width:800px;}th,td{border:1px solid #ccc;padding:0.3rem;}th{background:#eee;}"
        parts = ["<!doctype html><html><head><meta charset='utf-8'><style>"+css+"</style><title>Book request intake</title></head><body>"]
        if error:
            parts.append(f"<p style='color:red;'>{html.escape(error)}</p>")
        parts.append("<h1>Request a book / ebook / comic / manga / magazine</h1>")
        parts.append("<form method='post' action='/'><label>Title*:<input name='title' required></label>")
        parts.append("<label>Author:<input name='author'></label>")
        parts.append("<label>ISBN:<input name='isbn'></label>")
        parts.append("<label>Type:<select name='type'>")
        for t in ledger.MEDIA:
            parts.append(f"<option value='{t}'{' selected' if t=='ebook' else ''}>{t}</option>")
        parts.append("</select></label>")
        parts.append("<label>Language:<select name='language'>")
        for l, txt in [("de","German"),("en","English"),("other","Other")]:
            parts.append(f"<option value='{l}'{' selected' if l=='de' else ''}>{txt}</option>")
        parts.append("</select></label>")
        parts.append("<label>Note:<textarea name='note'></textarea></label>")
        parts.append("<button type='submit'>Submit</button></form>")
        parts.append("<h2>Your recent intake requests</h2>")
        if rows:
            parts.append("<table><tr><th>Title</th><th>Author</th><th>Type</th><th>Language</th><th>State</th><th>First&nbsp;TS</th></tr>")
            for r in rows:
                parts.append("<tr><td>"+html.escape(r.get('title') or '')+"</td><td>"+html.escape(r.get('author') or '')+"</td><td>"+html.escape(r.get('media') or '')+"</td><td>"+html.escape(r.get('language') or '')+"</td><td>"+html.escape(r.get('state') or '')+"</td><td>"+html.escape(r.get('first_ts') or '')+"</td></tr>")
            parts.append("</table>")
        else:
            parts.append("<p>No requests yet.</p>")
        parts.append("</body></html>")
        return "".join(parts)

    def do_PUT(self): self._reject(HTTPStatus.METHOD_NOT_ALLOWED, "Method Not Allowed")
    def do_DELETE(self): self._reject(HTTPStatus.METHOD_NOT_ALLOWED, "Method Not Allowed")
    def do_OPTIONS(self): self._reject(HTTPStatus.METHOD_NOT_ALLOWED, "Method Not Allowed")
    def log_message(self, *a): pass

def main() -> None:
    """Validate deployment settings before opening the HTTP listener."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, help="Path to ledger DB (overrides BOOK_REQUESTS_DB or APPS_ROOT)")
    p.add_argument("--bind", default=os.getenv("INTAKE_BIND"), help="Bind address (overrides INTAKE_BIND)")
    p.add_argument("--port", type=int, help="Listen port (overrides INTAKE_PORT)")
    args = p.parse_args()
    if not args.bind or not args.bind.strip():
        p.error("Set INTAKE_BIND or pass --bind to select a bind address.")
    if args.port is None:
        try:
            args.port = int(os.getenv("INTAKE_PORT", ""))
        except ValueError:
            p.error("Set INTAKE_PORT or pass --port to select a numeric port.")
    if not 0 <= args.port <= 65535:
        p.error("INTAKE_PORT or --port must be between 0 and 65535.")
    if not _trusted_proxies():
        p.error("Set INTAKE_TRUSTED_PROXIES to a comma-separated list of trusted proxy addresses.")
    if args.db is None:
        try:
            ledger.default_db_path()
        except RuntimeError as error:
            p.error(f"{error} Alternatively, pass --db.")
    else:
        os.environ["BOOK_REQUESTS_DB"] = str(args.db)
    s = ThreadingHTTPServer((args.bind, args.port), IntakeHandler)
    try:
        print(f"Serving on http://{args.bind}:{args.port}")
        s.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        s.server_close()

if __name__ == "__main__":
    main()
