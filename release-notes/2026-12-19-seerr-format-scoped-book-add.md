---
category: fixed
audience: users, operators
area: seerrng
action: none
breaking: false
---
Book requests now stay in the ebook or audiobook catalog selected by the SeerrNG/Readarr format route, even when a request includes a conflicting `mediaType` query or body value. This prevents ebook approvals from creating audiobook entries and sending them to audiobook download clients. [Issue #308](https://github.com/snapetech-org/chaptarrng/issues/308).
