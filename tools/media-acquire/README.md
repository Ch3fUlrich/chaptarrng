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

## Audience classification

Keep `book_audience_rules.json` beside `book_audience.py`. The catalog contains
public series, titles, authors, and publishers. Use publisher series catalogs,
public library catalogs, and publisher audiobook listings to verify additions.
Generic audience and language signals are part of the classifier.

Python callers can pass the result of `load_rules(path)` to `is_kids` or
`de_category` to use a deployment catalog. The UTF-8 JSON file has three
arrays of case-insensitive regular-expression fragments, `german`, `english`,
and `german_seed`. Each replaces its bundled list. Seed fragments get an
alphanumeric boundary on both sides. A name that is also a common first
name can require a marker such as an episode number. Pass deployment
category names as `adult_category` and `kids_category` to `de_category`.
The bundled `german_seed` list is empty, so put your own seed rules in the
JSON file supplied with `--audience-rules PATH`.

## Chaptarr author tags

Run `python3 tools/media-acquire/chaptarr_author_tags.py diff` to preview
additions. Set `CHAPTARR_URL` to the final HTTP(S) base URL. Set `CHAPTARR_API` in the environment or pass
`--keys-file PATH` naming a
private UTF-8 JSON object containing that key. The named file takes
precedence. The client sends the key in the `X-Api-Key` header and refuses
HTTP redirects.

Use `--ledger PATH`, `BOOK_REQUESTS_DB`, or `APPS_ROOT` to locate the
read-only ledger, in that order. A configured ledger file that does not
exist is skipped. Use `--audience-rules PATH` to replace the bundled
lists and `--override PATH` for a JSON object with an `authors` map from
names to desired `de` and/or `kids` signals. An empty list clears both
signals for that author. Chaptarr must already have the `de`, `kids`,
and `kids-de` labels.

`apply` also previews by default. To write, use `apply --yes --backup PATH`.
The tagger saves the pre-change tags in an owner-only file before the first
update, adds missing audiobook tags, and verifies them with a read-back.

Exit status 0 means success or an empty diff. A pending diff exits 1.
Missing or invalid startup settings exit 2. Failed read-back verification
exits 3. Tag planning and other runtime errors exit 4. HTTP errors report
the status code, and unknown override labels identify the author and label.

## Tests

Run `python3 -m pytest -q tools/media-acquire` from the repository root.
The existing media acquisition workflow runs the directory's tests on
`homelab/**` branch pushes.
