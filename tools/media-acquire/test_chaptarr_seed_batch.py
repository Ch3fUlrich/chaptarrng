"""Batch budgets, restart markers and author-only writes for the seed importer."""

import json

import pytest

from seed_import_test_support import AUTHOR, LANGUAGE_TAG, ROW, SECOND_AUTHOR, SECOND_ID, TITLE, another, candidate, catalogue, seed_cli, summary


def test_batch_records_metrics_and_resumes_without_writes(seed_cli, tmp_path):
    """Confirmed batches record completed IDs and resume without repeating writes."""
    service, run, _, _, state, metrics = seed_cli
    local_db = tmp_path / "synthetic.sqlite"
    local_db.write_bytes(b"fixture bytes")
    result = run("apply", "--db-file", str(local_db), confirmed=True, batch=True)
    assert result.returncode == 0
    assert summary(result)["batch"] == 0
    record = json.loads(metrics.read_text())
    assert record["rows_added_monitored"] == record["authors_added"] == record["book_rows_added"] == 1
    assert record["db_bytes"] == local_db.stat().st_size
    assert record["settled"] is True and record["halted"] is False
    saved = json.loads(state.read_text())
    assert saved["done_ids"] == [ROW] and saved["batches"] == [record]
    resumed = run("apply", confirmed=True, batch=True)
    assert resumed.returncode == 0
    assert "DONE-SKIP 1" in resumed.stdout
    assert len(service.writes) == 2


def test_batch_disk_budget_stops_before_remote_or_backup_write(seed_cli):
    """The batch's free-space budget is checked before invoking apply."""
    service, run, _, backup, state, metrics = seed_cli
    result = run("apply", "--min-free-gb", "99999999", confirmed=True, batch=True)
    assert result.returncode == 3
    assert not backup.exists() and service.writes == []
    assert json.loads(metrics.read_text())["halt_reason"] == "free-disk"
    assert json.loads(state.read_text())["halted"] is True


@pytest.mark.parametrize(("counter", "reason"), [("queue", "queue=1 grabs=0"), ("grabs", "queue=0 grabs=1")])
def test_batch_download_growth_halts(seed_cli, counter, reason):
    """A new queue item or grab triggers the existing download guard."""
    service, run, seed, _, state, *_ = seed_cli
    another(service, seed)
    service.after_monitor = lambda fixture: setattr(fixture, counter, 1)
    result = run("apply", confirmed=True, batch=True)
    assert result.returncode == 3
    assert f"STOP downloads {reason}" in result.stdout
    assert json.loads(state.read_text())["halt_reason"] == f"downloads {reason}"
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]
    assert service.writes[0][2]["authorName"] == AUTHOR


def test_batch_author_ceiling_requires_explicit_clear(seed_cli):
    """Persist the catalogue ceiling halt and require explicit recovery."""
    service, run, _, _, state, *_ = seed_cli
    service.new_catalogues[AUTHOR].append(catalogue("Mauve Antenna", "work-mauve", 8802))
    result = run("apply", "--max-author-rows", "1", confirmed=True, batch=True)
    assert result.returncode == 3
    assert "STOP author-rows " in result.stdout
    assert json.loads(state.read_text())["halted"] is True
    # Return the completed row to a pending state so this fixture can exercise the next run.
    service.books[next(iter(service.books))][0]["monitored"] = False
    saved = json.loads(state.read_text())
    saved["done_ids"] = []
    state.write_text(json.dumps(saved))
    writes = len(service.writes)
    refused = run("apply", confirmed=True, batch=True)
    assert refused.returncode == 4 and "batch state HALTED" in refused.stdout
    assert len(service.writes) == writes
    cleared = run("apply", "--clear-halt", confirmed=True, batch=True)
    assert cleared.returncode == 0
    saved = json.loads(state.read_text())
    assert saved["halted"] is False and len(saved["history"]) == 1


@pytest.mark.parametrize(("language", "label"), [("fr", LANGUAGE_TAG), ("de", LANGUAGE_TAG), ("de", None)])
def test_author_only_write_is_unmonitored_and_refuses_tagged_rows(seed_cli, language, label):
    """Author-only mode leaves all books off and cannot replace the tagged book path."""
    service, run, seed, _, _, metrics = seed_cli
    service.lookups.clear()
    service.author_lookups[AUTHOR] = [{"authorName": AUTHOR, "foreignAuthorId": "person-kite"}]
    service.flip_author = True
    seed.write_text(f"{ROW}\t{TITLE}\t{AUTHOR}\tebook\t{language}\n")
    options = ["--language-tag-label", label] if label else [
        "--no-language-tag", "--no-metadata-profile-refusal",
    ]
    result = run("apply", "--author-lookup", *options, confirmed=True, batch=True,
                 batch_profile_word="abridged" if label else None)
    if language == "de" and label:
        assert result.returncode == 4 and "--author-lookup refuses de rows" in result.stdout
        assert service.writes == [] and not metrics.exists()
    else:
        assert result.returncode == 0
        if not label:
            assert result.stdout.splitlines()[0] == "GUARDS OFF --no-language-tag --no-metadata-profile-refusal"
        assert len(service.writes) == 2
        assert service.writes[0][2]["addOptions"] == {
            "monitor": "none", "booksToMonitor": [], "mediaType": "ebook",
            "searchForNewBook": False, "searchForMissingBooks": False,
        }
        assert all(route != "book/monitor" for _, route, _ in service.writes)
        assert all(not author["ebookMonitored"] for author in service.authors.values())


def test_corrupt_batch_state_is_reported_and_blocks_writes(seed_cli):
    """Unparseable resume metadata fails closed."""
    service, run, _, backup, state, *_ = seed_cli
    state.write_text("[\n")
    result = run("apply", confirmed=True, batch=True)
    assert result.returncode == 4
    assert "batch state HALTED (state file unreadable)" in result.stdout
    assert service.writes == [] and not backup.exists()


@pytest.mark.parametrize("off", [False, True])
def test_batch_metadata_profile_refusal_can_be_disabled(seed_cli, off):
    """The configured substring excludes the profile unless explicitly disabled."""
    service, run, _, backup, *_ = seed_cli
    service.metadata[0]["name"] = "Strict Abridged Facsimiles"
    options = ["--no-metadata-profile-refusal"] if off else []
    result = run("apply", *options, confirmed=True, batch=True)
    if not off:
        assert result.returncode == 4 and "batch mode imports FULL catalogues" in result.stdout
        assert service.writes == [] and not backup.exists()
    else:
        assert result.returncode == 0
        assert "--no-metadata-profile-refusal" in result.stdout.splitlines()[0]
        assert [(method, route) for method, route, _ in service.writes] == [
            ("POST", "author"), ("PUT", "book/monitor"),
        ]


@pytest.mark.parametrize("word", [None, "", "  "])
@pytest.mark.parametrize("confirmed", [False, True])
def test_missing_batch_profile_setting_stops_before_requests(seed_cli, word, confirmed):
    """A batch with missing or blank refusal settings stops locally, including previews."""
    service, run, _, backup, state, metrics = seed_cli
    result = run("apply" if confirmed else "diff", confirmed=confirmed, batch=True,
                 batch_profile_word=word)
    assert result.returncode == 2, result.stdout
    assert "--refuse-metadata-profile-word" in result.stderr
    assert "--no-metadata-profile-refusal" in result.stderr
    assert service.requests == []
    assert not any(path.exists() for path in (backup, state, metrics))


def test_author_only_preview_and_failed_empty_catalogue_are_distinct(seed_cli):
    """An author-only dry run is read-only and an empty write result fails verification."""
    service, run, _, backup, state, metrics = seed_cli
    service.lookups.clear()
    service.author_lookups[AUTHOR] = [{"authorName": AUTHOR, "foreignAuthorId": "person-kite"}]
    service.new_catalogues[AUTHOR] = []
    preview = run("apply", "--author-lookup", batch=True)
    assert preview.returncode == 1 and f"LOOKUP-ADD {AUTHOR}" in preview.stdout
    assert service.writes == [] and not any(p.exists() for p in (backup, state, metrics))
    result = run("apply", "--author-lookup", confirmed=True, batch=True)
    assert result.returncode == 3 and "catalogue empty after " in result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [("POST", "author")]
    assert json.loads(metrics.read_text())["verify_failed"] == 1


def test_batch_default_author_cap_allows_two_at_batch_size_two(seed_cli):
    """The batch size, rather than the ordinary one-author limit, sets the default."""
    service, run, seed, *_ = seed_cli
    another(service, seed)
    result = run("apply", "--author-batch", "2", confirmed=True, batch=True)
    assert result.returncode == 0, result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"), ("POST", "author"), ("PUT", "book/monitor"),
    ]
    assert [payload["authorName"] for method, _, payload in service.writes if method == "POST"] == [
        AUTHOR, SECOND_AUTHOR,
    ]


def test_nonzero_but_stable_download_counters_do_not_halt(seed_cli):
    """Existing queue entries and grabs do not count as growth."""
    service, run, seed, _, state, metrics = seed_cli
    another(service, seed)
    service.queue, service.grabs = 7, 23
    result = run("apply", confirmed=True, batch=True)
    assert result.returncode == 0, result.stdout
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"), ("POST", "author"), ("PUT", "book/monitor"),
    ]
    assert not json.loads(state.read_text())["halted"]
    record = json.loads(metrics.read_text())
    assert record["queue"] == record["queue_before"] == 7
    assert record["grabs"] == record["grabs_before"] == 23


def test_skip_ids_are_reported_and_do_not_create_author(seed_cli):
    """The metrics list explicit skips independently of batch continuation."""
    service, run, seed, _, _, metrics = seed_cli
    another(service, seed)
    result = run("apply", "--skip-ids", SECOND_ID, confirmed=True, batch=True)
    assert result.returncode == 0, result.stdout
    assert f"SKIP-LIST {SECOND_ID}" in result.stdout
    assert json.loads(metrics.read_text())["skipped"] == [SECOND_ID]
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]
    assert service.writes[0][2]["authorName"] == AUTHOR


def test_halted_batch_diff_reports_reason_without_changing_state(seed_cli):
    """Operators can see the existing halt without clearing it or writing."""
    service, run, _, backup, state, metrics = seed_cli
    marker = '{"halted":true,"halt_reason":"fixture ceiling"}'
    state.write_text(marker, encoding="utf-8")
    result = run("diff", batch=True)
    assert result.returncode == 1, result.stdout
    assert "HALTED (fixture ceiling); apply --yes refuses until --clear-halt" in result.stdout
    assert service.writes == [] and state.read_text() == marker
    assert not backup.exists() and not metrics.exists()


def test_batch_settle_finds_late_author_and_counts_duplicate_row_once(seed_cli, monkeypatch):
    """Every settle poll refreshes the author list and counts distinct catalogue IDs."""
    service, run, _, _, _, metrics = seed_cli
    respond = service.response
    late_id = None
    authors_after_put = 0

    def append_author(method, route, query, payload):
        nonlocal authors_after_put, late_id
        if method == "GET" and route == "author" and any(r == "book/monitor" for _, r, _ in service.writes):
            authors_after_put += 1
            if authors_after_put == 2:
                late_row = catalogue("The Paper Pendulum", "work-pendulum", 8791)
                late_id = service.add_author("Clover Rill", "person-rill", rows=[late_row, late_row])
        return respond(method, route, query, payload)

    monkeypatch.setattr(service, "response", append_author)
    result = run("apply", confirmed=True, batch=True)
    assert result.returncode == 0, result.stdout
    assert authors_after_put >= 5 and late_id is not None
    reads = [query for method, route, query, _ in service.requests if method == "GET" and route == "book"]
    assert sum(query == {"authorId": [str(late_id)]} for query in reads) >= 4
    assert all("authorId" in query for query in reads)
    record = json.loads(metrics.read_text())
    assert record["settled"] is True and record["book_rows_after"] == 2
    assert record["book_rows_added"] == 2
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]


def test_confirmed_non_batch_never_reads_queue_or_history(seed_cli):
    """Batch-only counters cannot interfere with an ordinary confirmed run."""
    service, run, *_ = seed_cli
    result = run("apply", confirmed=True)
    assert result.returncode == 0, result.stdout
    assert all(route not in ("queue", "history") for _, route, _, _ in service.requests)
    assert [(method, route) for method, route, _ in service.writes] == [
        ("POST", "author"), ("PUT", "book/monitor"),
    ]


@pytest.mark.parametrize("confirmed", [False, True])
def test_author_only_mixed_tagged_seed_refuses_the_whole_run(seed_cli, confirmed):
    """One tagged author invalidates a batch even alongside an eligible author."""
    service, run, seed, backup, state, metrics = seed_cli
    seed.write_text(seed.read_text().replace("\tfr\n", "\tde\n"))
    another(service, seed)
    service.lookups.clear()
    service.author_lookups = {
        name: [{"authorName": name, "foreignAuthorId": f"provider-{i}"}]
        for i, name in enumerate((AUTHOR, SECOND_AUTHOR))
    }
    result = run("apply" if confirmed else "diff", "--author-lookup", "--language-tag-label",
                 LANGUAGE_TAG, confirmed=confirmed, batch=True)
    assert result.returncode == 4 and "--author-lookup refuses de rows" in result.stdout
    assert service.writes == [] and not any(p.exists() for p in (backup, state, metrics))


def test_author_only_resume_does_not_repeat_post(seed_cli):
    """A later author-only run recognizes already created authors from the library."""
    service, run, *_ = seed_cli
    service.lookups.clear()
    service.author_lookups[AUTHOR] = [{"authorName": AUTHOR, "foreignAuthorId": "person-fresco"}]
    first = run("apply", "--author-lookup", confirmed=True, batch=True)
    assert first.returncode == 0
    requests_before_resume = len(service.requests)
    second = run("apply", "--author-lookup", confirmed=True, batch=True)
    assert second.returncode == 0 and "BATCH none" in second.stdout
    assert all(route != "author/lookup" for _, route, _, _ in service.requests[requests_before_resume:])
    assert [(method, route) for method, route, _ in service.writes] == [("POST", "author")]


def test_author_only_confirmed_run_honors_halted_state(seed_cli):
    """The author-only path also waits for an explicit halt clearance."""
    service, run, _, backup, state, *_ = seed_cli
    service.lookups.clear()
    service.author_lookups[AUTHOR] = [{"authorName": AUTHOR, "foreignAuthorId": "person-tassel"}]
    state.write_text('{"halted":true,"halt_reason":"fixture ceiling"}')
    refusal = run("apply", "--author-lookup", confirmed=True, batch=True)
    assert refusal.returncode == 4 and "batch state HALTED" in refusal.stdout
    assert service.writes == [] and not backup.exists()
    cleared = run("apply", "--author-lookup", "--clear-halt", confirmed=True, batch=True)
    assert cleared.returncode == 0
    assert [(method, route) for method, route, _ in service.writes] == [("POST", "author")]


def test_bare_batch_flag_limits_confirmed_run_to_ten_authors(seed_cli):
    """The bare batch flag limits which distinct authors can receive a POST."""
    service, run, seed, *_ = seed_cli
    names = [f"Fenn Orchard {index}" for index in range(11)]
    with seed.open("w", encoding="utf-8") as file:
        for index, name in enumerate(names):
            title = f"The Atrium Spindle {index}"
            work = f"work-spindle-{index}"
            service.lookups[title] = [candidate(title, name, work, f"person-orchard-{index}")]
            service.new_catalogues[name] = [catalogue(title, work, 8000 + index)]
            file.write(f"eb-spindle-{index}\t{title}\t{name}\tebook\tnl\n")
    result = run("apply", "--author-batch", confirmed=True, batch=True)
    assert result.returncode == 0, result.stdout
    assert "DEFER-BATCH eb-spindle-10" in result.stdout
    assert [payload["authorName"] for method, route, payload in service.writes
            if (method, route) == ("POST", "author")] == names[:10]
    assert [payload["bookIds"] for _, route, payload in service.writes
            if route == "book/monitor"] == [[8000 + index] for index in range(10)]


def test_resume_skips_verified_seed_even_when_catalogue_title_and_id_differ(seed_cli):
    """Persisted seed IDs prevent repeating a PUT for an edition-marker target."""
    service, run, _, _, state, _ = seed_cli
    service.add_author(rows=[catalogue(f"{TITLE} (Hardcover)", "work-fibre", 8812)])
    first = run("apply", confirmed=True, batch=True)
    assert first.returncode == 0, first.stdout
    assert json.loads(state.read_text())["done_ids"] == [ROW]
    second = run("apply", confirmed=True, batch=True)
    assert second.returncode == 0 and "DONE-SKIP 1" in second.stdout
    assert service.writes == [("PUT", "book/monitor", {"bookIds": [8812], "monitored": True})]
