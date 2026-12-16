---
category: added
audience: users
area: books
action: none
breaking: false
---
On a series page, mark omnibus coverage, skip side stories, set local reading order and copy confirmed gaps to SeerrNG. Your reading progress stays in this browser.

With Python 3.11+, defusedxml, FFmpeg and FFprobe installed, run these commands from a source checkout. Use trusted books only. The combined EPUB retains original content, including scripts.

* `python3 scripts/listening.py audit part*.m4b` checks the supplied order, chapter timeline, full decode, long silences and repeated parts. Review possible defects at the reported times.
* `python3 scripts/listening.py audition --out samples --series 'My series' --start 60 one.m4b two.m4b` creates a local page with shuffled, loudness-normalized samples. Open samples/index.html, choose and reveal. Keep the samples private.
* `python3 scripts/listening.py pair book.epub narration.m4b` previews chapter matches. After verifying the language, translation and complete text, append `--confirmed-language-translation-and-unabridged --out combined.epub`. This writes chapter-level EPUB 3 overlays for matching distinct spine documents and AAC chapters. The tool leaves the original files alone.
