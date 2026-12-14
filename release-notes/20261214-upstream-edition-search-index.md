---
category: fixed
audience: users, operators
area: edition-search
action: none
breaking: false
---
Edition search removes stale entries by row ID and skips reindexing when names are unchanged. [@robertlordhood](https://github.com/robertlordhood) contributed this upstream Chaptarr [fix](https://github.com/Chaptarr/chaptarr/commit/3c58476e); ChaptarrNG independently integrated it as native SQLite migration 127.
