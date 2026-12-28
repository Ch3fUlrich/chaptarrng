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

Manual import uses the same shelf decision even when the operator selects the author, book, or edition. To choose a destination explicitly, enter an absolute folder inside a registered audiobook root in the manual import dialog. The manual import command accepts the same path in `destinationFolder`. The usual book and file naming applies inside that folder. Manual import keeps other versions by default. Replacement requires the explicit Replace Existing Files option.
