"""Regression tests for the Chaptarr author routing CLI."""
import json
import stat

import pytest

from chaptarr_author_roots_test_support import (
    fake_clock, BACKUP_FIELDS, ORCHARD, EXTRA_SECRET, KEY, ESTUARY, NAMING, SHADOW, author, run,
)

def test_author_roots_apply_backup_selection_and_readback(run):
    invoke, client, _, backup, _ = run
    client.authors = {i: author(i, f'{ORCHARD}/Pressing {i}') for i in (804, 803, 802, 801)}

    def verify_backup():
        assert stat.S_IMODE(backup.stat().st_mode) == 0o600
        records = json.loads(backup.read_text())
        assert [row['id'] for row in records] == [802]
        assert records[0] == {key: author(802, f'{ORCHARD}/Pressing 802')[key] for key in BACKUP_FIELDS}

    client.before_put = verify_backup
    selection = ('--author-id', '804', '--author-id', '802', '--limit', '1')
    assert invoke('apply', *selection)[0] == 0
    assert not client.puts and not backup.exists()
    rc, _, summary = invoke('apply', '--yes', '--backup', str(backup), *selection)
    assert rc == 0 and summary['written'] == 1
    [(path, body)] = client.puts
    assert path == 'author/802?moveFiles=false'
    assert body['audiobookPath'] == '' and body['path'] == f'{ORCHARD}/Venn 802'
    assert body['audiobookRootFolderPath'] == ORCHARD
    assert 'apiSecret' not in body
    original = author(802, f'{ORCHARD}/Pressing 802')
    for key in ('ebookPath', 'ebookRootFolderPath', 'audiobookTags', 'ebookTags',
               'audiobookQualityProfileId', 'ebookMonitored'):
        if key in body:
            assert body[key] == original[key]
    assert client.gets.count('author/802') >= 2
    rc, lines, summary = invoke('diff', '--author-id', '802', '-v')
    assert rc == 1 and lines == ['OK 802 Venn 802']
    assert summary['INVARIANT-VIOLATIONS'] == 3


def test_author_roots_verify_failure_stops(run):
    invoke, client, _, backup, _ = run
    client.authors = {i: author(i, f'{ORCHARD}/Pressing {i}') for i in (801, 802)}
    client.persist = False
    rc, lines, summary = invoke('apply', '--yes', '--backup', str(backup))
    assert rc == 3 and summary['written'] == 0
    assert len(client.puts) == 1 and any(line.startswith('VERIFY-FAILED 801 ') for line in lines)
    assert [row['id'] for row in json.loads(backup.read_text())] == [801, 802]


def test_author_roots_refuses_to_trigger_implicit_setting_changes(run):
    invoke, client, _, backup, _ = run
    client.authors[801] = author(801, f'{ORCHARD}/Pressing')
    client.authors[801]['audiobookMonitored'] = None
    client.roots[0]['audiobookMonitored'] = True
    rc, lines, _ = invoke('apply', '--yes', '--backup', str(backup))
    assert rc == 4 and any('audiobookMonitored' in line for line in lines)
    assert not client.puts and not backup.exists()


def test_author_roots_refuses_move_containing_ebook_path(run):
    invoke, client, shadow, backup, _ = run
    folder = shadow / 'Venn 801'
    folder.mkdir()
    (folder / 'chapter.m4b').touch()
    source = f'{SHADOW}/Venn 801'
    client.authors[801] = dict(author(801, source, (842,)), ebookPath=f'{source}/Ebooks',
                             ebookRootFolderPath=SHADOW)
    client.roots.append({'path': SHADOW, 'folderType': 0})
    rc, lines, _ = invoke('apply', '--yes', '--backup', str(backup), '--allow-move')
    assert rc == 4 and any('ebookPath' in line for line in lines)
    assert not client.puts and not backup.exists()


def test_author_roots_allow_move_and_rollback(run):
    invoke, client, shadow, backup, _ = run
    original = author(801, f'{SHADOW}/Venn 801', (842,))
    client.authors[801] = dict(original)
    book = shadow / 'Venn 801' / 'Book'
    book.mkdir(parents=True)
    (book / 'chapter.m4b').touch()
    assert invoke('apply', '--yes', '--backup', str(backup))[0] == 0
    assert not client.puts and not backup.exists()
    rc, lines, _ = invoke('apply', '--yes', '--backup', str(backup), '--allow-move')
    assert rc == 0 and lines[0] == f'MOVE 801 Venn 801 root={ESTUARY} files=1'
    assert any(line.startswith('NOTICE ') and 'asynchronous' in line for line in lines)
    move_path, body = client.puts[0]
    assert move_path == 'author/801?moveFiles=true'
    assert body['path'] == f'{ESTUARY}/Venn 801'
    rc, lines, _ = invoke('rollback', '--yes', '--backup', str(backup))
    assert rc == 0 and any(line.startswith('NOTICE ') and 'files' in line for line in lines)
    assert client.puts[1][0] == 'author/801?moveFiles=false'
    for key in BACKUP_FIELDS:
        assert client.authors[801][key] == original[key]


def test_author_roots_move_refuses_unrelated_primary_path(run):
    invoke, client, shadow, backup, _ = run
    folder = shadow / 'Venn 801'
    folder.mkdir()
    (folder / 'chapter.m4b').touch()
    client.authors[801] = author(801, f'{SHADOW}/Venn 801', (842,), primary='/fixture-depot/ebooks/Venn 801')
    rc, lines, _ = invoke('apply', '--yes', '--backup', str(backup), '--allow-move')
    assert rc == 0 and lines[0].startswith('DEFER-MOVE 801 ')
    assert not client.puts and not backup.exists()


def test_author_roots_api_error_is_redacted(run):
    invoke, client, _, _, _ = run

    def broken(path):
        raise OSError(KEY + EXTRA_SECRET)

    client.get_section = broken
    rc, lines, _ = invoke('diff')
    assert rc == 4 and lines[0].startswith('ERROR ')


def test_author_roots_rollback_accepts_rederived_blank_and_continues(run):
    invoke, client, _, backup, _ = run
    client.authors = {i: author(i, f'{ORCHARD}/Pressing {i}') for i in (801, 802)}
    original = [author(i, primary=f'{SHADOW}/Venn {i}') for i in (801, 802)]
    backup.write_text(json.dumps([{key: row[key] for key in BACKUP_FIELDS} for row in original]))
    rc, lines, summary = invoke('rollback', '--yes', '--backup', str(backup))
    assert rc == 0 and summary['written'] == 2
    assert sum(line.startswith('WARN ') and 'audiobookPath' in line for line in lines) == 2
    assert all(row['audiobookPath'] == row['path'] == f'{SHADOW}/Venn {i}'
               for i, row in client.authors.items())


def test_author_roots_rollback_notices_transferred_files(run):
    invoke, client, _, backup, desired = run
    current = f'{ORCHARD}/Venn 801'
    client.authors[801] = author(801, current, root=ORCHARD)
    original = author(801, f'{SHADOW}/Venn 801')
    backup.write_text(json.dumps([{key: original[key] for key in BACKUP_FIELDS}]))
    client.roots = [row for row in client.roots if row['path'] != ORCHARD]

    rc, lines, summary = invoke('rollback', '--yes', '--backup', str(backup))
    assert rc == 0 and summary['written'] == 1
    assert f'NOTICE 801 rollback leaves any transferred files at {current}' in lines
    assert client.puts[0][0] == 'author/801?moveFiles=false'


@pytest.mark.parametrize("current_root_kind", ["live shelf", "holding root", "nested root"])
def test_rollback_notice_recognizes_live_direct_child_shelves(run, current_root_kind):
    """A retired shelf still registered in Chaptarr can hold transferred files."""
    invoke, client, _, backup, _ = run
    holding = f'{SHADOW}/receiving'
    live_shelf = f'{SHADOW}/archive-cove'
    current_root = {
        "live shelf": live_shelf, "holding root": holding, "nested root": f'{live_shelf}/annex',
    }[current_root_kind]
    current = f'{current_root}/Ivalo Drift'
    client.roots.extend({'path': path, 'folderType': 1} for path in {holding, current_root})
    client.authors[1561] = dict(author(1561, current, root=current_root), authorName='Ivalo Drift')
    original = author(1561, f'{SHADOW}/Ivalo Drift')
    backup.write_text(json.dumps([{key: original[key] for key in BACKUP_FIELDS}]))

    rc, lines, summary = invoke('rollback', '--yes', '--backup', str(backup), '--hold-root', holding)
    assert rc == 0 and summary['written'] == 1
    notice = f'NOTICE 1561 rollback leaves any transferred files at {current}'
    assert (notice in lines) == (current_root_kind == "live shelf")


@pytest.mark.parametrize(('colon_format', 'replace_illegal', 'folder'), [
    (0, True, 'J KC+D+E!-_'),
    (1, True, 'J- K-C+D+E!-_'),
    (2, True, 'J - K -C+D+E!-_'),
    (3, True, 'J - K - C+D+E!-_'),
    (4, True, 'J - K-C+D+E!-_'),
    (4, False, 'J KCDE_'),
])
def test_author_roots_uses_live_naming_to_build_destination(run, colon_format, replace_illegal, folder):
    invoke, client, _, backup, _ = run
    client.naming.update(colonReplacementFormat=colon_format, replaceIllegalCharacters=replace_illegal)
    client.authors[801] = dict(author(801, f'{ORCHARD}/Pressing'), authorName=' .J: K:C/D\\E<>?**|"__.. ',
                             authorNameLastFirst='Sortable Label')
    rc, _, summary = invoke('apply', '--yes', '--backup', str(backup))
    assert rc == 0 and summary['written'] == 1
    assert client.puts[0][1]['path'] == f'{ORCHARD}/{folder}'


@pytest.mark.parametrize(('name', 'last_first', 'expected'), [
    ('Aro Brel Quillmere', '', 'Aro Quillmere'),
    ('Dr. Aro R.R. van Quillmere Jr (Narrator)', ' ', 'Aro R.R. van Quillmere'),
    ('Aro R.R. Quillmere', 'Quillmere, Aro R.R.', 'Aro R.R. Quillmere'),
    ('  .J: K/C\\D<>?**|"__  ', '', 'J - K+C+D!-_'),
    ('Nimbus Folio Guild', '', 'Nimbus Guild'),
])
def test_author_roots_folder_naming(name, last_first, expected):
    from chaptarr_author_roots import author_folder

    assert author_folder({'authorName': name, 'authorNameLastFirst': last_first}, NAMING) == expected


@pytest.mark.parametrize('name', ['<>', 'name\x00', 'é' * 121])
def test_author_roots_refuses_invalid_folder_components(name):
    from chaptarr_author_roots import RootError, author_folder

    with pytest.raises(RootError):
        author_folder({'authorName': name, 'authorNameLastFirst': name}, NAMING)


@pytest.mark.parametrize('field', ['syncMonitoredAcrossFormats', 'ebookPath'])
def test_author_roots_preflights_protected_path_and_sync(run, field):
    invoke, client, _, backup, _ = run
    client.authors[801] = author(801, f'{ORCHARD}/Pressing', root='/retired-cabinet')
    client.roots.extend([{'path': '/fixture-depot/ebooks', 'folderType': 2},
                         {'path': '/retired-cabinet', 'folderType': 2}])
    if field == 'ebookPath':
        client.authors[801][field] = '/invalid'
    else:
        client.roots[0]['defaultSyncMonitoredAcrossFormats'] = True
    rc, lines, _ = invoke('apply', '--yes', '--backup', str(backup))
    assert rc == 4 and any(field in line for line in lines)
    assert not client.puts and not backup.exists()


def test_author_roots_roundtrips_shared_legacy_tags(run):
    invoke, client, _, backup, _ = run
    client.authors[801] = author(801, f'{ORCHARD}/Pressing', (891,))
    client.authors[801]['qualityProfileId'] = 875
    assert invoke('apply', '--yes', '--backup', str(backup))[0] == 0
    [(_, body)] = client.puts
    assert body['audiobookTags'] == body['ebookTags'] == [891]
    assert 'qualityProfileId' not in body


def test_author_roots_refuses_shadow_folder_symlink(run):
    invoke, client, shadow, backup, _ = run
    client.authors[801] = author(801, f'{SHADOW}/Alias', (842,))
    (shadow / 'Alias').symlink_to('/not-a-shadow-folder', target_is_directory=True)
    rc, lines, _ = invoke('apply', '--yes', '--backup', str(backup), '--allow-move')
    assert rc == 4 and any('symlink' in line for line in lines)
    assert not client.puts and not backup.exists()
