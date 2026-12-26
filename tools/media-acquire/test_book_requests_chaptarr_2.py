"""Request handoff regression tests."""

import re
import subprocess
import sys

import pytest

import book_requests_ledger as ledger
import chaptarr_core as seed
from book_requests_chaptarr_test_support import (
    API_KEY, AUDIO_ROOT, EBOOK_ROOT, QPROFS, ROOTS, SCRIPT, add_request, calls, env,
    events_of, fake, hit, mutations, run, state_of, summary, term,
)


def test_chaptarr_5xx_stays_requested(fake, env):
    add_request(env, "shelfmark:req:fixture-40", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]},
              fail={"POST /api/v1/author": 503})
    p, _ = run(st, env, "--apply")
    assert p.returncode == 0
    assert state_of(env, "shelfmark:req:fixture-40")["state"] == "requested"
    assert len(events_of(env, "shelfmark:req:fixture-40")) == 1


def test_connection_failure_stays_requested_untouched(fake, env):
    add_request(env, "shelfmark:req:fixture-43", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    st.drop.add("POST /api/v1/author")
    p, _ = run(st, env, "--apply")
    assert p.returncode == 0
    assert state_of(env, "shelfmark:req:fixture-43")["state"] == "requested"
    assert len(events_of(env, "shelfmark:req:fixture-43")) == 1


def test_missing_de_tag_recorded_once_no_mutation(fake, env):
    key = "shelfmark:req:fixture-44"
    add_request(env, key, "Saffron Atlas", "Ada Briar", language="de")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    st.tags = []
    p, _ = run(st, env, "--apply")
    assert p.returncode == 0
    assert mutations(st) == []
    row = state_of(env, key)
    assert row["state"] == "requested" and "missing tag label de" in row["note"]
    n = len(events_of(env, key))
    assert n == 2
    run(st, env, "--apply")
    assert mutations(st) == []
    assert len(events_of(env, key)) == n


def test_lookup_5xx_stays_requested_not_no_source(fake, env):
    add_request(env, "shelfmark:req:fixture-41", "Saffron Atlas", "Ada Briar")
    st = fake({}, fail={"GET /api/v1/book/lookup": 502})
    run(st, env, "--apply")
    assert state_of(env, "shelfmark:req:fixture-41")["state"] == "requested"


def test_guard_refuses_when_indexer_rss_on(fake, env):
    add_request(env, "shelfmark:req:fixture-42", "Saffron Atlas", "Ada Briar")
    st = fake({}, indexers=[{"name": "Fixture RSS Indexer", "enableRss": True}])
    p, lines = run(st, env, "--apply")
    assert p.returncode == 4 and any("guard" in l for l in lines)
    assert mutations(st) == []


def test_api_key_never_printed(fake, env):
    add_request(env, "shelfmark:req:fixture-43", "Saffron Atlas", "Ada Briar")
    st = fake({})
    p, _ = run(st, env, "--apply")
    assert API_KEY not in p.stdout + p.stderr


def test_new_author_catalogue_pending_stays_requested_then_completes(fake, env):
    add_request(env, "shelfmark:req:fixture-50", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]})
    st.build_catalogue = False
    p, lines = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    row = state_of(env, "shelfmark:req:fixture-50")
    assert row["state"] == "requested"
    assert re.fullmatch(r"chaptarr author=\d+ added; book pending catalogue media=ebook",
                        row["note"])
    assert any(l.startswith("PENDING ") for l in lines)
    assert summary(lines)["pending"] == 1 and summary(lines)["applied"] == 0
    assert all(e["state"] != "in_chaptarr" for e in events_of(env, "shelfmark:req:fixture-50"))
    # the catalogue is built now: the next run takes the existing-author path
    st.books.append({"id": 77, "foreignBookId": 1, "title": "Saffron Atlas",
                     "authorId": st.authors[0]["id"], "mediaType": "ebook", "monitored": False})
    p, lines = run(st, env, "--apply", now="2026-10-12T11:00:00Z")
    assert p.returncode == 0, p.stdout + p.stderr
    assert state_of(env, "shelfmark:req:fixture-50")["state"] == "in_chaptarr"
    assert calls(st, "PUT") == [("/api/v1/book/monitor", {"bookIds": [77], "monitored": True})]
    assert ("/api/v1/command", {"name": "BookSearch", "bookIds": [77]}) in calls(st, "POST")
    assert len([1 for p_, _ in calls(st, "POST") if p_ == "/api/v1/author"]) == 1


def test_guard_refuses_automatic_search_with_rss_off(fake, env):
    conn = ledger.connect(env["db"])
    conn.execute("DROP VIEW current")
    conn.close()
    before = env["db"].read_bytes()
    st = fake({}, indexers=[{"name": "Fixture Indexer", "enableRss": False,
                            "enableAutomaticSearch": True}])
    p, lines = run(st, env, "--apply")
    assert p.returncode == 4 and "Fixture Indexer rss/auto on" in lines[-2]
    assert st.log == [("GET", "/api/v1/indexer", None)]
    assert env["db"].read_bytes() == before


def _guard_case(fake, env, key, authors, media="ebook"):
    add_request(env, key, "Saffron Atlas", "Ada Briar", media=media)
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1, "fa1")]},
              authors=authors,
              books=[{"id": 60, "foreignBookId": 1, "title": "Saffron Atlas", "authorId": 50,
                      "mediaType": media, "monitored": False}])
    p, lines = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    return st, p, lines


def test_lane_guard_existing_author_other_media_root_refused(fake, env):
    st, _, _ = _guard_case(fake, env, "shelfmark:req:fixture-51", [
        {"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
         "ebookRootFolderPath": AUDIO_ROOT}])
    assert mutations(st) == []
    row = state_of(env, "shelfmark:req:fixture-51")
    assert row["state"] == "requested"
    assert "lane guard" in row["note"] and AUDIO_ROOT in row["note"]


def test_lane_guard_existing_author_without_media_root_refused(fake, env):
    st, _, _ = _guard_case(fake, env, "shelfmark:req:fixture-52", [
        {"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
         "audiobookRootFolderPath": AUDIO_ROOT, "ebookRootFolderPath": ""}])
    assert mutations(st) == []
    row = state_of(env, "shelfmark:req:fixture-52")
    assert row["state"] == "requested" and "lane guard" in row["note"]


def test_lane_guard_matching_root_proceeds(fake, env):
    st, _, _ = _guard_case(fake, env, "shelfmark:req:fixture-53", [
        {"id": 50, "authorName": "Ada Briar", "foreignAuthorId": "fa1",
         "ebookRootFolderPath": EBOOK_ROOT}])
    assert calls(st, "PUT") == [("/api/v1/book/monitor", {"bookIds": [60], "monitored": True})]
    assert state_of(env, "shelfmark:req:fixture-53")["state"] == "in_chaptarr"


def test_pick_item_cross_media_exclusion_is_symmetric(fake):
    from book_requests_chaptarr import core as seed

    st = fake({})
    client = seed.Client(st.url, API_KEY)
    records = [{"name": "Ebooks", "path": "/x/ebook"}, {"name": "Audiobooks", "path": "/x/audio"}]
    orig = client.req
    client.req = lambda m, p, *a, **k: records if (m, p) == ("GET", "rootfolder") \
        else orig(m, p, *a, **k)
    assert seed.pick_ebook_item(client, "rootfolder", "root")["name"] == "Ebooks"
    assert seed.pick_ebook_item(client, "rootfolder", "root", media="audiobook")["name"] == \
        "Audiobooks"
    both = [{"name": "Ebook-Audiobook mix", "path": "/x/mix"}]
    client.req = lambda m, p, *a, **k: both
    for media in ("audiobook", "ebook"):
        with pytest.raises(seed.ToolError):
            seed.pick_ebook_item(client, "rootfolder", "root", media=media)
    only_ebook = [{"name": "Fixture E-Book Quality", "path": "/x/ebook"}]
    client.req = lambda m, p, *a, **k: only_ebook
    with pytest.raises(seed.ToolError):
        seed.pick_ebook_item(client, "rootfolder", "root", media="audiobook")
    only_audio = [{"name": "Fixture Audiobook Quality", "path": "/x/audiobook"}]
    client.req = lambda m, p, *a, **k: only_audio
    with pytest.raises(seed.ToolError):
        seed.pick_ebook_item(client, "rootfolder", "root", media="ebook")


def test_error_paths_never_print_api_key(fake, env):
    add_request(env, "shelfmark:req:fixture-54", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]},
              fail={"POST /api/v1/author": 503})
    p, _ = run(st, env, "--apply")
    assert API_KEY not in p.stdout + p.stderr
    add_request(env, "shelfmark:req:fixture-55", "Luma", "Mira Larch")
    st2 = fake({term("Luma", "Mira Larch"): [hit("Luma", "Mira Larch", 2, "fa2")]},
               authors=[{"id": 51, "authorName": "Mira Larch", "foreignAuthorId": "fa2",
                         "ebookRootFolderPath": AUDIO_ROOT}])
    p, _ = run(st2, env, "--apply")
    assert "lane guard" in p.stdout
    assert API_KEY not in p.stdout + p.stderr


def _lane_case(fake, env, key, **st_kw):
    add_request(env, key, "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    for k, v in st_kw.items():
        setattr(st, k, v)
    return st


def test_root_collision_with_other_lane_fails_before_mutation(fake, env):
    st = _lane_case(fake, env, "shelfmark:req:fixture-70", roots=[
        {"id": 1, "path": "/shared", "mediaType": "ebook"},
        {"id": 2, "path": "/shared", "mediaType": "audiobook"}])
    p, lines = run(st, env, "--apply")
    assert p.returncode == 4
    assert any("is also the audiobook root" in l for l in lines)
    assert mutations(st) == []
    assert state_of(env, "shelfmark:req:fixture-70")["state"] == "requested"


def test_other_lane_http_error_fails_run_never_skips_collision_check(fake, env):
    # 1st rootfolder GET = this (ebook) lane's resolve, 2nd = the collision check's read
    st = _lane_case(fake, env, "shelfmark:req:fixture-71",
                    fail_nth={"GET /api/v1/rootfolder": (2, 503)})
    p, lines = run(st, env, "--apply")
    assert p.returncode == 4, p.stdout + p.stderr
    assert any("HTTP 503" in l for l in lines)
    assert mutations(st) == []
    assert len(events_of(env, "shelfmark:req:fixture-71")) == 1
    assert state_of(env, "shelfmark:req:fixture-71")["state"] == "requested"


def test_other_lane_config_absence_still_proceeds(fake, env):
    st = _lane_case(fake, env, "shelfmark:req:fixture-72", qprofs=[QPROFS[0]])
    p, _ = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(path == "/api/v1/author" for path, _ in calls(st, "POST"))


def test_shared_root_with_ambiguous_other_lane_quality_profile_still_refused(fake, env):
    st = _lane_case(fake, env, "shelfmark:req:fixture-73", roots=[
        {"id": 1, "path": "/shared", "mediaType": "ebook"},
        {"id": 2, "path": "/shared", "mediaType": "audiobook"}],
        qprofs=[QPROFS[0], QPROFS[1], {"id": 3, "name": "Alternate Audio Quality", "profileType": "audiobook"}])
    p, lines = run(st, env, "--apply")
    assert p.returncode == 4, p.stdout + p.stderr
    assert any("is also the audiobook root" in l for l in lines)
    assert mutations(st) == []
    assert state_of(env, "shelfmark:req:fixture-73")["state"] == "requested"


def test_other_lane_absent_entirely_still_proceeds(fake, env):
    st = _lane_case(fake, env, "shelfmark:req:fixture-74", roots=[ROOTS[0]], qprofs=[QPROFS[0]])
    p, _ = run(st, env, "--apply")
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(path == "/api/v1/author" for path, _ in calls(st, "POST"))


def test_other_lane_two_roots_one_shared_with_ebook_refused(fake, env):
    st = _lane_case(fake, env, "shelfmark:req:fixture-75", roots=[
        {"id": 1, "path": "/shared", "mediaType": "ebook"},
        {"id": 2, "path": "/shared", "mediaType": "audiobook"},
        {"id": 3, "path": "/audio2", "mediaType": "audiobook"}])
    p, lines = run(st, env, "--apply")
    assert p.returncode == 4, p.stdout + p.stderr
    assert any("is also the audiobook root" in l for l in lines)
    assert mutations(st) == []


def test_cli_pin_ebook_metadata_profile_resolves_ambiguity(fake, env):
    add_request(env, "shelfmark:req:fixture-pin1", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    st.mprofs = [
        {"id": 2, "name": "Fixture Books", "profileType": "ebook"},
        {"id": 99, "name": "Fixture Narrow", "profileType": "ebook"},
        {"id": 1, "name": "Fixture Audio Metadata", "profileType": "audiobook"},
    ]
    p, lines = run(st, env, "--apply", "--ebook-metadata-profile", "Fixture Books")
    assert p.returncode == 0, p.stdout + p.stderr
    author_posts = [c for c in calls(st, "POST") if c[0] == "/api/v1/author"]
    assert len(author_posts) == 1
    assert author_posts[0][1]["ebookMetadataProfileId"] == 2
    assert state_of(env, "shelfmark:req:fixture-pin1")["state"] == "in_chaptarr"


def test_ambiguous_metadata_profile_without_pin_fails_rc4(fake, env):
    add_request(env, "shelfmark:req:fixture-pin2", "Saffron Atlas", "Ada Briar")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)]})
    st.mprofs = [
        {"id": 2, "name": "Fixture Books", "profileType": "ebook"},
        {"id": 99, "name": "Fixture Narrow", "profileType": "ebook"},
        {"id": 1, "name": "Fixture Audio Metadata", "profileType": "audiobook"},
    ]
    p, lines = run(st, env, "--apply")
    assert p.returncode == 4
    assert any("exactly one determinable, found 2" in l for l in lines)
    assert mutations(st) == []


def test_cli_pin_per_media_options(fake, env):
    add_request(env, "shelfmark:req:fixture-pin3", "Saffron Atlas", "Ada Briar", media="ebook")
    add_request(env, "shelfmark:req:fixture-pin4", "Luma", "Mira Larch", media="audiobook")
    st = fake({term("Saffron Atlas", "Ada Briar"): [hit("Saffron Atlas", "Ada Briar", 1)],
               term("Luma", "Mira Larch"): [hit("Luma", "Mira Larch", 2)]})
    st.roots = [
        {"id": 1, "path": "/fixture/custom_ebooks", "name": "custom_ebooks", "profileType": "ebook"},
        {"id": 2, "path": "/fixture/custom_audiobooks", "name": "custom_audiobooks", "profileType": "audiobook"},
        {"id": 3, "path": "/other/ebooks", "name": "other_ebooks", "profileType": "ebook"},
        {"id": 4, "path": "/other/audiobooks", "name": "other_audiobooks", "profileType": "audiobook"},
    ]
    st.qprofs = [
        {"id": 10, "name": "Custom Ebook Q", "profileType": "ebook"},
        {"id": 11, "name": "Other Ebook Q", "profileType": "ebook"},
        {"id": 20, "name": "Custom Audio Q", "profileType": "audiobook"},
        {"id": 21, "name": "Other Audio Q", "profileType": "audiobook"},
    ]
    st.mprofs = [
        {"id": 30, "name": "Custom Ebook M", "profileType": "ebook"},
        {"id": 31, "name": "Other Ebook M", "profileType": "ebook"},
        {"id": 40, "name": "Custom Audio M", "profileType": "audiobook"},
        {"id": 41, "name": "Other Audio M", "profileType": "audiobook"},
    ]
    p, lines = run(
        st, env, "--apply",
        "--ebook-root-folder", "/fixture/custom_ebooks",
        "--ebook-quality-profile", "Custom Ebook Q",
        "--ebook-metadata-profile", "Custom Ebook M",
        "--audiobook-root-folder", "/fixture/custom_audiobooks",
        "--audiobook-quality-profile", "Custom Audio Q",
        "--audiobook-metadata-profile", "Custom Audio M",
    )
    assert p.returncode == 0, p.stdout + p.stderr
    posts = [c[1] for c in calls(st, "POST") if c[0] == "/api/v1/author"]
    eb = next(b for b in posts if b.get("authorName") == "Ada Briar")
    ab = next(b for b in posts if b.get("authorName") == "Mira Larch")
    assert eb["ebookRootFolderPath"] == "/fixture/custom_ebooks"
    assert eb["ebookQualityProfileId"] == 10
    assert eb["ebookMetadataProfileId"] == 30
    assert ab["audiobookRootFolderPath"] == "/fixture/custom_audiobooks"
    assert ab["audiobookQualityProfileId"] == 20
    assert ab["audiobookMetadataProfileId"] == 40


def test_redact_msg_function():
    from book_requests_chaptarr import redact_msg
    assert redact_msg("failed with key=SECRET123456 in body", api_key="SECRET123456") == \
        "failed with key=<redacted> in body"
    assert redact_msg("GET /api/v1/book?term=Saffron+Atlas&apikey=SEKRET failed: 404", api_key="SEKRET") == \
        "GET /api/v1/book failed: 404"
    assert redact_msg("  line1  \n   line2 \t line3  ") == "line1 line2 line3"
    long_msg = "x" * 500
    assert len(redact_msg(long_msg, max_len=300)) == 300
    assert redact_msg(long_msg, max_len=50) == "x" * 50


def test_redact_msg_strips_bare_ampersand_pairs():
    from book_requests_chaptarr import redact_msg
    assert redact_msg('failed &apikey=SEKRET123 trailing') == 'failed trailing'
    assert 'SEKRET' not in redact_msg('x&term=Saffron+Atlas&apikey=S')
    assert redact_msg('x&term=Saffron+Atlas&apikey=S') == 'x'
    assert redact_msg('Flint & Juniper') == 'Flint & Juniper'
    assert redact_msg('Really? Sure.') == 'Really? Sure.'


def test_redact_msg_keeps_prose_question_marks():
    """Only query-string-like text (?key=value...) is stripped, never a plain '?' in prose."""
    from book_requests_chaptarr import redact_msg
    got = redact_msg("Who? What? http://h/api/v1/book?term=x&apikey=SEKRET failed")
    assert got == "Who? What? http://h/api/v1/book failed"
    assert redact_msg("Really? Sure.") == "Really? Sure."


def test_reason_line_printed_on_tool_error(fake, env):
    add_request(env, "shelfmark:req:fixture-r1", "Saffron Atlas", "Ada Briar")
    st = fake({}, indexers=[{"name": "Fixture RSS Indexer", "enableRss": True}])
    p, lines = run(st, env, "--apply")
    assert p.returncode == 4
    assert summary(lines)["action"] == "apply"
    assert lines[-2].startswith("REASON ToolError:")
    assert "indexer" in lines[-2] and "rss" in lines[-2]


def test_a_dry_run_only_names_an_indexer_that_is_on(fake, env):
    add_request(env, "shelfmark:req:fixture-r1", "Saffron Atlas", "Ada Briar")
    p, lines = run(fake({}, indexers=[{"name": "Fixture RSS Indexer", "enableRss": True}]), env)
    assert p.returncode == 0, p.stdout
    assert any(line.startswith("GUARD indexers rss=on") for line in lines), lines


def test_malformed_keys_file_is_a_settings_error(tmp_path):
    keys = tmp_path / "corrupt_keys.json"
    keys.write_text("NOT VALID JSON")
    db = tmp_path / "ledger.db"
    cmd = [sys.executable, str(SCRIPT), "--keys-file", str(keys), "--url", "http://127.0.0.1:1",
           "--db", str(db)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert p.returncode == 2
    assert "Expected a readable UTF-8 JSON keys file" in p.stderr
