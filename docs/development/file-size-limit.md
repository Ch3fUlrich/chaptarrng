# Code file size limit

Our own commits may not make a code file longer than 400 lines. The check is
`scripts/check-file-size.py`; its header holds the full rules.

| Question | Answer |
|---|---|
| Fail | a code file longer than 400 lines at HEAD whose length our commits increased on balance (sum of lines after minus lines before) |
| Our commits | non-merge commits from the commit that added the script (or `--since REF`) up to HEAD that `upstream/main` does not contain |
| Pass | a long file that kept its length or shrank, a rename without growth, a deletion, a split into short files, `+5` followed by `-5` |
| Counts as new | a new file, a copy, a rename that rewrites most of the file (git shows delete plus add; that is wanted) |
| Not code | data, documents, lock files, `vendor/`, `third_party/`, `node_modules/`, minified and generated files, the database migration directories |
| Violation | a code file with a NUL byte: not readable as text |
| Merges | never count, so upstream making a file longer, deleting or renaming it cannot fail us. Known limits: lines added inside a merge commit itself are not seen, and when upstream renames a file we changed, our balance starts again at 0 under the new name |
| Exemption | `.filesize-allow`, one `path<TAB>reason` per line, reason required |
| Cannot decide | shallow clone, no upstream ref, adoption commit not found: exit 2 with the reason, never a pass |

Run it locally:

```bash
git fetch --no-tags https://github.com/snapetech-org/chaptarrng +refs/heads/main:refs/remotes/upstream/main
python3 scripts/check-file-size.py
python3 -m unittest scripts/test_check_file_size.py scripts/test_check_file_size_shapes.py
```

The workflow `.github/workflows/file-size-limit.yml` runs both on pushes to `homelab/**` and on pull requests into
`homelab/**`, `develop` and `main`. It runs the script of the checked-out branch, so a pull request that changes the
checker itself is a matter for the reader of that pull request.
