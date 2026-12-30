[ChaptarrNG](../README.md) / [Guides](README.md) / Libraries and metadata

# Libraries and metadata

- [What is ChaptarrNG?](#what-is-chaptarrng)
- [Key Features](#key-features)
- [Metadata](#metadata)

## What is ChaptarrNG?

ChaptarrNG is Snapetech's maintained fork of [Chaptarr](https://github.com/Chaptarr/chaptarr), which is itself an independent Readarr-derived audiobook and eBook library manager. ChaptarrNG keeps that standalone library-management experience while maintaining the request and format APIs used by SeerrNG.

We forked Chaptarr so SeerrNG can rely on a book backend with explicit ebook/audiobook routing and durable handling for imports that Chaptarr queues while preparing author metadata. Maintaining the API contract here lets SeerrNG track a request through that asynchronous work without depending on upstream changes landing first. ChaptarrNG runs on its own and does not require SeerrNG.

The application continues to identify itself as `Chaptarr` through its Readarr-compatible API so SeerrNG can detect it. **ChaptarrNG** is the name of this maintained repository, its container image, and its Unraid template.

For local MCP access, see the [SnapeTech MCP integration guide](../docs/integrations/snapetech-mcp.md).

If you’re moving from BookshelfNG, start with the [migration guide](../docs/MIGRATE_FROM_BOOKSHELFNG.md) for backup, preview, and rollback instructions. Check the [retirement status](../docs/BOOKSHELFNG_RETIREMENT.md) before switching a production installation.

ChaptarrNG is independently maintained and is not affiliated with the Servarr team or the Readarr, Sonarr, Radarr, Lidarr, or Prowlarr projects.

The backend is built on .NET 11. Docker images include the ASP.NET Core
runtime, while source builds require the .NET 11 SDK.

### What makes this fork different

- **SeerrNG contract:** SeerrNG can use one ChaptarrNG instance for ebook and audiobook requests while preserving the selected format and provider identity.
- **Pending-import integration:** Chaptarr's current development branch also has pending author imports. ChaptarrNG exposes that asynchronous work through the SeerrNG capability contract and keeps retry/cancel behavior safe when multiple requests share an import.
- **Narration and edition choices for SeerrNG:** `GET /api/v1/book/{id}/editions/catalog` lists every known edition with narrators, solo or full-cast, abridged or unabridged, length, language, and library state, and `GET /api/v1/series/narrators/matrix` compares narrators across every volume of a series, including editions that are not monitored. The existing wanted-edition endpoint tracks a second performance alongside the first. Unstated details stay unknown. See the [SeerrNG integration guide](../docs/SEERRNG_INTEGRATION.md#narration-and-edition-choices).
- **Restricted service access:** ChaptarrNG `0.9.941` and later can use a SeerrNG-only API key for supported book requests, searches, library status, and pending imports without granting global administration or destructive access.
- **Standalone additions maintained here:** An optional built-in indexer and download client can search configured ebook sources, use API-key downloads, and optionally fall back to browser-assisted links. Full backup archives can use passphrase-based authenticated encryption; the direct Chaptarr project separately offers encryption for quick-start settings backups.
- **Safer list and file workflows:** Preview an import list's next sync, inspect durable per-list sync history, and review manual-import matching evidence. Book-file downloads are limited to configured roots; imports check destinations before writing, extract supported archives, and can merge or convert multipart audiobooks with progress and cancellation. New multi-part releases can remain as separate book files. See [multipart audiobook merging](../docs/AUDIOBOOK_M4B_MERGING.md) for the legacy settings and release limits.
- **Cross-format library views:** The Books index can show audiobooks and ebooks together, labels each record by format, and keeps monitoring actions scoped to that record. The **Formats** view groups records only when they share a recognized work-level provider ID; book details link formats by the same safe identity.
- **More metadata and library connections:** RanobeDB adds light-novel ebook metadata; Audible searches can use a selected marketplace. Metadata profiles can rank edition terms and choose preferred series. AudioBookShelf, Calibre, Grimmory, and BookLore BookDrop provide optional library connections; BookOrbit Book Dock is available in v0.9.1032; Emby/Jellyfin can refresh after an import.
- **Search and library maintenance:** Indexers can run optional recurring searches for missing monitored books. MyAnonaMouse health reports explain when stale account status blocks grabs. Operators can preview and backfill missing author root folders without moving files.
- **Operations and automation:** An optional MQTT gateway publishes library snapshots and lifecycle events, including Home Assistant discovery. A separate Prometheus listener exposes low-cardinality metrics. The full-library API supports paging, large library views use paged reads, and long author deletions run in the background.
- **Localization:** The interface and help text are offered in 37 language choices, including regional variants, with English fallback for untranslated strings. Most translations are machine drafts.
- **Fork-owned distribution:** ChaptarrNG publishes its own images and maintains an Unraid package. Its [fork feature guide](../docs/FORK_FEATURES.md) compares these additions with the parent project.

The [fork feature guide](../docs/FORK_FEATURES.md) covers the additions and their
limits. Dedicated guides explain [import-list preview and history](../docs/IMPORT_LIST_SYNC.md),
[media moves](../docs/MEDIA_MOVES.md), [author metadata refresh](../docs/AUTHOR_METADATA_REFRESH.md),
[external library connections](../docs/EXTERNAL_LIBRARY_INTEGRATIONS.md),
[MQTT and canonical events](../docs/MQTT_GATEWAY.md), and
[Prometheus metrics](../docs/PROMETHEUS_METRICS.md). The
[changelog](../CHANGELOG.md) records changes by released version.
The feature guide describes the current source checkout; some newer work may
not be included in the latest published image yet.

## Key Features

### Audiobooks
* **Narrator Aware** - Can help recognize and organize your books with narrator info
* **Format-scoped books and requests** - Track ebook and audiobook records
  separately while one ChaptarrNG instance serves both; SeerrNG can route
  each request to its matching format
* **Publisher Aware** - Special handling for dramatized audiobooks and multi-part releases
* **Audio Formats** - Handles M4B, MP3 chapters, and multi-file audiobooks
* **MP3 → M4B Conversion** - Convert new downloads or books already in the library into a single chaptered M4B, with chapter preservation or insertion if missing. Conversion shows progress and can be cancelled (powered by [m4b-tool](https://github.com/sandreas/m4b-tool))
* **Multipart Audiobooks** - Import numbered parts side by side with `{ReleasePart}` and `{ReleaseParts}` filename tokens, or optionally merge eligible downloads into one M4B after checking the final destination

### Organization
* **Dual Media Libraries** - You can have separate root folders for audiobooks and eBooks or choose to have your eBooks placed alongside your audiobooks
* **Format-specific author paths** - When enabled, the default-off setting initializes missing audiobook and ebook roots for new authors; explicit roots and existing authors or files remain unchanged
* **Matching** - Match audiobook and eBook files using tags, folders, and release metadata
* **Series Management** - Automatically organize books by series
* **Metadata Profiles** - Control allowed languages, rank preferred edition terms, and choose the series name used in filenames and generated metadata. Stronger match evidence remains authoritative.
* **Genre Filtering** - Exclude configured genres, such as comics or graphic novels, through metadata profiles
* **Flexible Renaming** - Customizable file naming with audiobook-specific tokens

### Integration & Automation
* **Standard *arr Integrations** - Works with the usual *arr-family download clients and indexer protocols
* **External Libraries** - Connect AudioBookShelf, Calibre Content Server, and Grimmory for supported refresh, import, metadata, cover, and edit-forwarding workflows; see the [integration guide](../docs/EXTERNAL_LIBRARY_INTEGRATIONS.md) for the direction and limits of each connection
* **BookLore and BookOrbit** - BookLore BookDrop is an optional external connection, not a ChaptarrNG dependency; BookOrbit Book Dock and scoped API-key support are available in `v0.9.1032`. See the [integration guide](../docs/BOOKLORE_INTEGRATION.md) for setup, file handling, and the explicit legacy-settings handoff.
* **Emby and Jellyfin** - Refresh the media-server library after a grabbed release is imported
* **MQTT and Webhooks** - Publish snapshots and canonical lifecycle events to MQTT, with optional Home Assistant discovery and opt-in canonical events for existing webhooks
* **Import Lists** - Preview the next sync and review durable per-list history before relying on automatic-add behavior

### Quality & Upgrades
* **Automatic Upgrades** - Replace lower quality versions automatically
* **Profile Flexibility** - Create custom quality profiles for different libraries

## Metadata

ChaptarrNG does not use Readarr's metadata-provider plugin protocol. It uses
Chaptarr's modular pipeline to resolve entities across metadata providers and
aggregate their data through automated refinement and consensus. The current
source checkout also includes optional Open Library, Google Books, Library of
Congress, Gutendex, Internet Archive, NDL, Europeana, and Apify catalogs, plus
per-field source preferences. These additions are not in public `v0.9.977`.
See the [supplemental metadata guide](../docs/SUPPLEMENTAL_METADATA.md) for
configuration and provider identity details.

For light-novel eBooks, ChaptarrNG can search RanobeDB explicitly and store its
work and release IDs alongside the normal eBook records. RanobeDB's public API
is currently v0 and is for non-commercial use; ChaptarrNG applies a conservative
local request throttle below the API's 60-per-minute guidance. ChaptarrNG links
results back to RanobeDB and does not import its descriptions or cover images,
which have separate licensing conditions. If several instances or other clients
share an IP address, keep their combined requests below the service limit.
See the [RanobeDB API documentation](https://ranobedb.org/api/docs/v0) and
[database licensing notes](https://ranobedb.org/about) before enabling this
source.

Audible search and ASIN lookups can use a configured marketplace for the US,
UK, France, Germany, Italy, Spain, Canada, Australia, India, Japan, or Brazil.
Results use that storefront's language headers and link back to the selected
marketplace.

[All guides](README.md) · [Back to ChaptarrNG](../README.md)
