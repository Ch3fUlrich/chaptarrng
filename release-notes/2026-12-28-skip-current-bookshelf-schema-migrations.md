---
category: fixed
audience: operators
area: migration
action: none
breaking: false
---
BookshelfNG schema 158 no longer runs the source migration runner during preview and conversion. ChaptarrNG validates the current schema directly and runs the bundled source migrations only for older supported schemas.
