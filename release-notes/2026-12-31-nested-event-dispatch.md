---
category: fixed
audience: users, operators
area: imports
action: none
breaking: false
---
Manual imports no longer stall after all files have been linked when concurrent cover updates fill the event dispatch slots. Thanks to @MarlonSchultz for reporting the issue and providing an isolated reproduction.
