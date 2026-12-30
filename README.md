<div align="center">

<img src="Logo/chaptarr.png" width="160" alt="ChaptarrNG logo">

# ChaptarrNG

A Snapetech-maintained Chaptarr fork for audiobook and eBook libraries.

[![License](https://img.shields.io/github/license/snapetech-org/chaptarrng)](https://github.com/snapetech-org/chaptarrng/blob/main/LICENSE)
[![.NET 11](https://img.shields.io/badge/.NET-11-512BD4?logo=dotnet&logoColor=white)](https://dotnet.microsoft.com/en-us/platform/support/policy)
[![Discord](https://img.shields.io/badge/Discord-join-5865F2?logo=discord&logoColor=white)](https://discord.gg/5PyXBfvS6T)

</div>

Support ChaptarrNG development on [Ko-fi](https://ko-fi.com/snapetech).

> **ChaptarrNG is beta software.** It is under active development, and breaking changes are possible. Keep regular backups and avoid pointing it at a library you cannot afford to lose.

[Get started](guides/installation-and-migration.md#getting-started) · [Move from BookshelfNG](docs/MIGRATE_FROM_BOOKSHELFNG.md) · [Documentation](docs/README.md) · [Releases](https://github.com/snapetech-org/chaptarrng/releases) · [Security](guides/installation-and-migration.md#security) · [All guides](guides/README.md)

## One library, two formats

Follow an author, choose an ebook or audiobook edition and track the import into the correct library. ChaptarrNG builds on [Chaptarr](https://github.com/Chaptarr/chaptarr) and its Readarr roots. It runs independently. Its [SeerrNG integration](docs/SEERRNG_INTEGRATION.md) adds format-specific requests and tracks work that waits for author metadata.

<a href="docs/readme/authors.webp"><img src="docs/readme/authors.webp" width="100%" alt="ChaptarrNG authors with ebook and audiobook profiles, book counts and disk usage" /></a>

| Starting point | Read first |
| --- | --- |
| New installation | [Docker](guides/installation-and-migration.md#docker) · [Unraid](guides/installation-and-migration.md#unraid-community-applications) · [Release files](https://github.com/snapetech-org/chaptarrng/releases) · [Build from source](guides/development-and-reporting.md#building-from-source) |
| Existing BookshelfNG server | [Migration and rollback](docs/MIGRATE_FROM_BOOKSHELFNG.md) · [Encrypted backups](docs/BOOKSHELFNG_ENCRYPTED_BACKUPS.md) · [PostgreSQL limits](docs/BOOKSHELFNG_POSTGRESQL_MIGRATION.md) |
| Existing Chaptarr server | [Upstream restore](guides/installation-and-migration.md#restore-an-upstream-chaptarr-library) · [Backup encryption](guides/installation-and-migration.md#full-backup-encryption) |
| Shared server | [HTTP security](docs/HTTP_SECURITY.md) · [OIDC setup](docs/oidc-authentication.md) · [Privacy](guides/installation-and-migration.md#privacy) |

## First import

1. Create separate test folders for downloads and finished books. Confirm that the service can see the same paths as the download client.
2. Choose the [metadata source](guides/libraries-and-metadata.md#metadata), add one author and compare the returned titles, languages and editions.
3. Import one test book. Check its destination and format. If it remains unmatched, use [unmapped files](docs/UNMAPPED_FILES.md) before changing the library layout.
4. Try a matching audiobook, then confirm both versions remain visible. Review automatic upgrades and import lists before letting the service monitor a larger collection.

## Make changes deliberately

| Task | Guide |
| --- | --- |
| Combine audiobook parts | [M4B merging](docs/AUDIOBOOK_M4B_MERGING.md) and [listening](docs/listening.md) |
| Repair an author or edition | [Author refresh](docs/AUTHOR_METADATA_REFRESH.md) and [additional metadata](docs/SUPPLEMENTAL_METADATA.md) |
| Reorganize files | [Preview media moves](docs/MEDIA_MOVES.md) and [import lists](docs/IMPORT_LIST_SYNC.md) |
| Connect a library frontend | [BookLore](docs/BOOKLORE_INTEGRATION.md) and [other integrations](docs/EXTERNAL_LIBRARY_INTEGRATIONS.md) |

## Project status and help

Check the [fork feature guide](docs/FORK_FEATURES.md) and [release notes](https://github.com/snapetech-org/chaptarrng/releases) for the version you run. When migrating, keep the old service stopped while the new one writes data. Review the preview and retain a tested rollback copy until counts, paths and provider settings match.

See [reporting issues](docs/REPORTING_ISSUES.md) for diagnostic details. Remove credentials and personal library paths. [Optional diagnostics](docs/OPTIONAL_DIAGNOSTICS.md) and [metrics](docs/PROMETHEUS_METRICS.md) have separate setup instructions. [Acknowledgments](guides/development-and-reporting.md#acknowledgments) · [AI development disclosure](guides/development-and-reporting.md#ai-development-disclosure)

## Guides

<a id="api-and-browser-assisted-grabs"></a><a id="configure-the-indexer"></a><a id="direct-download-sources"></a><a id="docker"></a><a id="ebook-only-limitation"></a><a id="full-backup-encryption"></a><a id="getting-started"></a><a id="memory-limits-for-large-libraries"></a><a id="ordering-probing-and-fallback"></a><a id="postgresql-optional"></a><a id="privacy"></a><a id="restore-an-upstream-chaptarr-library"></a><a id="security"></a><a id="security-and-operational-requirements"></a><a id="staging-restart-and-cleanup"></a><a id="unraid-community-applications"></a>

**[Installation and migration](guides/installation-and-migration.md)**

<a id="audiobooks"></a><a id="integration--automation"></a><a id="key-features"></a><a id="metadata"></a><a id="organization"></a><a id="quality--upgrades"></a><a id="what-is-chaptarrng"></a><a id="what-makes-this-fork-different"></a>

**[Libraries and metadata](guides/libraries-and-metadata.md)**

<a id="acknowledgments"></a><a id="ai-development-disclosure"></a><a id="bug-reports--features"></a><a id="building-from-source"></a><a id="contributing"></a><a id="disclaimer"></a><a id="documentation"></a><a id="license"></a><a id="security-scanning"></a>

**[Development and reporting](guides/development-and-reporting.md)**

[Documentation index](docs/README.md) · [Changelog](CHANGELOG.md) · [Report a security issue](SECURITY.md) · [Contribute](CONTRIBUTING.md) · [Attribution](UPSTREAM_ATTRIBUTION.md) · [License](LICENSE) · [Issues](https://github.com/snapetech-org/chaptarrng/issues)
