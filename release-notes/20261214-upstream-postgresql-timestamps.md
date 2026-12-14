---
category: fixed
audience: operators
area: postgresql
action: none
breaking: false
---
Preserve PostgreSQL timestamps across server time zones by upgrading existing app clock values as UTC. [@robertlordhood](https://github.com/robertlordhood) contributed the [timestamp migration](https://github.com/Chaptarr/chaptarr/pull/397) to upstream Chaptarr. ChaptarrNG independently adapted it as native migration 128.
