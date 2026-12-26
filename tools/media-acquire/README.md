# Media acquisition tools

Run the scripts with Python 3.10 or later. Keep the bridge, Shelfmark reader,
intake service, and ledger module in the same directory.

## Bridge

Run `python3 tools/media-acquire/book_requests_bridge.py`. Set `ABR_URL` to
the HTTP(S) base URL. Supply the bearer key in `ABR_API` or use
`--keys-file PATH` with a private UTF-8 JSON object containing `ABR_API`. The
named file takes precedence. The bridge sends the key in the authorization
header.

Supply the ledger path with `--db PATH` or `BOOK_REQUESTS_DB`. As a fallback,
`APPS_ROOT` selects `book-requests/ledger.db` within that directory.
Set `SHELFMARK_DB` or pass `--shelfmark-db PATH` for the read-only Shelfmark
database. Use `--no-shelfmark` for ABR-only sync. A configured Shelfmark
file that is absent produces a skip message while ABR sync continues.

Use `--dry-run` to compare the JSON summary without appending events. Exit
status 2 indicates missing or invalid startup settings. An unreadable or
malformed keys file or a failed ABR request exits 1. The empty ABR safeguard
exits 3.

## Intake

Run `python3 tools/media-acquire/book_requests_intake.py`. Set the listen
address and port through `INTAKE_BIND` and `INTAKE_PORT`, or use `--bind`
and `--port`. Set `INTAKE_TRUSTED_PROXIES` to the comma-separated source
addresses of the authenticating reverse proxies. Configure those proxies to
set the `Remote-User` header from the authenticated identity. The intake uses
the same ledger path settings as the bridge and exits 2 for missing startup
settings or an invalid port.

## Tests

Run `python3 -m pytest -q tools/media-acquire` from the repository root.
The existing media acquisition workflow runs the directory's tests on
`homelab/**` branch pushes.
