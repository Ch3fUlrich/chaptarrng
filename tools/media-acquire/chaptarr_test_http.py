"""Exercise the API client with synthetic HTTP requests in an offline test."""
import io
import urllib.error
import urllib.request
from email.message import Message
from urllib.parse import urlsplit


def mount(monkeypatch, handler, host):
    """Dispatch requests to a test handler without opening a socket."""
    previous = urllib.request.urlopen

    def open_request(request, timeout=None):
        if isinstance(request, str):
            request = urllib.request.Request(request)
        target = urlsplit(request.full_url)
        if target.netloc != host:
            return previous(request, timeout=timeout)

        receiver = handler.__new__(handler)
        receiver.path = target.path + ("?" + target.query if target.query else "")
        receiver.headers = Message()
        data = request.data or b""
        for name, value in request.header_items():
            receiver.headers[name] = value
        receiver.headers["Content-Length"] = str(len(data))
        receiver.rfile, receiver.wfile = io.BytesIO(data), io.BytesIO()
        headers = Message()
        receiver.send_header = headers.__setitem__
        receiver.end_headers = lambda: None

        def send_response(status):
            receiver.status = status

        receiver.send_response = send_response
        getattr(receiver, "do_" + request.get_method())()
        body = io.BytesIO(receiver.wfile.getvalue())
        if receiver.status >= 400:
            raise urllib.error.HTTPError(request.full_url, receiver.status, "", headers, body)
        return body

    monkeypatch.setattr(urllib.request, "urlopen", open_request)
    return f"http://{host}"


def invoke(main, args):
    """Run the CLI argument parser and entry point and capture both streams."""
    from contextlib import redirect_stderr, redirect_stdout
    from types import SimpleNamespace

    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        try:
            code = main(args)
        except SystemExit as error:
            code = error.code
    return SimpleNamespace(returncode=code, stdout=stdout.getvalue(), stderr=stderr.getvalue())
