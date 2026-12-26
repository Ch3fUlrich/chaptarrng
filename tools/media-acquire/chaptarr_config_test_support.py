"""In-process Chaptarr and SAB HTTP fixtures used by configuration tests."""
import http.server
import json
from types import SimpleNamespace

import pytest

import chaptarr_config
from chaptarr_test_http import invoke, mount

class FakeChaptarrHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, status, payload):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = self.path.split("?")[0].replace("/api/v1/", "").strip("/")
        self.server.requests_log.append({
            "method": "GET",
            "path": path,
            "headers": dict(self.headers),
            "body": None,
        })
        if path in getattr(self.server, "fail_get_paths", set()):
            self._send_json(500, {"error": f"induced GET failure on {path}"})
            return
        if path in ("config/mediamanagement", "config/naming") or (
            path.startswith("config/") and path in self.server.state and path != "config/hardcover"
        ):
            self._send_json(200, self.server.state.get(path, {}))
            return
        if path == "config/hardcover":
            st = self.server.state.get(path, {"enabled": False, "hasToken": False})
            self._send_json(200, {"enabled": st["enabled"], "hasToken": st["hasToken"]})
            return
        if "/" in path:
            sec, sid = path.split("/", 1)
            items = self.server.state.get(sec, [])
            match = next((x for x in items if str(x.get("id")) == str(sid)), None)
            if match:
                self._send_json(200, match)
            else:
                self._send_json(404, {"error": "not found"})
            return
        self._send_json(200, self.server.state.get(path, []))

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        body = json.loads(raw) if raw.strip() else {}
        path = self.path.split("?")[0].replace("/api/v1/", "").strip("/")
        self.server.requests_log.append({
            "method": "POST",
            "path": path,
            "headers": dict(self.headers),
            "body": body,
        })
        self.server.before_write()
        fail_after = getattr(self.server, "fail_write_after", None)
        write_count = len([r for r in self.server.requests_log if r["method"] in ("PUT", "POST")])
        if fail_after is not None and write_count > fail_after:
            self._send_json(500, {"error": "synthetic write rejection"})
            return
        if path == "config/hardcover":
            if getattr(self.server, "reject_hardcover_token", False):
                self._send_json(400, {"error": "Invalid API token."})
                return
            if getattr(self.server, "hardcover_fail", None):
                status, payload = self.server.hardcover_fail
                self._send_json(status, payload)
                return
            self.server.hardcover_tokens.append(body.get("token"))
            self.server.state[path] = {"enabled": True, "hasToken": True}
            self._send_json(200, {"success": True})
            return
        sec = path
        items = self.server.state.setdefault(sec, [])
        if "id" not in body:
            max_id = max([x.get("id", 0) for x in items] or [0])
            body["id"] = max_id + 1
        items.append(body)
        self._send_json(201, body)

    def do_PUT(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        body = json.loads(raw) if raw.strip() else {}
        path = self.path.split("?")[0].replace("/api/v1/", "").strip("/")
        self.server.requests_log.append({
            "method": "PUT",
            "path": path,
            "headers": dict(self.headers),
            "body": body,
        })
        self.server.before_write()
        fail_after = getattr(self.server, "fail_write_after", None)
        write_count = len([r for r in self.server.requests_log if r["method"] in ("PUT", "POST")])
        if fail_after is not None and write_count > fail_after:
            self._send_json(500, {"error": "synthetic write rejection"})
            return
        if getattr(self.server, "induce_drift", False):
            self._send_json(200, body)
            return

        if path.startswith("config/"):
            parts = path.split("/")
            sec = f"{parts[0]}/{parts[1]}"
            self.server.state[sec] = body
            self._send_json(200, body)
            return

        sec, sid = path.split("/", 1)
        items = self.server.state.get(sec, [])
        for idx, it in enumerate(items):
            if str(it.get("id")) == str(sid):
                items[idx] = body
                self._send_json(200, body)
                return
        self._send_json(404, {"error": "not found"})

    def do_DELETE(self):
        path = self.path.split("?")[0].replace("/api/v1/", "").strip("/")
        self.server.requests_log.append({
            "method": "DELETE",
            "path": path,
            "headers": dict(self.headers),
            "body": None,
        })
        self._send_json(200, {"ok": True})


@pytest.fixture
def fake_chaptarr(monkeypatch):
    state = SimpleNamespace(
        state={"config/mediamanagement": {"id": 401, "renameBooks": True}, "config/naming": {"id": 401}},
        requests_log=[], hardcover_tokens=[], induce_drift=False, fail_get_paths=set(),
        fail_write_after=None, before_write=lambda: None,
    )
    class Handler(FakeChaptarrHandler):
        server = state
    return {"server": state, "url": mount(monkeypatch, Handler, "catalogue-fixture.example.invalid")}

def run_cli(*args, url=None):
    """Call the CLI through the argument parser with the test transport installed."""
    if url:
        args = (*args, "--url", url)
    return invoke(chaptarr_config.main, args)


@pytest.fixture
def fake_sab(monkeypatch):
    """Provide an isolated SAB category endpoint."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            server.calls.append(self.path)
            self.send_response(200)
            self.wfile.write(json.dumps({"config": {"categories": [
                {"name": name, "dir": name} for name in ("sample-spoken", "sample-reading")
            ]}}).encode())

    server = SimpleNamespace(calls=[], server_port=18001)
    mount(monkeypatch, Handler, f"127.0.0.1:{server.server_port}")
    return server


def sab_fields(server):
    """Build the public SAB settings for the test client."""
    return [{"name": key, "value": value} for key, value in {
        "host": "127.0.0.1", "port": server.server_port,
        "audiobookCategory": "sample-spoken", "ebookCategory": "sample-reading",
    }.items()]


def sab_categories():
    """Declare the expected SAB category directories."""
    return {name: {"dir": name} for name in ("sample-spoken", "sample-reading")}
