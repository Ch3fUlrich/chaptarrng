# Audiobook shelf routing

Shelf roots are classified by their configured German and kids tags. An untagged shelf is English or adult for the corresponding dimension. A configured tag label that does not exist produces one warning per label and leaves routing undecided until the label is fixed.

Audience is decided in this order:

1. The configured kids tag on the author, a kids genre match, or a kids title or series match identifies a kids book. A pattern timeout leaves the audience unknown.
2. Files of the exact book on one configured shelf supply its audience. Files on multiple configured shelves leave routing undecided. A kids signal that disagrees with the existing shelf also leaves routing undecided.
3. An explicit Adult, Adult Fiction, or Erotica genre identifies an adult book.
4. If the author's tracked audiobooks all use configured shelves of one audience, that audience applies. Mixed or unclassified author files leave the audience unknown.
5. For an author without tracked audiobook files, the assigned audiobook root supplies the audience if it is a configured shelf. Otherwise the audience is unknown.

For a new adult novel without genre metadata, an author's established adult shelves or the assigned adult audiobook root supplies the evidence. Unknown audience holds the audiobook in Enforce mode. Log Only shows the decision without changing placement.

Language is checked independently. The indexer's release language, release and file names, and embedded language tags supply language evidence. Conflicting explicit languages, or an explicit language that disagrees with the matched edition, wanted version, or existing shelf, hold the audiobook. Edition and book metadata are used when the release and files supply no language.

Manual import uses the same shelf decision even when the operator selects the author, book, or edition. To choose a destination explicitly, enter an absolute folder inside a registered audiobook root in the manual import dialog. The manual import command accepts the same path in `destinationFolder`. The usual book and file naming applies inside that folder. Manual import keeps other versions by default. Replacement also requires the explicit Replace Existing Files option.

## Adding books to a write-enabled library

**Allow replacing and moving library files** defaults to Off. Administrators can read and save `allowReplacingAndMovingLibraryFiles` through `GET /api/v1/config/mediamanagement` and `PUT /api/v1/config/mediamanagement/1`.

With the setting Off, imports can add books. Replacement, relocation of a tracked file, author moves with files, tracked-file renames, and conversion of files already in the library are blocked. Audio and ebook tag writes, retag commands and Calibre metadata pushes are paused. Explicit deletion works as usual. A tracked row whose file is missing on a mounted, nonempty shelf does not block a new import or automatic grab. Automatic searches, RSS, and unattended indexer pushes skip releases when the library already has that media type for the book. An import that would need to create a separate copy through the replacement workflow stays held, even when the second edition, narrator or language has a free destination. That workflow changes the book ID, which a tracked download uses to verify completion and locate its parts on retry.

A new import commits each part as it is filed. Copies and hard links use the media management settings. A multipart move keeps the download sources until all parts succeed. A retry can recognize parts already committed from the same source. An occupied destination is never overwritten. A byte-identical untracked file can be registered in place. A copy is size-checked and flushed under a temporary name that scans ignore. Retrying the same destination removes a temporary copy left by an interrupted transfer. New imports create no replacement journal and do not depend on filesystem birth time. Existing replacement journals are held for review while the setting is Off.

**Leave On for disposable test libraries only.** On enables the previous replacement journal and file-moving behavior. An interruption during staging can leave files whose identities were never written to the journal. Recovery can also lose track of files across remounts when device identifiers change. Those gaps can leave a replacement unfinished or require manual identification of the original files.
