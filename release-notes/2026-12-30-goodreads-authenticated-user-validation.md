---
category: fixed
audience: users, operators
area: import-lists
action: none
breaking: false
---
Goodreads bookshelf validation now uses the OAuth authenticated account ID for that account's own shelf, so an incomplete user profile response no longer blocks testing or saving the import list. A different configured Goodreads user still receives a profile validation check.
