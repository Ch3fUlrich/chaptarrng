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

## Wanted versions

Run `python3 tools/media-acquire/chaptarr_versions.py --book-id ID` with
`CHAPTARR_URL` set to the HTTP(S) base URL. Use `CHAPTARR_API` for the
API key or `--keys-file PATH` for a private UTF-8 JSON object containing
`CHAPTARR_API`. The named file takes precedence. `--url` overrides the
endpoint. Invalid or missing startup settings exit 2.

Supply `--apply` to create wanted rows, monitor them and submit searches
within the grab budget. `--no-search` creates the wanted rows only.
`--out PATH` writes a copy of the JSON summary during apply. Dry runs
report to stdout.

## Shelfmark handoff

Run `python3 tools/media-acquire/book_requests_chaptarr.py` with the same
Chaptarr endpoint and key settings as the wanted-versions CLI. Set
`BOOK_REQUESTS_DB` or `APPS_ROOT` to locate the ledger, or pass `--db PATH`.
The dry run reads an existing ledger and reports the plan. Either mode
exits 2 before contacting Chaptarr if the ledger is missing or unusable.
Use `--apply` to send Chaptarr mutations and record ledger events.
`--max-adds` defaults to 5.

Use `CHAPTARR_EBOOK_ROOT_FOLDER`, `CHAPTARR_EBOOK_QUALITY_PROFILE` and
`CHAPTARR_EBOOK_METADATA_PROFILE` to pin the path and profile names.
The corresponding `CHAPTARR_AUDIOBOOK_*` settings pin the audiobook lane.
Explicit lane options override these settings. With no pin, the API must
identify exactly one entry for the media lane. Profile IDs and the ID of
the tag for German, which must be labelled `de`, are taken from the API.

Stage `book_requests_chaptarr_actions.py` and `book_requests_ledger.py` beside
the handoff CLI along with the shared Chaptarr helpers. When reading an
active WAL-mode ledger, the SQLite read connection participates in normal
WAL coordination. Neither the database nor WAL frames are changed by
planning.

## Tests

Run `python3 -m pytest -q tools/media-acquire` from the repository root.
The existing media acquisition workflow runs the directory's tests on
`homelab/**` branch pushes.

## Shared Chaptarr helpers

Stage `chaptarr_core.py`, `chaptarr_api.py`, `chaptarr_lookup.py`,
`chaptarr_titles.py`, and `chaptarr_title_matching.py` together. The public
import is `chaptarr_core`.

Set `CHAPTARR_TITLE_ALIASES` to an optional private UTF-8 JSON file with an
`aliases` array. Each entry supplies a `row`, a `seed` title, and a
`catalogue` title or `foreignBookId`. An unset or missing file means no
aliases and is reported once to stderr per process for that setting.
A present, unreadable or malformed file raises `AliasTableError`.
The handoff validates the table before contacting Chaptarr and exits 2
if it is unusable. It uses the validated table for the entire run.
For a handoff entry, use the full ledger request key as `row` and the
requested title as `seed`. Grouped requests use the first ledger row for
catalogue matching.
Handoff catalogue matching still filters out a title that looks like an
omnibus, such as “Flußfarn und Zinngrund”, leaving a newly added author's
request pending if no other catalogue row matches.

## Configuration as code

Run `python3 tools/media-acquire/chaptarr_config.py diff --desired PATH`
to compare a private UTF-8 JSON object against Chaptarr. Set `CHAPTARR_URL`
or supply `--url`. Use `CHAPTARR_API` or pass `--keys-file PATH` for a
private JSON object containing `CHAPTARR_API` and any other referenced
credentials. The named file takes precedence. Use `@secret:KEY` references
in desired state. Keep deployment paths, profile names, and tag labels in
that file. The bundled `chaptarr_config.example.json` illustrates the
format with invented values.

`export --out PATH` writes an owner-only redacted snapshot. It may include
private paths and names, so keep it private. Redacted placeholders cannot
be applied. Diagnostics mask the Chaptarr and SAB API credentials and
any resolved `@secret:` references. `apply --desired PATH` previews. Add `--yes --backup PATH`
to make changes after the SAB category preflight and a redacted backup.
Writes create tags and metadata profiles before their dependents and leave
unmanaged objects alone. Chaptarr queues an initial rescan for new root
folders. Add `--rotate-secrets` after `diff` or `apply` to replace masked
secrets.

A pending diff exits 1. Invalid startup settings exit 2. A confirmed
apply that still has drift exits 2, and a failed write or failed verification
request exits 3. Planning, preflight, export, and backup failures exit 4.

Stage `chaptarr_config.py`, `chaptarr_config_state.py`,
`chaptarr_config_fields.py`, `chaptarr_config_plan.py`,
`chaptarr_config_write.py`, and `chaptarr_api.py` together.

## Audiobook author routing

Run `python3 tools/media-acquire/chaptarr_author_roots.py` with the same
Chaptarr endpoint and API key settings as the configuration tool. Supply
`--desired PATH` for the private shelf map. Its `rootfolder` list must
contain four audiobook shelves directly below `--shadow-root`. The
`audiobookTags` lists define the routing labels. Supply the local mount
path with `--shadow-dir` and the Chaptarr holding root with `--hold-root`.
The local path must be an existing directory before the tool contacts Chaptarr.
Pass `--excluded-root PATH` for each legacy media root whose files should
signal a hold and stay outside local shadow scans.

The default action is `diff`. Use `mixed-unmonitor-diff` to preview turning
off monitoring for authors with conflicting routes. `apply` and
`mixed-unmonitor-apply` preview unless given `--yes --backup PATH`. The
confirmed actions save an owner-only snapshot and verify each update.
File transfers also require `--allow-move` and a unique primary source.
Use `rollback --backup PATH` to preview restoring a snapshot, or add
`--yes` to restore it. Rollback uses the same path settings and desired
shelf map. A path rollback leaves transferred files at their destination
and reports that for both declared shelves and live child shelves other
than the holding root.

A pending diff exits 1. Missing or invalid startup settings exit 2. A
failed read-back exits 3. Planning or API errors exit 4. Stage
`chaptarr_author_roots.py`, `chaptarr_author_routes.py`, and
`chaptarr_author_root_writes.py` with the configuration tool and its
dependencies.

## Chaptarr seed import

Use `chaptarr_seed_import.py diff --seed FILE` to preview a UTF-8 TSV list of
ebook seeds. See [the sample list](chaptarr_seed.example.tsv) for the five
required columns and the optional ISBN. Lines starting with `#` and blank
lines are ignored. Only rows of type `ebook` with an `eb-` ID are eligible.

- Set `CHAPTARR_URL` (or pass `--url`). Set `CHAPTARR_API` in the environment
  or use `--keys-file` with a private JSON file containing that key.
- Set `CHAPTARR_AUTHOR_ALIASES` and `CHAPTARR_TITLE_ALIASES`, or supply
  `--author-aliases FILE` and `--title-aliases FILE`. Use `--no-aliases` to
  skip both. Author aliases are an `aliases` array of objects with `seed`
  and `chaptarr` names. Title aliases use the shared format above. Keep
  your alias files and seed list outside this checkout.
- Choose a live ebook lane with `--root-folder`, `--quality-profile`, and
  `--metadata-profile`. Each omitted choice must resolve unambiguously
  from the service's current configuration.
- Use `--limit` to bound the number of planned rows and `--skip-ids`
  to exclude specific IDs. `--author-batch N` groups rows by author.
  `--batch-index` selects a zero-based batch. Add `--author-lookup` to
  preview author-only additions for authors without a matched seed row.

A preview returns 1 when it has planned additions and 0 otherwise. Its last
stdout line is a JSON summary. `apply` without `--yes` also previews.

Use `apply --yes --backup FILE` to write the selected plan. The tool refuses
apply when an indexer has RSS or automatic search enabled. It writes the
backup before the first Chaptarr write, adds authors with search disabled,
and monitors only a resolved target book. A recoverable pending row prints
`SKIP <id> <reason>` and the run continues. Verification errors stop the run.

The default new-author ceiling is 1, or the batch size in batch mode.
`--max-new-authors` can set it explicitly. An over-limit preview warns.
Confirmed apply refuses the plan before any writes. Use `--max-catalogue-rows`
and `--max-total-catalogue-rows` to cap the new catalogue size of an author
and the entire run. Those caps are checked after the catalogue is read and
before the row is monitored.

Batch mode requires `--refuse-metadata-profile-word WORD` to reject metadata
profiles whose names contain the supplied text, regardless of case. Use
`--no-metadata-profile-refusal` to disable this check. If eligible German ebook
rows remain after local skip and resume filtering, pass `--language-tag-label LABEL`
with the exact live label or disable the guard with `--no-language-tag`.
With the tag guard enabled, use the book path so that new authors can receive
and verify the tag. These requirements apply to previews and confirmed runs.
Missing or blank required values exit 2 before any API request. Each opt-out
overrides its corresponding value and appears on the first output line.

Confirmed batches also require `--state FILE` and `--data-path DIR` (or
`CHAPTARR_DATA_PATH`). Provide `--metrics FILE` to append JSONL metrics and
`--db-file FILE` if the database is outside the data directory. Batches
guard free space, author catalogue size, and growth in the download queue
or grab history. A halted batch requires `--clear-halt` to resume. Choose a
metadata profile that imports the full ebook catalogue.

Confirmed apply returns 0 on success. Exit 2 indicates a settings or usage
error, 3 indicates a verification failure or batch halt, and 4 indicates a
tool, API, or fatal input error.

To roll back, keep the backup under a fresh filename for each apply. Reusing
`--backup` overwrites the previous record. Review the saved IDs before making
changes. Delete only the authors marked `authorCreated: true` using
`DELETE /api/v1/author/{authorId}?deleteFiles=false`. Leave existing authors in
place. For a recorded `bookId` on an existing author, send
`PUT /api/v1/book/monitor` with that ID in `bookIds` and `monitored: false`.
For a `VERIFY-FAILED` book on an existing author, check the row by hand even
when the backup has no `bookId` for it. A monitor request can succeed before
read-back fails, leaving the book monitored without a recorded ID. Restore its
previous monitoring state if the run changed it.

## Book duplicate recovery

Run `dedupe_books_by_content.py --root DIR --quarantine NAME --rules FILE
--min-bytes N` to preview. Supply an existing quarantine directory directly
inside the collection on the same filesystem. Apply creates a
`.dedupe-quarantine` marker there. The scan omits the selected quarantine,
all directories with this marker, configured exclusions, and symlinks. See [the sample rules](dedupe_books.example.json)
for both directory lists, the ordered language folder names, and the two
filename/parent-directory language patterns. Use an empty directory list when
its rule has no entries.

For identical books the keeper is ranked by language agreement, volume-range
width, canonical directory, and path length. Use `--apply` to move the other
copies to quarantine under their original relative paths. Apply requires Linux and a filesystem supporting atomic no-replace renames.
Each move compares the complete contents again and refuses collisions and
cross-device transfers. Hard links and aliases through a bind mount of the
keeper directory are reported as links and left in place. Apply runs against
the same collection take turns under an exclusive lock. Reports use
backslash escapes for filenames the output encoding cannot represent.
A failed move exits 1 and reports the affected path. Invalid settings exit 2.

## ABR audiobook series

The `abr_add_kids.py` routing exports are local. Use `--seed FILE --kids-regex`
or `--seed FILE --kids-authors` to print the corresponding expression. Use
`--kids-titles FILE` with an ABR additions log to print episode title rules.
The log may have either the original three columns or a separate subtitle in
column four. None of these modes needs a URL or API key.

The [sample seed](abr_kids_seed.example.tsv) shows the UTF-8 TSV columns.
Only `KIDS` rows participate. `--series TEXT` selects seed rows by substring.
Comma-separated flags include `weak` to exclude a series from the title
expression and `noauthor` to exclude an author from the author expression.
Every empty export emits a never-matching expression and names the mode on stderr.

To preview Audible acquisition, run `abr_add_kids.py --seed FILE --lang en
--library DIR --pages 12 --limit 8 --per-series 0 --default-per-series 20
--min-runtime 5`. Supply `ABR_URL` (or `--url`) and `ABR_API` (or
`--keys-file` pointing to a private JSON object containing `ABR_API`). The
bearer identifies the requesting account. Repeat `--library` for all local
shelves in the selected lane. The supported lanes are `de` and `en`.
`--region` can set the marketplace and, when supplied alone, selects the
legacy lane for that region. The default marketplaces are `de` and `us`
respectively.

Use `--apply` to submit requests. For an audit trail, use `--added-log FILE`
to append successful requests during apply. `--limit 0` means no run cap.
`--per-series 0` uses each row's episode cap and requires
`--default-per-series` for rows without one. `anyauthor` bypasses the English
author filter for that row. Missing or invalid settings exit 2 before ABR
is contacted. Search transport failures are retried. After a POST transport
failure the tool checks the request list before retrying. It reports an
unclear outcome if the check fails or an interrupted retry cannot be confirmed.

Use `--seed FILE --lang en --abr-log FILE` with the ABR connection settings
to preview rebuilding the episode log from existing ABR requests. Add
`--apply` to replace the named log, preserving its owner, group, and mode
if it already exists. This mode only reads ABR and needs no
local shelf paths or acquisition limits.

Keep `abr_kids_requests.py`, `abr_kids_routing.py`, `abr_kids_series.py`,
`book_audience.py` and the bridge modules beside the ABR CLI. The optional
legacy replay tests use `MEDIA_ACQUIRE_LEGACY_DIR` to locate operator-supplied
source files. They substitute synthetic settings and intercept HTTP requests
and legacy deletions in the test process.
