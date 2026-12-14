---
category: fixed
audience: users, operators
area: media-import
action: none
breaking: false
---
Book moves now rely on the actual filesystem operation instead of a temporary write check that could falsely reject an accessible library. Permission errors identify the source, destination, and effective Chaptarr user.
