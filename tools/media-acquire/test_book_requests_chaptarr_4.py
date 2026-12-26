"""Request handoff regression tests."""

import re


from book_requests_chaptarr_test_support import (
    API_KEY, EBOOK_ROOT, add_request, env, fake, hit, run, state_of, summary, term,
)


def test_added_mark_survives_non_transient_error_note(fake, env):
    """A permanent action error preserves the author creation mark needed to prune the lane."""
    key = "shelfmark:req:fixture-keep1"
    add_request(env, key, "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]})
    st.build_catalogue = False
    p, lines = run(st, env, "--apply")                                     # run 1: mark written
    assert p.returncode == 0, p.stdout + p.stderr
    aid = st.authors[0]["id"]
    note1 = state_of(env, key)["note"]
    assert re.fullmatch(rf"chaptarr author={aid} added; book pending catalogue media=ebook",
                        note1)

    # run 2: POST /book refused (400, non-transient) -> STAYS-REQUESTED, mark kept
    st.fail = {"POST /api/v1/book": 400}
    p, lines = run(st, env, "--apply", now="2026-10-12T11:00:00Z")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(l.startswith("STAYS-REQUESTED shelfmark:req:fixture-keep1:") for l in lines)
    assert summary(lines)["stayed"] == 1
    assert state_of(env, key)["note"] == note1          # error note did not overwrite the mark

    # run 3: the catalogue landed with the target + 3 foreign monitored rows -> prune happens
    del st.fail["POST /api/v1/book"]
    st.books.append({"id": 500, "foreignBookId": 1, "title": "Saffron Atlas", "authorId": aid,
                     "mediaType": "ebook", "monitored": True})
    for i, fbid in enumerate((2, 3, 4)):
        st.books.append({"id": 501 + i, "foreignBookId": fbid, "title": f"other{fbid}",
                         "authorId": aid, "mediaType": "ebook", "monitored": True})
    p, lines = run(st, env, "--apply", now="2026-10-12T12:00:00Z")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(l.startswith(f"UNMONITOR author={aid} n=3") for l in lines)
    assert state_of(env, key)["state"] == "in_chaptarr"


def test_execute_unexpected_decode_error_isolated_per_action(fake, env):
    """An invalid JSON response leaves the affected request pending and lets the next action run."""
    add_request(env, "shelfmark:req:fixture-iso1", "Saffron Atlas", "Ada Briar")
    add_request(env, "shelfmark:req:fixture-iso2", "Luma", "Mira Larch")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")],
               term("Luma", "Mira Larch"): [hit("Luma", "Mira Larch", 2, "fa2")]},
              authors=[{"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
                        "ebookRootFolderPath": EBOOK_ROOT}])
    st.raw_response["GET /api/v1/book?authorId=50"] = \
        (b"<html><body>502 Bad Gateway</body></html>", "text/html")
    p, lines = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(l.startswith("STAYS-REQUESTED shelfmark:req:fixture-iso1:") for l in lines)
    row = state_of(env, "shelfmark:req:fixture-iso1")
    assert row["state"] == "requested" and row["note"]
    assert state_of(env, "shelfmark:req:fixture-iso2")["state"] == "in_chaptarr"
    assert summary(lines)["applied"] == 1 and summary(lines)["stayed"] == 1


def test_added_mark_survives_no_source_when_lookup_ambiguous(fake, env):
    """An ambiguous lookup preserves the author creation mark needed to complete the handoff."""
    key = "shelfmark:req:fixture-amb1"
    add_request(env, key, "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]})
    st.build_catalogue = False
    p, lines = run(st, env, "--apply")  # run 1: mark written
    assert p.returncode == 0, p.stdout + p.stderr
    aid = st.authors[0]["id"]
    note1 = state_of(env, key)["note"]
    assert re.fullmatch(rf"chaptarr author={aid} added; book pending catalogue media=ebook", note1)

    # run 2: lookup returns ambiguous results -> NO-SOURCE, mark kept
    st.lookups[term("Saffron Atlas", "Ada Briar")] = [hit("Saffron Atlas", "Ada Briar", 1, "fa1"),
                                                 hit("Saffron Atlas", "Ada Briar", 2, "fa1")]
    p, lines = run(st, env, "--apply", now="2026-10-12T11:00:00Z")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(l.startswith("NO-SOURCE shelfmark:req:fixture-amb1:") for l in lines)
    assert summary(lines)["no_source"] == 0  # the skipped write is not counted
    assert state_of(env, key)["note"] == note1  # error note did not overwrite the mark
    assert state_of(env, key)["state"] != "no_source"

    # run 3: restore unique match and complete
    st.lookups[term("Saffron Atlas", "Ada Briar")] = [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]
    st.books.append({"id": 500, "foreignBookId": 1, "title": "Saffron Atlas", "authorId": aid,
                    "mediaType": "ebook", "monitored": True})
    for i, fbid in enumerate((2, 3, 4)):
        st.books.append({"id": 501 + i, "foreignBookId": fbid, "title": f"other{fbid}",
                        "authorId": aid, "mediaType": "ebook", "monitored": True})
    p, lines = run(st, env, "--apply", now="2026-10-12T12:00:00Z")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(l.startswith(f"UNMONITOR author={aid} n=3") for l in lines)
    assert state_of(env, key)["state"] == "in_chaptarr"


def test_added_mark_survives_park_after_max_retries(fake, env):
    """Retry exhaustion preserves the author creation mark and leaves the request unparked."""
    key = "shelfmark:req:fixture-park1"
    add_request(env, key, "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]})
    st.build_catalogue = False
    p, lines = run(st, env, "--apply")  # run 1: mark written
    assert p.returncode == 0, p.stdout + p.stderr
    aid = st.authors[0]["id"]
    note1 = state_of(env, key)["note"]
    assert re.fullmatch(rf"chaptarr author={aid} added; book pending catalogue media=ebook", note1)

    # run 2: lookup fails with max_retries=0 -> PARK, mark kept
    st.lookups[term("Saffron Atlas", "Ada Briar")] = [hit("Saffron Atlas", "Ada Briar", 1, "fa1"),
                                                 hit("Saffron Atlas", "Ada Briar", 2, "fa1")]
    p, lines = run(st, env, "--apply", "--max-retries", "0", now="2026-10-12T11:00:00Z")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(l.startswith("PARK shelfmark:req:fixture-park1:") for l in lines)
    assert summary(lines)["parked"] == 0  # the skipped write is not counted
    assert state_of(env, key)["note"] == note1  # error note did not overwrite the mark
    assert state_of(env, key)["state"] != "parked"

    # run 3: restore lookup and complete
    st.lookups[term("Saffron Atlas", "Ada Briar")] = [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]
    st.books.append({"id": 500, "foreignBookId": 1, "title": "Saffron Atlas", "authorId": aid,
                    "mediaType": "ebook", "monitored": True})
    for i, fbid in enumerate((2, 3, 4)):
        st.books.append({"id": 501 + i, "foreignBookId": fbid, "title": f"other{fbid}",
                        "authorId": aid, "mediaType": "ebook", "monitored": True})
    p, lines = run(st, env, "--apply", now="2026-10-12T12:00:00Z")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(l.startswith(f"UNMONITOR author={aid} n=3") for l in lines)
    assert state_of(env, key)["state"] == "in_chaptarr"


def test_ctx_line_redacts_api_key_in_profile_name(fake, env):
    """The context diagnostic redacts an API key embedded in a profile name."""
    add_request(env, "shelfmark:req:fixture-prof1", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]})
    st.qprofs = [{"id": 1, "name": f"Fixture E-Book {API_KEY}", "profileType": "ebook"}]
    p, lines = run(st, env)
    assert p.returncode == 0, p.stdout + p.stderr
    ctx_line = next(l for l in lines if l.startswith("CTX"))
    assert "<redacted>" in ctx_line
    assert API_KEY not in ctx_line
