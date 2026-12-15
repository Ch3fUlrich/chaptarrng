---
category: fixed
audience: users
area: import
action: none
breaking: false
---
Edition matching ignores library and edit timestamps. Grouped manual import preserves saved tags if a file cannot be reread. Retry Match preserves file links saved by another task. [@robertlordhood](https://github.com/robertlordhood) contributed the [timestamp filter](https://github.com/Chaptarr/chaptarr/commit/a38c87a592e3a44e09708c554165981158d2dd3c), [tag preservation](https://github.com/Chaptarr/chaptarr/commit/03740d3e0b962c7e416da2c977ddb4703483a95e), and [retry write changes](https://github.com/Chaptarr/chaptarr/commit/a0ae2109520098eb09f06f8a4665766244de46ad) to upstream Chaptarr. ChaptarrNG independently adapted them.
