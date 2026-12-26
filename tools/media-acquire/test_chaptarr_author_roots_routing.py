"""Regression tests for the Chaptarr author routing CLI."""
import json

import pytest

from chaptarr_author_roots_test_support import (
    fake_clock, DESIRED, MEADOW, CROSSING, ORCHARD, ESTUARY, SHELVES, SHADOW, author, run,
)

def test_author_roots_diff_cases(run):
    invoke, client, shadow, _, _ = run
    client.authors = {a['id']: a for a in [
        author(801, root=None, primary='/fixture-depot/ebooks/Venn 801'),
        author(802, f'{MEADOW}/Venn 802 - Pressing', (841,)),
        author(803, f'{MEADOW}/Pressing', (842,)),
        author(804, f'{SHADOW}/quarantine/Missing', (841, 842, 843)),
        author(805, f'{SHADOW}/Venn 805', (842,)),
        author(806, root=ORCHARD, primary=f'{ORCHARD}/Venn 806'),
        author(807, '/disconnected/Pressing'),
        author(808, tags=(842,), primary=f'{ESTUARY}/Previous label'),
        author(809, f'{ORCHARD}/Venn 809', root=ORCHARD),
        author(810, f'{ORCHARD}-unrelated/Other'),
    ]}
    book = shadow / 'Venn 805' / 'Book'
    book.mkdir(parents=True)
    (book / 'one.m4b').touch()
    (book / 'two.jpg').touch()
    rc, lines, summary = invoke()
    assert rc == 1 and summary['INVARIANT-VIOLATIONS'] == 0
    assert lines == [
        'SKIP 801 Venn 801 no-audiobook',
        f'REROOT 802 Venn 802 root={MEADOW} path-cleared',
        f'CONFLICT 803 Venn 803 files={MEADOW} tags={ESTUARY} root={SHADOW}',
        f'ROUTE 804 Venn 804 root={CROSSING}',
        f'DEFER-MOVE 805 Venn 805 root={ESTUARY} files=2',
        'SKIP 807 Venn 807 untagged',
        f'REROOT 808 Venn 808 root={ESTUARY} path-cleared',
        'SKIP 810 Venn 810 untagged',
    ]
    assert not client.puts
    assert {line.split()[1] for line in invoke('diff', '-v')[1] if line.startswith('OK ')} == {'806', '809'}


@pytest.mark.parametrize(('tags', 'expected'), [
    ((), 'HOLD'), ((841,), MEADOW), ((842,), ESTUARY), ((841, 842, 843), CROSSING),
    ((841, 843), CROSSING), ((841, 842), 'CONFLICT'), ((843,), 'CONFLICT'), ((899,), 'HOLD'), ((844,), 'HOLD'),
    ((841, 899), MEADOW),
])
def test_author_roots_tag_choice(run, tags, expected):
    invoke, client, _, _, _ = run
    client.authors[801] = author(801, f'{SHADOW}/quarantine/Missing', tags)
    _, lines, _ = invoke('diff')
    if expected.startswith('/'):
        assert lines == [f'ROUTE 801 Venn 801 root={expected}']
    else:
        assert len(lines) == 1 and lines[0].startswith(f'{expected} 801 Venn 801 ')


def test_author_roots_tied_tags_conflict_with_single_shelf_evidence(run):
    invoke, client, _, _, _ = run
    client.authors[801] = author(801, f'{MEADOW}/Pressing', tags=(841, 842))
    rc, lines, _ = invoke('diff')
    assert rc == 1
    assert lines == [f'CONFLICT 801 Venn 801 files={MEADOW} tags=tied-or-unknown root={SHADOW}']


def test_author_roots_refuses_missing_exact_live_shelf(run):
    invoke, client, _, backup, _ = run
    client.roots[3]['path'] += '/'
    client.authors[801] = author(801, f'{ORCHARD}/Pressing')
    rc, lines, _ = invoke('apply', '--yes', '--backup', str(backup))
    assert rc == 4 and any(CROSSING in line for line in lines)
    assert not client.puts and not backup.exists()


def test_author_roots_planning_progress_counts_only(run):
    invoke, client, _, _, _ = run
    client.authors = {aid: author(aid) for aid in range(801, 1019)}
    rc, _, summary = invoke('diff', expected_progress=('Planned 100 authors', 'Planned 200 authors'))
    assert rc == 0 and summary['counts'] == {'SKIP': 218}


def test_author_roots_combines_all_evidence_and_applies_hold_without_moves(run):
    invoke, client, _, backup, _ = run
    hold = '/fixture-depot/hold'
    client.roots.append({'path': hold, 'folderType': 1})
    client.authors = {a['id']: a for a in [
        author(801, primary=f'{MEADOW}/Pressing', root=MEADOW),
        author(802, f'{MEADOW}/Pressing 2', primary=f'{ESTUARY}/Pressing 2'),
        author(803, f'{SHADOW}/quarantine/Missing', (844,)),
        author(804, f'{SHADOW}/Venn 804', (844,)),
        author(805, f'{ORCHARD}/Pressing', (841,)),
        author(806, root=MEADOW, primary=f'{SHADOW}/Old'),
        author(807, root=SHADOW),
    ]}
    client.bookfiles = {802: [f'{MEADOW}/Pressing 2/coil.m4b', f'{CROSSING}/Title/coil.m4b'],
                        805: [f'{ORCHARD}/Pressing/coil.m4b'],
                        806: [f'{MEADOW}/Title/coil.m4b'],
                        807: [f'{ESTUARY}/Title/coil.m4b']}
    rc, lines, summary = invoke('apply', '--yes', '--backup', str(backup), '--hold-root', hold)
    assert rc == 0 and summary['written'] == 6 and summary['INVARIANT-VIOLATIONS'] == 0
    assert lines[0].startswith('REROOT 801 ')
    assert lines[1] == f'CONFLICT 802 Venn 802 files={MEADOW},{CROSSING},{ESTUARY} tags=none root={hold}'
    assert lines[2].startswith('HOLD 803 ')
    assert lines[3] == 'SKIP 804 Venn 804 untagged'
    assert lines[4] == f'CONFLICT 805 Venn 805 files={ORCHARD} tags={MEADOW} root={hold}'
    assert lines[5].startswith('REROOT 806 ')
    assert lines[6].startswith('REROOT 807 ')
    destinations = {body['id']: body['audiobookRootFolderPath'] for _, body in client.puts}
    assert destinations == {801: MEADOW, 802: hold, 803: hold, 805: hold, 806: MEADOW, 807: ESTUARY}
    assert all(path.endswith('moveFiles=false') and body['audiobookPath'] == ''
               and body['path'] == f"{destinations[body['id']]}/Venn {body['id']}"
               for path, body in client.puts)
    assert invoke('diff', '--hold-root', hold)[0] == 0


def test_author_roots_filters_ebook_roots_and_requires_live_hold(run):
    invoke, client, _, backup, desired = run
    desired.write_text(json.dumps(dict(DESIRED, rootfolder=[
        {'name': 'Ebooks', 'path': '/fixture-depot/ebooks', 'folderType': 2}, *SHELVES])))
    client.authors[801] = author(801, tags=(841, 842, 843))
    assert invoke('diff')[1] == [f'ROUTE 801 Venn 801 root={CROSSING}']
    rc, lines, _ = invoke('apply', '--yes', '--backup', str(backup), '--hold-root', '/fixture-depot/hold')
    assert rc == 4 and any('hold root' in line for line in lines)
    assert not client.puts and not backup.exists()


@pytest.mark.parametrize('selection', [(), ('--author-id', '804'), ('--limit', '1')])
def test_author_roots_collisions_block_writes_and_count_in_invariant(run, selection):
    invoke, client, _, backup, _ = run
    client.authors = {801: dict(author(801, f'{ORCHARD}/Pressing'), authorName='J: K'),
                      802: dict(author(802, f'{ORCHARD}/J - K', root=ORCHARD), authorName='J - K'),
                      803: dict(author(803, tags=(842,)), authorName='J: K'),
                      804: author(804, f'{MEADOW}/Pressing')}
    client.bookfiles[802] = []
    # Venn 802 has a distinct would-be destination and owns author 801's destination now.
    client.authors[802]['authorNameLastFirst'] = 'U, J'
    client.authors[802]['audiobookTags'] = [841]
    client.authors[803]['path'] = f'{ESTUARY}/Pressing'
    client.authors[805] = dict(author(805, tags=(842,)), authorName='J - K', authorNameLastFirst='J - K')
    rc, lines, summary = invoke('diff')
    assert rc == 1 and summary['INVARIANT-VIOLATIONS'] == 4
    assert {line.split()[1] for line in lines if line.startswith('COLLISION ')} == {'801', '802', '803', '805'}
    rc, _, summary = invoke('apply', '--yes', '--backup', str(backup), *selection)
    assert summary['INVARIANT-VIOLATIONS'] == 4
    if selection:
        assert rc == 0 and [body['id'] for _, body in client.puts] == [804]
    else:
        assert rc == 4 and not client.puts and not backup.exists()


def test_author_roots_detects_legacy_shadow_folders_and_excluded_root_paths(run):
    invoke, client, shadow, backup, _ = run
    client.authors = {801: author(801, root=ESTUARY, tags=(842,), primary=f'{SHADOW}/First pressing'),
                      802: author(802, f'{SHADOW}/quarantine/Bad', (841,)),
                      803: author(803, f'{SHADOW}/quarantine/Other'),
                      804: author(804, f'{SHADOW}/Venn 804/Book', primary=f'{SHADOW}/Venn 804')}
    for folder in ('First pressing', 'Venn 802', 'Venn 803', 'Venn 804'):
        (shadow / folder).mkdir()
        (shadow / folder / 'coil.m4b').touch()
    _, lines, _ = invoke('diff')
    assert [line.split()[0] for line in lines] == ['DEFER-MOVE', 'DEFER-MOVE', 'HOLD', 'HOLD']
    rc, lines, summary = invoke('apply', '--yes', '--backup', str(backup), '--allow-move')
    assert rc == 0 and summary['written'] == 3
    assert [line.split()[0] for line in lines[:4]] == ['MOVE', 'DEFER-MOVE', 'HOLD', 'HOLD']
    assert [path for path, _ in client.puts] == [
        'author/801?moveFiles=true', 'author/803?moveFiles=false', 'author/804?moveFiles=false']


def test_author_roots_holds_untagged_author_with_only_excluded_root_bookfile_evidence(run):
    invoke, client, _, backup, _ = run
    client.authors[801] = author(801, primary='/retired-cabinet/Venn 801')
    client.bookfiles[801] = [f'{SHADOW}/quarantine/Pressing/coil.m4b']
    rc, lines, summary = invoke('apply', '--yes', '--backup', str(backup), '--allow-move')
    assert rc == 0 and summary['written'] == 1
    assert lines == [f'HOLD 801 Venn 801 root={SHADOW}']
    [(path, body)] = client.puts
    assert path == 'author/801?moveFiles=false'
    assert body['path'] == f'{SHADOW}/Venn 801'


def test_author_roots_deferred_shelf_release_violates_invariant(run):
    invoke, client, shadow, backup, _ = run
    client.authors[801] = author(801, f'{MEADOW}/Pressing', primary=f'{SHADOW}/First pressing')
    (shadow / 'First pressing').mkdir()
    (shadow / 'First pressing' / 'coil.m4b').touch()
    rc, lines, summary = invoke('apply', '--yes', '--backup', str(backup))
    assert rc == 4 and lines[0].startswith('DEFER-MOVE 801 ')
    assert summary['INVARIANT-VIOLATIONS'] == 1
    rc, _, summary = invoke('apply', '--yes', '--backup', str(backup), '--author-id', '801')
    assert rc == 0 and summary['INVARIANT-VIOLATIONS'] == 1
    assert not client.puts and not backup.exists()
    rc, lines, summary = invoke('apply', '--yes', '--backup', str(backup), '--allow-move')
    assert rc == 0 and lines[0].startswith('MOVE 801 ')
    assert summary['INVARIANT-VIOLATIONS'] == 0 and summary['written'] == 1
    assert client.puts[0][0] == 'author/801?moveFiles=true'


@pytest.mark.parametrize(('field', 'value'), [
    ('authorFolderFormat', '{Author Name}'), ('replaceIllegalCharacters', 'false'),
    ('colonReplacementFormat', 5), ('colonReplacementFormat', False),
])
def test_author_roots_refuses_incompatible_live_naming(run, field, value):
    invoke, client, _, backup, _ = run
    client.naming[field] = value
    client.authors[801] = author(801, f'{ORCHARD}/Pressing')
    for args in (('diff',), ('apply', '--yes', '--backup', str(backup))):
        rc, lines, _ = invoke(*args)
        assert rc == 4 and any(field in line for line in lines)
    assert not client.puts and not backup.exists()


def test_author_roots_collision_with_already_correct_author_blocks_both(run):
    invoke, client, _, backup, _ = run
    client.authors[801] = author(801, f'{MEADOW}/Venn 801', root=MEADOW)
    client.authors[802] = dict(author(802, tags=(841,)), authorName='Venn 801')
    rc, lines, summary = invoke('apply', '--yes', '--backup', str(backup), '--limit', '1')
    assert rc == 0 and summary['INVARIANT-VIOLATIONS'] == 2
    assert [line.split()[:2] for line in lines] == [['COLLISION', '801'], ['COLLISION', '802']]
    assert not client.puts and not backup.exists()
