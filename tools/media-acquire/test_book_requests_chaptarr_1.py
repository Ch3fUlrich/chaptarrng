"""Request handoff regression tests."""

import json
import re

import pytest

import chaptarr_core as seed
from book_requests_chaptarr_test_support import (
    API_KEY, AUDIO_ROOT, EBOOK_ROOT, add_request, calls, env, events_of, fake, hit,
    mutations, run, state_of, term,
)


def test_build_add_payload_default_is_unchanged_ebook():
    from book_requests_chaptarr import core as seed

    ctx = {"qualityProfileId": 5, "metadataProfileId": 7, "rootFolderPath": "/e"}
    p = seed.build_add_payload({"authorName": "A", "foreignAuthorId": "x", "audiobookTags": [1]},
                               ctx, None, "b1")
    assert p["ebookRootFolderPath"] == "/e" and p["addOptions"]["mediaType"] == "ebook"
    assert p["addOptions"]["searchForNewBook"] is False
    assert not [k for k in p if k.lower().startswith("audiobook")]


def test_build_add_payload_audiobook_has_no_ebook_keys():
    from book_requests_chaptarr import core as seed

    ctx = {"qualityProfileId": 2, "metadataProfileId": 1, "rootFolderPath": "/a"}
    p = seed.build_add_payload({"authorName": "A", "foreignAuthorId": "x", "ebookTags": [1],
                                "ebookRootFolderPath": "/e"}, ctx, 11, "b1",
                               media="audiobook", search_new=True)
    assert p["audiobookRootFolderPath"] == "/a"
    assert p["audiobookQualityProfileId"] == 2 and p["audiobookMetadataProfileId"] == 1
    assert p["audiobookMonitorExisting"] == 0 and p["audiobookMonitorFuture"] is False
    assert p["audiobookTags"] == [11]
    assert not [k for k in p if k.lower().startswith("ebook")]
    assert p["addOptions"] == {"monitor": "specificBook", "booksToMonitor": ["b1"],
                               "mediaType": "audiobook", "searchForNewBook": True,
                               "searchForMissingBooks": False}


def test_resolve_ctx_picks_root_per_media(fake):
    from book_requests_chaptarr import core as seed

    st = fake({})
    client = seed.Client(st.url, API_KEY)
    e, _, _ = seed.resolve_ctx(client, [], media="ebook")
    a, _, _ = seed.resolve_ctx(client, [], media="audiobook")
    assert e["rootFolderPath"] == EBOOK_ROOT and e["qualityProfileId"] == 1
    assert a["rootFolderPath"] == AUDIO_ROOT and a["qualityProfileId"] == 2


def test_exact_match_new_author_ebook_payload(fake, env):
    add_request(env, "shelfmark:req:fixture-1", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    p, lines = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    author_posts = [c for c in calls(st, "POST") if c[0] == "/api/v1/author"]
    assert len(author_posts) == 1
    path, body = author_posts[0]
    assert path == "/api/v1/author"
    assert body["ebookRootFolderPath"] == EBOOK_ROOT
    assert body["ebookQualityProfileId"] == 1 and body["ebookMetadataProfileId"] == 2
    assert body["monitored"] is False and body["ebookMonitorExisting"] == 0
    assert body["ebookMonitorFuture"] is False
    assert [k for k in body if k.lower().startswith("audiobook")] == []
    assert any(k.startswith("ebook") for k in body)
    # Chaptarr may ignore specificBook, so the author add must not start a search.
    assert body["addOptions"] == {"monitor": "specificBook", "booksToMonitor": ["1"],
                                  "mediaType": "ebook", "searchForNewBook": False,
                                  "searchForMissingBooks": False}
    row = state_of(env, "shelfmark:req:fixture-1")
    assert row["state"] == "in_chaptarr"
    assert re.fullmatch(r"chaptarr author=\d+ book=\S+ media=ebook", row["note"])


def test_new_author_audiobook_uses_audiobook_lane(fake, env):
    add_request(env, "shelfmark:req:fixture-2", "Saffron Atlas", "Ada Briar", media="audiobook")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    p, _ = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    author_posts = [c for c in calls(st, "POST") if c[0] == "/api/v1/author"]
    assert len(author_posts) == 1
    body = author_posts[0][1]
    assert body["audiobookRootFolderPath"] == AUDIO_ROOT
    assert body["addOptions"]["mediaType"] == "audiobook"
    assert [k for k in body if k.lower().startswith("ebook")] == []
    assert any(k.startswith("audiobook") for k in body)
    assert state_of(env, "shelfmark:req:fixture-2")["note"].endswith("media=audiobook")


def test_lane_guard_ebook_never_gets_audiobook_root(fake, env):
    add_request(env, "shelfmark:req:fixture-3", "Saffron Atlas", "Ada Briar", media="ebook")
    add_request(env, "shelfmark:req:fixture-4", "Luma", "Mira Larch", media="audiobook")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)],
               term("Luma", "Mira Larch"): [hit("Luma", "Mira Larch", 2)]})
    run(st, env, "--apply")
    by_author = {b["authorName"]: b for _, b in calls(st, "POST") if "authorName" in b}
    eb = by_author["Ada Briar"]
    assert eb["ebookRootFolderPath"] == EBOOK_ROOT
    assert AUDIO_ROOT not in json.dumps({k: v for k, v in eb.items() if k != "addOptions"})
    assert by_author["Mira Larch"]["audiobookRootFolderPath"] == AUDIO_ROOT
    assert EBOOK_ROOT not in json.dumps(by_author["Mira Larch"])


def test_ebook_root_missing_refuses_never_falls_back_to_audiobook(fake, env, monkeypatch):
    from book_requests_chaptarr import core as seed

    add_request(env, "shelfmark:req:fixture-5", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    client = seed.Client(st.url, API_KEY)
    with pytest.raises(seed.ToolError):
        seed.pick_ebook_item(client, "rootfolder", "rootfolder", "/nope")
    # only the audiobook root is an "audiobook" pick, not an "ebook" one
    got = seed.pick_ebook_item(client, "rootfolder", "rootfolder", media="audiobook")
    assert got["path"] == AUDIO_ROOT
    assert seed.pick_ebook_item(client, "rootfolder", "rootfolder", media="ebook")["path"] == EBOOK_ROOT


def test_existing_author_book_present_monitors_and_searches(fake, env):
    add_request(env, "shelfmark:req:fixture-6", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]},
              authors=[{"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
                        "ebookRootFolderPath": EBOOK_ROOT}],
              books=[{"id": 60, "foreignBookId": 1, "title": "Saffron Atlas", "authorId": 50,
                      "mediaType": "ebook", "monitored": False}])
    p, lines = run(st, env, "--apply")
    assert calls(st, "POST") == [("/api/v1/command", {"name": "BookSearch", "bookIds": [60]})]
    assert calls(st, "PUT") == [("/api/v1/book/monitor", {"bookIds": [60], "monitored": True})]
    assert state_of(env, "shelfmark:req:fixture-6")["note"] == "chaptarr author=50 book=60 media=ebook"
    assert any("book?authorId=50" in path for _, path, _ in st.log)


def test_existing_author_book_absent_posts_book_then_monitors(fake, env):
    add_request(env, "shelfmark:req:fixture-7", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]},
              authors=[{"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
                        "ebookRootFolderPath": EBOOK_ROOT}])
    run(st, env, "--apply")
    ops = [(m, p) for m, p, _ in st.log if m != "GET"]
    assert ops == [("POST", "/api/v1/book"), ("PUT", "/api/v1/book/monitor"),
                   ("POST", "/api/v1/command")]
    book = calls(st, "POST")[0][1]
    assert book["authorId"] == 50 and book["foreignBookId"] == 1
    assert book["mediaType"] == "ebook"
    assert state_of(env, "shelfmark:req:fixture-7")["state"] == "in_chaptarr"


def _two_lane_case(fake, env, key, media, books):
    add_request(env, key, "Saffron Atlas", "Ada Briar", media=media)
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]},
              authors=[{"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
                        "ebookRootFolderPath": EBOOK_ROOT, "audiobookRootFolderPath": AUDIO_ROOT}],
              books=books)
    p, _ = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    return st


def _lane_rows():
    return [{"id": 10, "foreignBookId": 1, "title": "Saffron Atlas", "authorId": 50,
             "mediaType": "ebook", "monitored": False},
            {"id": 11, "foreignBookId": 1, "title": "Saffron Atlas", "authorId": 50,
             "mediaType": "audiobook", "monitored": False}]


def test_audiobook_request_targets_only_audiobook_row(fake, env):
    st = _two_lane_case(fake, env, "shelfmark:req:fixture-60", "audiobook", _lane_rows())
    assert calls(st, "PUT") == [("/api/v1/book/monitor", {"bookIds": [11], "monitored": True})]
    assert calls(st, "POST") == [("/api/v1/command", {"name": "BookSearch", "bookIds": [11]})]


def test_ebook_request_targets_only_ebook_row(fake, env):
    st = _two_lane_case(fake, env, "shelfmark:req:fixture-61", "ebook", _lane_rows())
    assert calls(st, "PUT") == [("/api/v1/book/monitor", {"bookIds": [10], "monitored": True})]
    assert calls(st, "POST") == [("/api/v1/command", {"name": "BookSearch", "bookIds": [10]})]


def test_only_other_lane_row_posts_book_in_requested_lane(fake, env):
    st = _two_lane_case(fake, env, "shelfmark:req:fixture-62", "audiobook", _lane_rows()[:1])
    posts = calls(st, "POST")
    assert posts[0][0] == "/api/v1/book" and posts[0][1]["mediaType"] == "audiobook"
    assert all(10 not in b["bookIds"] for _, b in calls(st, "PUT"))
    assert all(10 not in b.get("bookIds", []) for _, b in posts)


def test_book_post_refused_refreshes_author_and_stays_requested(fake, env):
    add_request(env, "shelfmark:req:fixture-8", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]},
              authors=[{"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
                        "ebookRootFolderPath": EBOOK_ROOT}],
              fail={"POST /api/v1/book": 400})
    run(st, env, "--apply")
    assert calls(st, "POST")[-1] == ("/api/v1/command", {"name": "RefreshAuthor", "authorId": 50})
    row = state_of(env, "shelfmark:req:fixture-8")
    assert row["state"] == "requested"
    assert events_of(env, "shelfmark:req:fixture-8")[-1]["note"]


def _refresh_case(fake, env, key, fail, drop=()):
    add_request(env, key, "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]},
              authors=[{"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
                        "ebookRootFolderPath": EBOOK_ROOT}], fail=fail)
    st.drop |= set(drop)
    return run(st, env, "--apply")[0]


@pytest.mark.parametrize("fail,drop", [
    ({"POST /api/v1/book": 400, "POST /api/v1/command": 503}, ()),      # RefreshAuthor 5xx
    ({"POST /api/v1/book": 400}, ("POST /api/v1/command",))])           # connection reset
def test_refresh_author_failure_never_masks_book_post_error(fake, env, fail, drop):
    want = _refresh_case(fake, env, "shelfmark:req:fixture-plain", {"POST /api/v1/book": 400}).returncode
    p = _refresh_case(fake, env, "shelfmark:req:fixture-12", fail, drop)
    assert p.returncode == want
    assert state_of(env, "shelfmark:req:fixture-12")["state"] == "requested"
    assert "ERROR HTTP 400 POST /api/v1/book" in events_of(env, "shelfmark:req:fixture-12")[-1]["note"]


def test_ambiguous_and_no_match_record_no_source(fake, env):
    add_request(env, "shelfmark:req:fixture-9", "Saffron Atlas", "Ada Briar")
    add_request(env, "shelfmark:req:fixture-10", "Ghost Book", "Nobody")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1),
                                               hit("Saffron Atlas", "Ada Briar", 2)]})
    p, _ = run(st, env, "--apply")
    assert p.returncode == 0
    for k in ("shelfmark:req:fixture-9", "shelfmark:req:fixture-10"):
        r = state_of(env, k)
        assert r["state"] == "no_source" and r["note"]
    assert mutations(st) == []


def test_retry_and_park_clock(fake, env):
    add_request(env, "shelfmark:req:fixture-11", "Ghost Book", "Nobody")
    st = fake({})
    flags = ["--apply", "--retry-hours", "24", "--max-retries", "2"]
    run(st, env, *flags, now="2026-10-12T10:00:00Z")          # try 1 -> no_source
    n = len(events_of(env, "shelfmark:req:fixture-11"))
    run(st, env, *flags, now="2026-10-12T20:00:00Z")          # 10h later: not due
    assert len(events_of(env, "shelfmark:req:fixture-11")) == n
    run(st, env, *flags, now="2026-10-13T11:00:00Z")          # due -> try 2, still no_source
    assert state_of(env, "shelfmark:req:fixture-11")["state"] == "no_source"
    run(st, env, *flags, now="2026-10-14T12:00:00Z")          # try 3 > max_retries -> parked
    assert state_of(env, "shelfmark:req:fixture-11")["state"] == "parked"
    n = len(events_of(env, "shelfmark:req:fixture-11"))
    run(st, env, *flags, now="2026-11-20T12:00:00Z")          # parked is final
    assert len(events_of(env, "shelfmark:req:fixture-11")) == n


def test_retry_succeeds_when_match_appears(fake, env):
    add_request(env, "shelfmark:req:fixture-12", "Saffron Atlas", "Ada Briar")
    st = fake({})
    run(st, env, "--apply", now="2026-10-12T10:00:00Z")
    assert state_of(env, "shelfmark:req:fixture-12")["state"] == "no_source"
    st.lookups[term("Saffron Atlas", "Ada Briar")] = [hit("Saffron Atlas", "Ada Briar", 1)]
    run(st, env, "--apply", now="2026-10-13T11:00:00Z")
    assert state_of(env, "shelfmark:req:fixture-12")["state"] == "in_chaptarr"


def test_shelfmark_own_no_source_is_not_retried(fake, env):
    add_request(env, "shelfmark:req:fixture-13", "Saffron Atlas", "Ada Briar", state="no_source")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    run(st, env, "--apply", now="2027-01-01T00:00:00Z")
    assert mutations(st) == [] and state_of(env, "shelfmark:req:fixture-13")["state"] == "no_source"


def test_non_shelfmark_and_other_media_rows_ignored(fake, env):
    add_request(env, "abr:1", "Saffron Atlas", "Ada Briar")
    add_request(env, "shelfmark:req:fixture-14", "Saffron Atlas", "Ada Briar", media="comic")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    run(st, env, "--apply")
    assert mutations(st) == []


def test_duplicate_key_one_run_one_action_all_rows_recorded(fake, env):
    add_request(env, "shelfmark:req:fixture-15", "Saffron Atlas", "Ada Briar")
    add_request(env, "shelfmark:dl:abc", "saffron atlas", "Ada  Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)],
               term("saffron atlas", "Ada  Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    run(st, env, "--apply")
    assert len([1 for p, _ in calls(st, "POST") if p == "/api/v1/author"]) == 1
    for k in ("shelfmark:req:fixture-15", "shelfmark:dl:abc"):
        assert state_of(env, k)["state"] == "in_chaptarr"


def test_same_book_different_media_are_two_actions(fake, env):
    add_request(env, "shelfmark:req:fixture-16", "Saffron Atlas", "Ada Briar", media="ebook")
    add_request(env, "shelfmark:req:fixture-17", "Saffron Atlas", "Ada Briar", media="audiobook")
    # the author already owns both lanes (lane routing refuses an author on only the other media's root)
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]},
              authors=[{"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
                        "ebookRootFolderPath": EBOOK_ROOT, "audiobookRootFolderPath": AUDIO_ROOT}],
              books=[{"id": 60, "foreignBookId": 1, "title": "Saffron Atlas", "authorId": 50,
                      "mediaType": "ebook", "monitored": False},
                     {"id": 61, "foreignBookId": 1, "title": "Saffron Atlas", "authorId": 50,
                      "mediaType": "audiobook", "monitored": False}])
    run(st, env, "--apply", "--max-adds", "5")
    assert len([1 for p, b in calls(st, "POST") if p == "/api/v1/command"
                and b["name"] == "BookSearch"]) == 2
    for k in ("shelfmark:req:fixture-16", "shelfmark:req:fixture-17"):
        assert state_of(env, k)["state"] == "in_chaptarr"


def test_author_added_earlier_same_run_no_second_author_post(fake, env):
    add_request(env, "shelfmark:req:fixture-18", "Saffron Atlas", "Ada Briar")
    add_request(env, "shelfmark:req:fixture-19", "Saffron Atlas Sundial", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")],
               term("Saffron Atlas Sundial", "Ada Briar"): [hit("Saffron Atlas Sundial", "Ada Briar", 2, "fa1")]})
    run(st, env, "--apply")
    assert len([1 for p, _ in calls(st, "POST") if p == "/api/v1/author"]) == 1
    for k in ("shelfmark:req:fixture-18", "shelfmark:req:fixture-19"):
        assert state_of(env, k)["state"] == "in_chaptarr"


def test_crash_after_author_post_replay_does_not_repost(fake, env):
    add_request(env, "shelfmark:req:fixture-20", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]},
              fail={"PUT /api/v1/book/monitor": 500})
    run(st, env, "--apply")
    assert len([1 for p, _ in calls(st, "POST") if p == "/api/v1/author"]) == 1
    assert state_of(env, "shelfmark:req:fixture-20")["state"] == "requested"
    del st.fail["PUT /api/v1/book/monitor"]
    run(st, env, "--apply")
    assert len([1 for p, _ in calls(st, "POST") if p == "/api/v1/author"]) == 1
    assert state_of(env, "shelfmark:req:fixture-20")["state"] == "in_chaptarr"


def _three(fake, env):
    for i, (t, a) in enumerate([("Saffron Atlas", "Ada Briar"), ("Luma", "Mira Larch"),
                                ("Tidal Cipher", "Oren Ash")]):
        add_request(env, f"shelfmark:req:fixture-3{i}", t, a)
    return fake({term(t, a): [hit(t, a, n + 1)]
                 for n, (t, a) in enumerate([("Saffron Atlas", "Ada Briar"), ("Luma", "Mira Larch"),
                                             ("Tidal Cipher", "Oren Ash")])})


def test_max_adds_caps_mutations_in_apply(fake, env):
    st = _three(fake, env)
    p, lines = run(st, env, "--apply", "--max-adds", "2")
    done = [k for k in ("shelfmark:req:fixture-30", "shelfmark:req:fixture-31", "shelfmark:req:fixture-32")
            if state_of(env, k)["state"] == "in_chaptarr"]
    assert len(done) == 2
    assert len([1 for p_, _ in calls(st, "POST") if p_ == "/api/v1/author"]) == 2


def test_dry_run_prints_planned_cap_and_makes_no_mutation(fake, env):
    st = _three(fake, env)
    p, lines = run(st, env, "--max-adds", "2")
    assert "planned=3 cap=2 would_apply=2" in lines
    assert mutations(st) == []
    assert all(state_of(env, f"shelfmark:req:fixture-3{i}")["state"] == "requested" for i in range(3))
    assert all(len(events_of(env, f"shelfmark:req:fixture-3{i}")) == 1 for i in range(3))


def test_dry_run_prints_one_ctx_line_per_media(fake, env):
    add_request(env, "shelfmark:req:fixture-t1", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    p, lines = run(st, env)
    ctx = [l for l in lines if l.startswith("CTX media=")]
    assert len(ctx) == 1
    assert ctx[0].startswith("CTX media=ebook ")
    assert re.fullmatch(
        r"CTX media=ebook rootfolder=\S+ qualityprofile=.+ metadataprofile=.+", ctx[0])
    assert API_KEY not in ctx[0]
    assert "Id" not in ctx[0] and "http" not in ctx[0]
    add_request(env, "shelfmark:req:fixture-t2", "Saffron Atlas", "Ada Briar", media="audiobook")
    p, lines = run(st, env)
    ctx = [l for l in lines if l.startswith("CTX media=")]
    assert len(ctx) == 2
    ebook = [l for l in ctx if l.startswith("CTX media=ebook ")]
    audiobook = [l for l in ctx if l.startswith("CTX media=audiobook ")]
    assert len(ebook) == 1 and len(audiobook) == 1
    assert len(set(ctx)) == 2
    planned_idx = next(i for i, l in enumerate(lines) if l.startswith("planned="))
    assert lines.index(ebook[0]) < planned_idx
    assert lines.index(audiobook[0]) < planned_idx


def test_dry_run_default_cap_is_five(fake, env):
    st = _three(fake, env)
    _, lines = run(st, env)
    assert "planned=3 cap=5 would_apply=3" in lines
