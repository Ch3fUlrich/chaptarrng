---
category: fixed
audience: operators
area: postgresql
action: none
breaking: false
---
Repair PostgreSQL ID counters at startup when they fall behind existing IDs in the active schema. [@robertlordhood](https://github.com/robertlordhood) contributed the [counter repair](https://github.com/Chaptarr/chaptarr/pull/397) to upstream Chaptarr. ChaptarrNG independently adapted it for native and migrated databases.
