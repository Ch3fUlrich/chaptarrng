# Illustrated publications (D-3454 option b)

Comics, manga and magazines remain Ebook books/editions/files. CBZ, CBR and
CB7 are container qualities, not media types or conversion targets. Filename
series/position evidence does not create authors or metadata records; operators
must supply matching catalog metadata before automatic identification/import.
Volumes (`v03`, `Vol. 12`, `Band 12`) and bare issue numbers become series
positions. A manga chapter is separate evidence, never a decimal volume number.

## Magazine completeness contract

One magazine is a series; one issue is a book. Use an operator-curated canonical
issue identifier: `YYYY-NNN` for numbered issues, or ISO `YYYY-MM-DD` for dated
issues. Keep the publication date on the book and the identifier in the series
dedicated IssueIdentifier/catalog title. Never compare dates as floating-point series numbers.
Identity is (series, issue identifier), so equal dates in different series do not
collide. Combined/special editions need explicit catalog entries and identifiers.

Complete means every explicitly expected, monitored issue through an operator
chosen cutoff has an accepted Ebook file. Gaps are expected identifiers minus
owned identifiers, per series, not inferred missing days between publication dates.
The parity fixture demonstrates this set comparison for two numbered series.
Cadence inference, publisher metadata feeds, automatic issue catalog creation,
archive extraction/tag writing, UI completeness dashboards and cutover are out of
scope. Names-only inventory parity does not establish full import parity.

## D-4157 validation and limits

The names-only 2026-11-06 handoff uses synthetic names in
`IllustratedSyntheticSampleFixture.cs`: 20 comics, 20 manga, 20 magazines.
The route selects type from an exact, case-insensitive comics/manga/magazines root leaf or subdirectory name; otherwise it uses the filename rule:
extensionless bundles select manga, PDFs magazines, and other supported text containers
comics. This is a names-only convention, not inferred genre or catalog identification.
Roots do not persist an illustrated type. The response contains `entries` and
`missingIssues`; repeated `expectedIssues=Series|Issue` query values supply the expected
set, compared with the returned entries when the inventory is complete.
`limit` defaults to 1000, accepts 1–10000, and the walk scans at most 10000 nodes.
Entries are ordered before applying the response limit. Missing-issue inference is
suppressed when the response limit, scan budget, or unreadable directories make the
inventory partial; an empty missing list in that case is not proof of completeness.
Registered roots are canonicalized through symlinks; nested symlinks and dot-directories
are skipped, and unreadable directories leave a partial listing.
The two-series test uses the synthetic Quills Beyond Copper and Lanterns Beyond Quartz paths
and production expected-minus-owned computation, including a deliberately missing issue.
No live host or NFS was contacted.

Entries that cannot supply individual issue identity:
- `47QX.ZUP_Lanternkeeper Velni Glass Moon Arc v01-03`: extensionless multi-volume bundle.
- `47QX.ZUP_Quelvo R. Zelvin Omnivaria Plorvex v01-05`: extensionless multi-volume bundle.
- `Copper Weavers Guild Sector 282 - Quorlune - QL-07liners-web.pdf`: album liner notes, not a magazine issue.
- `Copper Orchard - Velnor Quillian Zorveth {supplement to the July 2001 issue of Quartz And Vellum}.pdf`: supplement, not an independent magazine issue.
Other dated/title-only PDFs remain inventory entries requiring canonical catalog
metadata; no permissive filename pattern fabricates identities for them.

Migration 132, formerly fork migration 124, uses frozen definitions. Upstream
v0.9.1081 leaves quality IDs 5–7 and titles CBZ, CBR, and CB7 free in both its
registry and database seed. Existing definitions and references keep those IDs.
The history remapper preserves the original application record. When migration
132 runs, it rejects conflicting IDs or titles, preserves existing size settings,
skips malformed or null JSON, and adds missing profile entries disabled.
Its SQLite integration fixture covers grouped JSON, invalid quality values,
non-ebook profiles, unchanged complete profiles and custom settings.
Reserved-ID conflict tests cover IDs 5–7 and verify rollback of earlier inserts,
unchanged profiles and no migration version advancement. Numbered issue comparison
normalizes width on both sides while preserving zero and ISO date identifiers.
Filename identifiers accept exactly YYYY-NNN or a valid YYYY-MM-DD; only the
latter populates ReleaseDate. A year annotation alone is not a publication date.
Positive ordinary ebook/audiobook controls assert author and book fields, and
archive parsing accepts trailing bracketed tags without matching internal tokens.

Review finding rejected: MediaFileExtensions already derives TextExtensions and
IsSingleFileBookContainer from the extension map. A CBZ is one on-disk book
container (as is EPUB), not a claim that it contains only one image. Assertions retained.
Full import/catalog matching, cadence inference, and deployment remain out of scope.
