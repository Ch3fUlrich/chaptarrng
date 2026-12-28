# What Chaptarr needs before ChaptarrNG can disappear

**Last checked: December 28, 2026.**

ChaptarrNG is a fork of [Chaptarr](https://github.com/Chaptarr/chaptarr), a manager for ebooks and audiobooks. The fork
adds a connection for [SeerrNG](https://github.com/snapetech-org/seerrng), gives BookshelfNG users somewhere to go, and adds
integrations that Chaptarr doesn't have.

We offered the SeerrNG connection as [PR #114](https://github.com/Chaptarr/chaptarr/pull/114). It was open for ten weeks
and closed on November 9, 2026. It was far too large to review, which was our
mistake. The Chaptarr team fixed the underlying bug themselves and credited us.
Smaller changes are the way forward.

This is the short version. The [full feature list](FORK_FEATURES.md#cumulative-bookshelfng-and-chaptarrng-retirement-matrix)
has every item.

## How this was checked

We compared ChaptarrNG [`e73f98e`](https://github.com/snapetech-org/chaptarrng/commit/e73f98e8ec22) with Chaptarr's development
code at [`3934db3`](https://github.com/Chaptarr/chaptarr/commit/3934db377a53) (December 18, 2026), searching both for each
feature and comparing their API controllers. We also opened a ChaptarrNG data folder with
the official Chaptarr 0.9.1000 container. We did not import real books.

## The gates

| What a replacement must provide                                | Does Chaptarr have it?                                                                                                                                                                                                                                                                          |
| -------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **SeerrNG can connect,** with a key limited to requests.       | **No.** No SeerrNG support and no limited keys.                                                                                                                                                                                                                                                 |
| **Request a book and follow it.**                              | **Partly.** It has a pending-import engine, which a connection could use.                                                                                                                                                                                                                       |
| **BookshelfNG users can move over** and undo it.               | **No.** No BookshelfNG import.                                                                                                                                                                                                                                                                  |
| **Import-list preview and history.**                           | **No.** Not present.                                                                                                                                                                                                                                                                            |
| **Light novels from RanobeDB, and Audible stores by country.** | **No.** Neither is present.                                                                                                                                                                                                                                                                     |
| **Direct ebook downloads.**                                    | **No.** Not present.                                                                                                                                                                                                                                                                            |
| **Multi-part audiobooks keep their part numbers.**             | **No.** It merges M4B files but has no part-number naming.                                                                                                                                                                                                                                      |
| **BookLore, Grimmory, Emby, and Jellyfin.**                    | **No.** Audiobookshelf, Kavita, and Calibre are supported. These four are not.                                                                                                                                                                                                                  |
| **MQTT and Prometheus.**                                       | **No.** Neither is present.                                                                                                                                                                                                                                                                     |
| **Encrypted backups.**                                         | **No.** Not present.                                                                                                                                                                                                                                                                            |
| **OpenID Connect sign-in.**                                    | **Yes.** Supported.                                                                                                                                                                                                                                                                             |
| **Proxy and cross-site rules** you can set.                    | **No.** It accepts requests from any site, and we found no setting to limit which sites or proxies are trusted.                                                                                                                                                                                 |
| **Hardcover, Open Library, and narrator matching.**            | **Yes.** All present.                                                                                                                                                                                                                                                                           |
| **Install without Docker.**                                    | **No.** Its README says Docker is the only supported way to run it. ChaptarrNG has native archives.                                                                                                                                                                                             |
| **A way to move over.**                                        | **No.** **Don't try this yet.** Chaptarr 0.9.1000 starts on ChaptarrNG 0.9.1096's database and shows its tags, but reports missing columns, and its audiobook conversion jobs fail. Both apps used the same database version numbers for different changes, so Chaptarr skips updates it needs. |

### BookshelfNG

[BookshelfNG](https://github.com/snapetech-org/bookshelfng) has already ended and points its users here, so it has no
separate list. Most languages in the ChaptarrNG selector are now nearly complete.
Others lost ground in the move: Finnish was 89% translated in BookshelfNG and is
27% here.

## Languages

| December 28, 2026                 | Chaptarr                          | ChaptarrNG    |
| --------------------------------- | --------------------------------- | ------------- |
| English messages                  | 2,367                             | 4,180         |
| Languages besides English         | 44                                | 51            |
| Languages at least 90% translated | 0                                 | 33            |
| Next best                         | 46% (Finnish, Simplified Chinese) | 27% (Finnish) |
| Languages with nothing translated | 10                                | 9             |

ChaptarrNG has 33 language catalogs at 97% to 99%, covering every choice in its
language selector. The translations are machine-drafted and not reviewed by
native speakers. Outside those, Chaptarr is sometimes ahead: Catalan, for
example, is 45% translated in Chaptarr and 26% in ChaptarrNG.

A message counts as translated when it exists and differs from the English. Empty
language files are counted as having nothing translated.

## Keeping this page current

Check each gate against the parent's current code or release before changing its
answer, and update the date, revision, and language counts at the same time.
