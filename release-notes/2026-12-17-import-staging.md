---
category: fixed
audience: users
area: media-import
action: none
breaking: false
---
Retry imports and upgrades that failed with a path-too-long error on a valid long filename. ChaptarrNG now shortens only the temporary filename when preparing a hardlink for metadata changes or backing up a file for replacement.
