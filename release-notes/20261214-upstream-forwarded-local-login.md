---
category: security
audience: operators
area: authentication
action: none
breaking: false
---
Check the full forwarded address chain before allowing the local login exemption. [@robertlordhood](https://github.com/robertlordhood) contributed the [forwarded address check](https://github.com/Chaptarr/chaptarr/commit/c93697ef54de52d228526a9b9efef40567cffdaf) to upstream Chaptarr. ChaptarrNG independently integrated it with its trusted proxy settings.
