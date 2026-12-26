"""Request handoff regression tests."""

import re


from book_requests_chaptarr_test_support import (
    API_KEY, EBOOK_ROOT, add_request, calls, env, fake, hit, mutations, run, state_of,
    summary, term,
)


def test_lookup_value_error_handled_gracefully(fake, env):
    add_request(env, "shelfmark:req:fixture-c1", "BadJson Book", "Author One")
    add_request(env, "shelfmark:req:fixture-c2", "Good Book", "Author Two")
    st = fake({term("Good Book", "Author Two"): [hit("Good Book", "Author Two", 10)]})
    st.lookup_raw[term("BadJson Book", "Author One")] = b"NOT VALID JSON {"
    p, lines = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any("LOOKUP-ERROR shelfmark:req:fixture-c1:" in l for l in lines)
    assert state_of(env, "shelfmark:req:fixture-c1")["state"] == "requested"
    assert state_of(env, "shelfmark:req:fixture-c2")["state"] == "in_chaptarr"


def test_lookup_bad_status_line_handled_gracefully(fake, env):
    add_request(env, "shelfmark:req:fixture-c3", "CorruptHttp Book", "Author Three")
    add_request(env, "shelfmark:req:fixture-c4", "Good Book 2", "Author Four")
    st = fake({term("Good Book 2", "Author Four"): [hit("Good Book 2", "Author Four", 20)]})
    st.lookup_bad_http.add(term("CorruptHttp Book", "Author Three"))
    p, lines = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any("LOOKUP-ERROR shelfmark:req:fixture-c3:" in l for l in lines)
    assert state_of(env, "shelfmark:req:fixture-c3")["state"] == "requested"
    assert state_of(env, "shelfmark:req:fixture-c4")["state"] == "in_chaptarr"


def test_lookup_error_redacts_api_key_and_query(fake, env):
    add_request(env, "shelfmark:req:fixture-c5", "Error Book", "Author Five")
    st = fake({}, fail={"GET /api/v1/book/lookup": 500})
    st.fail_detail["GET /api/v1/book/lookup"] = \
        f"lookup exploded for ?term=Saffron Atlas&apikey={API_KEY} (key {API_KEY})"
    p, lines = run(st, env, "--apply")
    err_lines = [l for l in lines if l.startswith("LOOKUP-ERROR shelfmark:req:fixture-c5:")]
    assert len(err_lines) == 1
    err_msg = err_lines[0]
    assert API_KEY not in err_msg
    assert "?term=" not in err_msg


def test_lookup_error_redacts_bare_ampersand_key(fake, env):
    add_request(env, "shelfmark:req:fixture-c6", "Error Book", "Author Five")
    st = fake({}, fail={"GET /api/v1/book/lookup": 500})
    st.fail_detail["GET /api/v1/book/lookup"] = "boom &apikey=SEKRET999"
    p, lines = run(st, env, "--apply")
    err_lines = [l for l in lines if l.startswith("LOOKUP-ERROR shelfmark:req:fixture-c6:")]
    assert len(err_lines) == 1
    assert "SEKRET999" not in p.stdout + p.stderr


def test_e2e_handoff_with_metadata_profile_pin_and_apply(fake, env):
    add_request(env, "shelfmark:req:fixture-d1", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    st.mprofs = [
        {"id": 2, "name": "Fixture Books", "profileType": "ebook"},
        {"id": 99, "name": "Fixture Narrow", "profileType": "ebook"},
        {"id": 1, "name": "Fixture Audio Metadata", "profileType": "audiobook"},
    ]
    p, lines = run(st, env, "--apply", "--ebook-metadata-profile", "Fixture Books")
    assert p.returncode == 0, p.stdout + p.stderr
    row = state_of(env, "shelfmark:req:fixture-d1")
    assert row["state"] == "in_chaptarr"
    assert "chaptarr author=" in row["note"]
    assert any("IN-CHAPTARR" in l for l in lines)
    assert summary(lines)["applied"] == 1


def test_e2e_audiobook_handoff_with_audiobook_metadata_profile_pin(fake, env):
    add_request(env, "shelfmark:req:fixture-d2", "Saffron Atlas", "Ada Briar", media="audiobook")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    st.mprofs = [
        {"id": 2, "name": "Fixture Books", "profileType": "ebook"},
        {"id": 1, "name": "Fixture Audio Metadata", "profileType": "audiobook"},
        {"id": 98, "name": "Alternate Audio Metadata", "profileType": "audiobook"},
    ]
    p, lines = run(st, env, "--apply", "--audiobook-metadata-profile", "Fixture Audio Metadata")
    assert p.returncode == 0, p.stdout + p.stderr
    row = state_of(env, "shelfmark:req:fixture-d2")
    assert row["state"] == "in_chaptarr"
    assert "media=audiobook" in row["note"]
    author_posts = [c for c in calls(st, "POST") if c[0] == "/api/v1/author"]
    assert len(author_posts) == 1
    assert author_posts[0][1]["audiobookMetadataProfileId"] == 1


def test_handoff_created_author_unmonitors_other_lane_rows(fake, env):
    add_request(env, "shelfmark:req:fixture-e1", "Saffron Atlas", "Ada Briar")
    # the author's catalogue holds three ebooks; only Saffron Atlas (foreignBookId 1) was requested
    st = fake({
        term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")],
        term("Saffron Atlas Sundial", "Ada Briar"): [hit("Saffron Atlas Sundial", "Ada Briar", 2, "fa1")],
        term("Cartographers of Saffron Atlas", "Ada Briar"): [hit("Cartographers of Saffron Atlas", "Ada Briar", 3, "fa1")],
    })
    st.ignore_specific_book = True
    p, lines = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr

    author_req = [b for path, b in calls(st, "POST") if path == "/api/v1/author"]
    assert len(author_req) == 1
    assert author_req[0]["addOptions"]["searchForNewBook"] is False
    aid = st.authors[0]["id"]
    target = next(b for b in st.books if b["foreignBookId"] == 1 and b["authorId"] == aid)
    others = {b["id"] for b in st.books if b["authorId"] == aid and b["mediaType"] == "ebook"
              and b["id"] != target["id"]}
    assert len(others) == 2

    # only the target survives monitored
    assert {b["id"] for b in st.books if b.get("monitored")} == {target["id"]}
    unmon = [b for path, b in calls(st, "PUT")
             if path == "/api/v1/book/monitor" and b["monitored"] is False]
    assert len(unmon) == 1 and set(unmon[0]["bookIds"]) == others
    assert target["id"] not in unmon[0]["bookIds"]
    # BookSearch runs for the target only, never an unmonitored row
    searched = set()
    for path, b in calls(st, "POST"):
        if path == "/api/v1/command" and b.get("name") == "BookSearch":
            searched |= set(b["bookIds"])
    assert searched == {target["id"]}

    assert any(l.startswith(f"UNMONITOR author={aid} n=2") for l in lines)
    s = summary(lines)
    assert s["unmonitored"] == 2 and s["author_books"] == 3
    assert s["monitored_before"] == 3 and s["monitored_after"] == 1
    assert s["applied"] == 1


def test_preexisting_author_other_monitored_rows_never_unmonitored(fake, env):
    add_request(env, "shelfmark:req:fixture-e2", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]},
              authors=[{"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
                        "ebookRootFolderPath": EBOOK_ROOT}],
              books=[{"id": 60, "foreignBookId": 1, "title": "Saffron Atlas", "authorId": 50,
                      "mediaType": "ebook", "monitored": False},
                     {"id": 61, "foreignBookId": 2, "title": "Saffron Atlas Sundial", "authorId": 50,
                      "mediaType": "ebook", "monitored": True},
                     {"id": 62, "foreignBookId": 3, "title": "Crayon Compass", "authorId": 50,
                      "mediaType": "ebook", "monitored": True}])
    p, lines = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    # a pre-existing author (not hand-off-created) is never pruned
    assert [b for _, b in calls(st, "PUT") if b.get("monitored") is False] == []
    assert [path for path, _ in calls(st, "POST") if path == "/api/v1/author"] == []
    assert calls(st, "PUT") == [("/api/v1/book/monitor", {"bookIds": [60], "monitored": True})]
    assert not any(l.startswith("UNMONITOR") for l in lines)
    s = summary(lines)
    assert s["unmonitored"] == 0 and s["author_books"] == 0
    assert s["monitored_before"] == 0 and s["monitored_after"] == 0
    assert state_of(env, "shelfmark:req:fixture-e2")["state"] == "in_chaptarr"
    assert {61, 62} <= {b["id"] for b in st.books if b.get("monitored")}   # untouched


def test_pending_catalogue_completion_run_unmonitors_others(fake, env):
    add_request(env, "shelfmark:req:fixture-e3", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]})
    st.build_catalogue = False
    p, lines = run(st, env, "--apply")                                   # run 1: author created
    assert p.returncode == 0, p.stdout + p.stderr
    assert summary(lines)["pending"] == 1
    assert not any(l.startswith("UNMONITOR") for l in lines)
    aid = st.authors[0]["id"]
    assert re.fullmatch(rf"chaptarr author={aid} added; book pending catalogue media=ebook",
                        state_of(env, "shelfmark:req:fixture-e3")["note"])
    # run 2: the catalogue landed and Chaptarr monitored the WHOLE lane (specificBook ignored)
    # The foreign ID tier also requires a title that matches the work.
    for fbid, title in enumerate(("Saffron Atlas", "Cinder Thimble", "The Opal Viaduct"), 1):
        st.books.append({"id": 100 + fbid, "foreignBookId": fbid,
                         "title": title,
                         "authorId": aid, "mediaType": "ebook", "monitored": True})
    p, lines = run(st, env, "--apply", now="2026-10-12T11:00:00Z")
    assert p.returncode == 0, p.stdout + p.stderr
    assert {b["id"] for b in st.books if b.get("monitored")} == {101}     # only the target
    assert any(l.startswith(f"UNMONITOR author={aid} n=2") for l in lines)
    s = summary(lines)
    assert s["unmonitored"] == 2 and s["author_books"] == 3
    assert s["monitored_before"] == 3 and s["monitored_after"] == 1
    assert state_of(env, "shelfmark:req:fixture-e3")["state"] == "in_chaptarr"
    assert len([1 for path, _ in calls(st, "POST") if path == "/api/v1/author"]) == 1


def _seed_author_case(fake, env, key):
    """Pre-existing author, requested book absent; POST /book returns no id -> pending path."""
    add_request(env, key, "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]},
              authors=[{"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
                        "ebookRootFolderPath": EBOOK_ROOT}],
              books=[{"id": 70, "foreignBookId": 2, "title": "Saffron Atlas Sundial", "authorId": 50,
                      "mediaType": "ebook", "monitored": False},
                     {"id": 71, "foreignBookId": 3, "title": "Cartographers of Saffron Atlas", "authorId": 50,
                      "mediaType": "ebook", "monitored": False}])
    st.book_post_no_id = True
    return st


def test_preexisting_author_pending_note_not_marked_added(fake, env):
    """An accepted book add without an ID leaves a pre-existing author unmarked."""
    key = "shelfmark:req:fixture-v1"
    st = _seed_author_case(fake, env, key)
    p, lines = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    row = state_of(env, key)
    assert row["state"] == "requested" and summary(lines)["pending"] == 1
    assert "added;" not in row["note"]
    assert re.fullmatch(r"chaptarr author=50 book pending catalogue media=ebook", row["note"])
    # a following run finishes the request and never unmonitors anything of that author
    st.book_post_no_id = False
    st.books.append({"id": 72, "foreignBookId": 1, "title": "Saffron Atlas", "authorId": 50,
                     "mediaType": "ebook", "monitored": True})
    st.books.append({"id": 73, "foreignBookId": 9, "title": "Seed owned", "authorId": 50,
                     "mediaType": "ebook", "monitored": True})
    p, lines = run(st, env, "--apply", now="2026-10-12T11:00:00Z")
    assert p.returncode == 0, p.stdout + p.stderr
    assert not any(l.startswith("UNMONITOR") for l in lines)
    assert [b for _, b in calls(st, "PUT") if b.get("monitored") is False] == []
    assert {72, 73} <= {b["id"] for b in st.books if b.get("monitored")}
    assert state_of(env, key)["state"] == "in_chaptarr"


def test_pending_target_none_stats_are_zero(fake, env):
    """A pending target leaves all lane statistics at zero."""
    st = _seed_author_case(fake, env, "shelfmark:req:fixture-v2")
    p, lines = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    s = summary(lines)
    assert s["pending"] == 1 and s["applied"] == 0
    assert s["author_books"] == 0 and s["monitored_before"] == 0
    assert s["monitored_after"] == 0 and s["unmonitored"] == 0


def test_handoff_created_run_protects_ledger_recorded_books(fake, env):
    """Completing a pending handoff preserves monitoring for books already recorded in the ledger."""
    # the earlier request creates the author (catalogue still empty -> pending note on it)
    add_request(env, "shelfmark:req:fixture-v3", "Saffron Atlas Sundial", "Ada Briar",
                ts="2026-10-11T10:00:00Z")
    add_request(env, "shelfmark:req:fixture-v4", "Saffron Atlas", "Ada Briar")
    st = fake({
        term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")],
        term("Saffron Atlas Sundial", "Ada Briar"): [hit("Saffron Atlas Sundial", "Ada Briar", 2, "fa1")],
    })
    st.build_catalogue = False
    p, _ = run(st, env, "--apply", now="2026-10-12T10:00:00Z")
    assert p.returncode == 0, p.stdout + p.stderr
    aid = st.authors[0]["id"]
    row_pending = state_of(env, "shelfmark:req:fixture-v3")
    assert row_pending["state"] == "requested"
    assert re.fullmatch(rf"chaptarr author={aid} added; book pending catalogue media=ebook",
                        row_pending["note"])
    # the second request went through the existing-author branch: monitored + in_chaptarr
    row_rec = state_of(env, "shelfmark:req:fixture-v4")
    assert row_rec["state"] == "in_chaptarr"
    bid_rec = int(re.search(r"chaptarr author=%d book=(\d+)" % aid, row_rec["note"]).group(1))
    assert next(b for b in st.books if b["id"] == bid_rec)["monitored"]
    # later run for the pending request: its book landed (monitored), plus a foreign row
    st.books.append({"id": 300, "foreignBookId": 2, "title": "Saffron Atlas Sundial",
                     "authorId": aid, "mediaType": "ebook", "monitored": True})
    st.books.append({"id": 301, "foreignBookId": 9, "title": "Alien seed row",
                     "authorId": aid, "mediaType": "ebook", "monitored": True})
    p, lines = run(st, env, "--apply", now="2026-10-12T11:00:00Z")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(l.startswith(f"UNMONITOR author={aid} n=1") for l in lines)
    unmon = [b for path, b in calls(st, "PUT")
             if path == "/api/v1/book/monitor" and b["monitored"] is False]
    assert len(unmon) == 1 and unmon[0]["bookIds"] == [301]     # NOT the recorded book
    assert next(b for b in st.books if b["id"] == bid_rec)["monitored"]
    assert not next(b for b in st.books if b["id"] == 301)["monitored"]
    assert summary(lines)["unmonitored"] == 1
    assert state_of(env, "shelfmark:req:fixture-v3")["state"] == "in_chaptarr"


def test_tool_error_lines_printed_redacted(fake, env):
    """Startup error lines redact API keys and URL queries."""
    add_request(env, "shelfmark:req:fixture-v5", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    st.fail = {"GET /api/v1/rootfolder": 500}
    st.fail_detail = {"GET /api/v1/rootfolder":
                      f"details at /api/v1/rootfolder?apikey={API_KEY} token={API_KEY}"}
    p, lines = run(st, env, "--apply")
    out = p.stdout + p.stderr
    assert p.returncode == 4, out
    assert API_KEY not in out
    assert lines[-1].startswith("{") and lines[-2].startswith("REASON ToolError:")
    raw_line = lines[-3]
    assert raw_line.startswith("ERROR HTTP 500 GET /api/v1/rootfolder:")
    assert "?apikey=" not in raw_line and "token=<redacted>" in raw_line
    assert mutations(st) == []


def test_added_pending_mark_survives_second_pending_run(fake, env):
    """A second pending run preserves the author creation mark for the completion run."""
    key = "shelfmark:req:fixture-v5"
    add_request(env, key, "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]})
    st.build_catalogue = False
    p, lines = run(st, env, "--apply")                                   # run 1: author created
    assert p.returncode == 0, p.stdout + p.stderr
    aid = st.authors[0]["id"]
    assert summary(lines)["pending"] == 1
    note1 = state_of(env, key)["note"]
    assert re.fullmatch(rf"chaptarr author={aid} added; book pending catalogue media=ebook",
                        note1)

    # run 2: author known (created=False), POST /book still gets no id: pending again
    st.book_post_no_id = True
    p, lines = run(st, env, "--apply", now="2026-10-12T11:00:00Z")
    assert p.returncode == 0, p.stdout + p.stderr
    assert summary(lines)["pending"] == 1
    assert state_of(env, key)["note"] == note1              # the 'added;' mark survives

    # run 3: the catalogue landed; Chaptarr monitored the whole lane (specificBook ignored)
    st.book_post_no_id = False
    st.books.append({"id": 400, "foreignBookId": 1, "title": "Saffron Atlas", "authorId": aid,
                     "mediaType": "ebook", "monitored": True})
    for i, fbid in enumerate((2, 3, 4)):
        st.books.append({"id": 401 + i, "foreignBookId": fbid, "title": f"other{fbid}",
                         "authorId": aid, "mediaType": "ebook", "monitored": True})
    p, lines = run(st, env, "--apply", now="2026-10-12T12:00:00Z")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(l.startswith(f"UNMONITOR author={aid} n=3") for l in lines)
    assert {b["id"] for b in st.books if b.get("monitored")} == {400}   # only the target
    assert state_of(env, key)["state"] == "in_chaptarr"


def test_stays_requested_line_redacts_error_body_secrets(fake, env):
    """The per-request diagnostic redacts API keys and URL queries in server errors."""
    add_request(env, "shelfmark:req:fixture-sec1", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]},
              authors=[{"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
                        "ebookRootFolderPath": EBOOK_ROOT}],
              books=[{"id": 60, "foreignBookId": 1, "title": "Saffron Atlas", "authorId": 50,
                      "mediaType": "ebook", "monitored": False}],
              fail={"PUT /api/v1/book/monitor": 500})
    st.fail_detail["PUT /api/v1/book/monitor"] = \
        f"db crash ?apikey=SECRET123 retry with key {API_KEY}"
    p, lines = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(l.startswith("STAYS-REQUESTED shelfmark:req:fixture-sec1:") for l in lines)
    assert "SECRET123" not in p.stdout and API_KEY not in p.stdout


def test_warn_refresh_author_line_redacts_error_body_secrets(fake, env):
    """The refresh warning redacts API keys and URL queries in server errors."""
    add_request(env, "shelfmark:req:fixture-sec2", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]},
              authors=[{"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
                        "ebookRootFolderPath": EBOOK_ROOT}],
              fail={"POST /api/v1/book": 400, "POST /api/v1/command": 500})
    st.fail_detail["POST /api/v1/command"] = f"refresh refused ?apikey=SECRET456 {API_KEY}"
    p, lines = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(l.startswith("WARN RefreshAuthor 50 failed:") for l in lines)
    assert "SECRET456" not in p.stdout and API_KEY not in p.stdout
