"""Exercise the real ManualImport command with a synthetic Hardcover server and FFmpeg audio.
Run on Linux with a disposable work directory. Retains the test data and logs there.
"""

import argparse
import hashlib
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("app", type=Path, help="Linux Chaptarr executable")
parser.add_argument("work", type=Path, help="Existing private scratch directory")
parser.add_argument(
    "--upgrade",
    action="store_true",
    help="Import a replacement over an existing long filename",
)
parser.add_argument(
    "--retry-with",
    type=Path,
    help="Retry a failed first import with this fixed executable",
)
args = parser.parse_args()
if args.upgrade and args.retry_with:
    parser.error("choose either upgrade or retry")
if not __debug__:
    parser.error("assertions must be enabled")
task = args.work.resolve(strict=True)
app = args.app.resolve(strict=True)
data = Path(tempfile.mkdtemp(prefix="http-data-", dir=task))

for media in ("audio", "ebook"):
    (data / media).mkdir(exist_ok=True)
key = secrets.token_hex(16)
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
author = dict(
    id=42,
    name="Series Fixture Author",
    slug="series-fixture-author",
    bio="Synthetic test author",
)
works = {}
for i, pos in [(1, 1), (2, 2.5), (3, 3)]:
    title = f"Fixture Volume {i}"
    works[100 + i] = dict(
        id=100 + i,
        title=title,
        description=title,
        slug=f"fixture-volume-{i}",
        release_date="2020-01-01",
        contributions=[dict(contribution="author", author=author)],
        book_series=[dict(position=pos, series=dict(id=66, name="Fixture Saga"))],
        editions=[
            dict(
                id=100 * i + j,
                title=title,
                edition_format=fmt,
                reading_format_id=j,
                language=dict(code3="eng"),
                release_date="2020-01-01",
            )
            for j, fmt in [(2, "Audiobook"), (3, "Ebook")]
        ],
    )


class Provider(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        operation = request["operationName"]
        if operation == "GetAuthorEditions":
            result = dict(
                authors_by_pk=dict(
                    author, contributions=[dict(book=w) for w in works.values()]
                )
            )
        elif operation == "GetWork":
            result = dict(books_by_pk=works[request["variables"]["bookID"]])
        elif operation == "GetWorksByIds":
            result = dict(books=[works[i] for i in request["variables"]["ids"]])
        else:
            print("unexpected Hardcover operation", operation, flush=True)
            result = {}
        body = json.dumps(dict(data=result)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


provider = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
threading.Thread(target=provider.serve_forever, daemon=True).start()
(data / "config.xml").write_text(
    f"<Config><ApiKey>{key}</ApiKey><BindAddress>127.0.0.1</BindAddress><Port>{port}</Port><AuthenticationMethod>External</AuthenticationMethod><AuthenticationRequired>Enabled</AuthenticationRequired><LaunchBrowser>False</LaunchBrowser><AnalyticsEnabled>False</AnalyticsEnabled><UpdateAutomatically>False</UpdateAutomatically><LogLevel>debug</LogLevel></Config>"
)
env = dict(
    HOME=str(data),
    PATH=os.environ["PATH"],
    HARDCOVER_NATIVE="true",
    HARDCOVER="true",
    HARDCOVER_API_URL=f"http://127.0.0.1:{provider.server_port}",
    HARDCOVER_API_KEY="synthetic-test-token",
    METADATA_URL="http://127.0.0.1:1",
)
procs = []


def call(path, body=None):
    connection = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        connection.request(
            "GET" if body is None else "POST",
            path,
            body=None if body is None else json.dumps(body).encode(),
            headers={
                "X-Api-Key": key,
                "Content-Type": "application/json",
                "X-ChaptarrNG-Client": "native",
            },
        )
        with connection.getresponse() as response:
            if not 200 <= response.status < 300:
                raise RuntimeError(f"{path} returned HTTP {response.status}")
            return json.load(response)
    finally:
        connection.close()


def wait(check, seconds=65):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            x = check()
            if x:
                return x
        except (ConnectionError, TimeoutError):
            pass
        time.sleep(0.35)
    raise RuntimeError(f"timed out: {check.__name__}")


def start(label):
    with (data / f"app-{label}.log").open("w") as log:
        proc = subprocess.Popen(
            [str(app), f"-data={data}", "-nobrowser", "-nosingleinstancecheck"],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    procs.append(proc)
    print(
        "app", label, wait(lambda: call("/api/v1/system/status"))["version"], flush=True
    )
    return proc


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=40)


def configure_date(value):
    with sqlite3.connect(data / "chaptarr.db") as db:
        db.execute(
            "INSERT OR REPLACE INTO Config (Key,Value) VALUES ('filedate',?)", (value,)
        )


def rows():
    with sqlite3.connect(data / "chaptarr.db") as db:
        return db.execute("SELECT EditionId,Path FROM BookFiles").fetchall()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def track(folder, frequency):
    path = data / folder / ("a" * 236 + ".mp3")
    path.parent.mkdir()
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={frequency}:duration=12",
            "-metadata",
            "title=Fixture Volume 1",
            "-metadata",
            "artist=Series Fixture Author",
            str(path),
        ],
        check=True,
    )
    return path


def manual_import(source, revision):
    item = dict(
        path=str(source),
        authorId=author_id,
        bookId=book,
        editionId=edition,
        quality=dict(
            quality=dict(id=10, name="MP3"), revision=dict(version=revision, real=0)
        ),
    )
    command = call(
        "/api/v1/command",
        dict(
            name="ManualImport",
            files=[item],
            importMode="copy",
            replaceExistingFiles=True,
        ),
    )

    def completed():
        result = call(f"/api/v1/command/{command['id']}")
        return result if result["status"] in ("failed", "completed") else None

    result = wait(completed)
    print(result["status"], result.get("message"), flush=True)


try:
    proc = start("seed")
    qp = call("/api/v1/qualityprofile")
    mp = call("/api/v1/metadataprofile")
    print("fixture", data, flush=True)
    audio = next(p["id"] for p in qp if "audio" in p["name"].lower())
    ebook = next(p["id"] for p in qp if "ebook" in p["name"].lower().replace("-", ""))
    payload = dict(
        authorName=author["name"],
        foreignAuthorId="hc:42",
        addOptions=dict(monitor="none", searchForMissingBooks=False),
    )
    for fmt, quality, folder_type in [("audiobook", audio, 1), ("ebook", ebook, 2)]:
        path = str(data / ("audio" if fmt == "audiobook" else "ebook"))
        meta = next(p["id"] for p in mp if p["name"].lower() == fmt + " default")
        call(
            "/api/v1/rootfolder",
            dict(
                name=fmt,
                path=path,
                folderType=folder_type,
                **{
                    fmt: dict(
                        qualityProfileId=quality, metadataProfileId=meta, monitored=True
                    )
                },
            ),
        )
        payload.update(
            {
                fmt + "RootFolderPath": path,
                fmt + "QualityProfileId": quality,
                fmt + "MetadataProfileId": meta,
                fmt + "Monitored": True,
            }
        )
    print(
        "add author",
        call("/api/v1/author?queueIfUnavailable=false", payload).get("id"),
        flush=True,
    )
    wait(lambda: len(call("/api/v1/book")) == 6)
    author_id = call("/api/v1/author")[0]["id"]
    stop(proc)
    with sqlite3.connect(data / "chaptarr.db") as db:
        book, edition = db.execute(
            "SELECT b.Id,e.Id FROM Books b JOIN Editions e ON e.BookId=b.Id WHERE b.MediaType=0 AND b.HardcoverBookId='hc:101' ORDER BY e.Id LIMIT 1"
        ).fetchone()
    configure_date("None" if args.upgrade else "BookReleaseDate")
    source = track("downloads", 440)
    original = digest(source)
    print("Original SHA256", original, flush=True)
    proc = start("import")
    config = call("/api/v1/config/mediamanagement")
    assert config["copyUsingHardlinks"] and config["fileDate"] == (
        "none" if args.upgrade else "bookReleaseDate"
    )
    manual_import(source, 1)
    stop(proc)
    if args.retry_with:
        assert not rows()
        assert "PathTooLongException" in (data / "app-import.log").read_text()
        leftovers = list((data / "audio").rglob("*.mp3"))
        assert len(leftovers) == 1 and leftovers[0].samefile(source)
        app = args.retry_with.resolve(strict=True)
        proc = start("retry")
        manual_import(source, 1)
        stop(proc)
    assert len(rows()) == 1 and rows()[0][0] == edition, rows()
    dest = Path(rows()[0][1])
    assert dest.name == source.name and dest.is_relative_to(data / "audio")
    assert digest(dest) == original == digest(source)
    expected = original
    if args.upgrade:
        assert dest.samefile(source)
        configure_date("BookReleaseDate")
        newer = track("replacement", 520)
        expected = digest(newer)
        assert expected != original
        proc = start("upgrade")
        manual_import(newer, 2)
        stop(proc)
        assert digest(newer) == expected and not dest.samefile(newer)
    elif not args.retry_with:
        assert not dest.samefile(source)
    proc = start("restart")
    stop(proc)
    assert rows() == [(edition, str(dest))]
    assert digest(source) == original and digest(dest) == expected
    assert list((data / "audio").rglob("*.mp3")) == [dest]
    assert not list((data / "audio").rglob("*.chaptarr-*"))
    print("PASS after restart, one tracked file, SHA256", expected, flush=True)
finally:
    for proc in procs:
        stop(proc)
    provider.shutdown()
    provider.server_close()
