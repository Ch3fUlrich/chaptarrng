---
category: fixed
audience: operators
area: metadata
action: none
breaking: false
---
Audiobookshelf `metadata.json` and OPF sidecars now carry one series number. A book listed under several positions, such as `7, 7, part 1, 7, part 2`, is written as `#7` instead of ending up in a series of its own. Existing `metadata.json` files that ChaptarrNG still tracks are corrected at the next author refresh; existing OPF files are left as they are.
