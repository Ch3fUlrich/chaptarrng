"""Regression tests for the Chaptarr author routing CLI."""
import json
import stat

import pytest

from chaptarr_author_roots_test_support import fake_clock, MEADOW, ORCHARD, SHADOW, author, run

def test_author_roots_mixed_unmonitor_diff_apply_and_rollback(run):
    invoke, client, _, backup, _ = run
    fields = {'audiobookMonitored': False, 'audiobookMonitorNewItems': 'none'}
    client.roots = [row for row in client.roots if row['path'] == SHADOW]
    client.authors = {aid: author(aid, f'{SHADOW}/Venn {aid}') for aid in range(801, 805)}
    for aid, monitored, new_items in [(802, True, 'all'), (803, False, 'new'), (804, True, 'new')]:
        client.authors[aid].update(audiobookMonitored=monitored, audiobookMonitorNewItems=new_items)
    for aid in (801, 802, 804):
        client.bookfiles[aid] = [f'{ORCHARD}/Frost Atlas/volume.m4b', f'{MEADOW}/Frost Atlas/volume.m4b']
    client.bookfiles[803] = [f'{ORCHARD}/Frost Atlas/volume.m4b']
    original = {aid: row.copy() for aid, row in client.authors.items()}
    snapshot = [dict(id=aid, **{key: original[aid][key] for key in fields}) for aid in (802, 804)]

    rc, lines, summary = invoke('mixed-unmonitor-diff')
    assert rc == 1 and summary['counts'] == {'CONFLICT': 3, 'ALREADY-OFF': 1, 'UNMONITOR': 2, 'BLOCKED': 0}
    assert [line.split()[:2] for line in lines[:2]] == [['UNMONITOR', '802'], ['UNMONITOR', '804']]
    assert lines[2:] == ['ALREADY-OFF 801 Venn 801 explicit']
    assert invoke('mixed-unmonitor-apply')[0] == 0
    assert not client.puts and not backup.exists()
    assert invoke('mixed-unmonitor-apply', '--yes',
                  expected_progress=('ERROR --backup FILE is required for confirmed apply or rollback',))[0] == 2
    assert not client.puts

    def check_backup():
        assert stat.S_IMODE(backup.stat().st_mode) == 0o600
        assert json.loads(backup.read_text()) == snapshot

    client.before_put = check_backup
    rc, _, summary = invoke('mixed-unmonitor-apply', '--yes', '--backup', str(backup))
    assert rc == 0 and summary['written'] == 2
    assert client.puts == [('author/editor', dict(fields, authorIds=[aid])) for aid in (802, 804)]
    assert client.authors == {**original, **{aid: dict(original[aid], **fields) for aid in (802, 804)}}
    assert all(client.gets.count(f'author/{aid}') >= 2 for aid in (802, 804))
    assert invoke('mixed-unmonitor-diff')[0] == 0
    assert invoke('rollback', '--yes', '--backup', str(backup))[0] == 0
    assert client.authors == original


@pytest.mark.parametrize(('root_mode', 'result', 'rc'), [
    (None, 'ALREADY-OFF 801 Venn 801 inherits unset from ' + SHADOW, 0),
    ('none', 'ALREADY-OFF 801 Venn 801 inherits none from ' + SHADOW, 0),
    ('all', 'BLOCKED author 801: audiobook new items unset and root ' + SHADOW
     + ' would give all; set it explicitly first', 4),
    ('new', 'BLOCKED author 801: audiobook new items unset and root ' + SHADOW
     + ' would give new; set it explicitly first', 4),
    ('missing', 'BLOCKED author 801: audiobook new items unset and root ' + SHADOW
     + ' would give unknown (missing root); set it explicitly first', 4),
])
def test_author_roots_mixed_unmonitor_inheritance(run, root_mode, result, rc):
    invoke, client, _, backup, _ = run
    root = next(row for row in client.roots if row['path'] == SHADOW)
    if root_mode == 'missing':
        client.roots.remove(root)
    else:
        root['audiobookMonitorNewItems'] = root_mode
    original = dict(author(801, f'{SHADOW}/Venn 801'), audiobookMonitorNewItems=None)
    client.authors[801] = original.copy()
    client.bookfiles[801] = [f'{ORCHARD}/Frost Atlas/volume.m4b', f'{MEADOW}/Frost Atlas/volume.m4b']
    if rc == 4:
        client.authors[802] = dict(author(802, f'{SHADOW}/Venn 802'), audiobookMonitored=True)
        client.bookfiles[802] = client.bookfiles[801]
    for action, args in [('diff', ()), ('apply', ('--yes', '--backup', str(backup)))]:
        code, lines, summary = invoke(f'mixed-unmonitor-{action}', *args)
        assert code == rc
        assert lines[-1] == result
        assert len(lines) == 1 + bool(rc)
        if rc:
            assert lines[0].startswith('UNMONITOR 802 ')
        assert summary['counts'] == {'CONFLICT': 1 + bool(rc), 'ALREADY-OFF': int(rc == 0),
                                     'UNMONITOR': int(rc != 0), 'BLOCKED': int(rc != 0)}
        assert summary['written'] == 0 and not client.puts and not backup.exists()
        assert client.authors[801] == original


def test_author_roots_mixed_unmonitor_writes_only_three_pending_conflicts(run):
    invoke, client, _, backup, _ = run
    pending = (807, 841, 915)
    for aid in range(801, 918):
        client.authors[aid] = dict(author(aid, f'{SHADOW}/Venn {aid}'),
                                   audiobookMonitored=aid in pending,
                                   audiobookMonitorNewItems='all' if aid in pending else None)
        client.bookfiles[aid] = [f'{ORCHARD}/Frost Atlas/volume.m4b', f'{MEADOW}/Frost Atlas/volume.m4b']
    progress = ('Planned 100 authors',)
    rc, lines, summary = invoke('mixed-unmonitor-diff', expected_progress=progress)
    assert rc == 1 and summary['pending'] == 3
    assert summary['counts'] == {'CONFLICT': 117, 'ALREADY-OFF': 114, 'UNMONITOR': 3, 'BLOCKED': 0}
    assert [line.split()[:2] for line in lines[:3]] == [['UNMONITOR', str(aid)] for aid in pending]
    assert len(lines) == 117 and all(line.startswith('ALREADY-OFF ') for line in lines[3:])
    assert not client.puts and not backup.exists()

    rc, applied, summary = invoke('mixed-unmonitor-apply', '--yes', '--backup', str(backup),
                                  expected_progress=progress)
    assert rc == 0 and summary['written'] == 3
    assert applied[:-1] == lines
    assert client.puts == [('author/editor', {'authorIds': [aid], 'audiobookMonitored': False,
                                             'audiobookMonitorNewItems': 'none'}) for aid in pending]
    assert json.loads(backup.read_text()) == [
        {'id': aid, 'audiobookMonitored': True, 'audiobookMonitorNewItems': 'all'} for aid in pending]
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600


@pytest.mark.parametrize('before_mode,persist,rc', [(None, True, 4), ('all', False, 3)])
def test_author_roots_mixed_unmonitor_fails_on_unrestorable_or_unverified_write(run, before_mode, persist, rc):
    invoke, client, _, backup, _ = run
    client.authors = {aid: dict(author(aid, f'{SHADOW}/Venn {aid}'), audiobookMonitored=True,
                                audiobookMonitorNewItems=before_mode if aid == 802 else 'new')
                      for aid in (801, 802)}
    client.bookfiles = {aid: [f'{ORCHARD}/Frost Atlas/volume.m4b', f'{MEADOW}/Frost Atlas/volume.m4b'] for aid in (801, 802)}
    client.persist = persist
    result, lines, summary = invoke('mixed-unmonitor-apply', '--yes', '--backup', str(backup))
    assert result == rc and summary['written'] == 0
    if before_mode is None:
        assert any('cannot restore unset' in line for line in lines)
        assert not client.puts and not backup.exists()
    else:
        assert any(line.startswith('VERIFY-FAILED 801 ') for line in lines)
        assert len(client.puts) == 1 and len(json.loads(backup.read_text())) == 2


def test_author_roots_mixed_unmonitor_diff_reports_all_blocked_rows(run):
    invoke, client, _, backup, _ = run
    cases = [
        ({'audiobookMonitorNewItems': None}, 'author 801: the author editor cannot restore unset or invalid audiobook monitoring'),
        ({'audiobookRootFolderPath': None}, 'author 802 has no configured audiobook root'),
        ({'audiobookPath': '/disconnected/Venn 803'}, 'author 803 would change protected fields: audiobookPath'),
        ({'ebookPath': '/disconnected/Venn 804'}, 'author 804 would change protected fields: ebookPath'),
    ]
    for aid, changes in enumerate([changes for changes, _ in cases] + [{}], 801):
        client.authors[aid] = dict(author(aid, f'{SHADOW}/Venn {aid}'), audiobookMonitored=True, **changes)
        client.bookfiles[aid] = [f'{ORCHARD}/Frost Atlas/volume.m4b', f'{MEADOW}/Frost Atlas/volume.m4b']

    rc, lines, summary = invoke('mixed-unmonitor-diff')
    assert rc == 4 and summary['pending'] == 1 and summary['errors'] == len(cases)
    assert lines[0].startswith('UNMONITOR 805 ')
    assert lines[1:] == [f'BLOCKED {reason}' for _, reason in cases]
    assert not client.puts and not backup.exists()

    for aid, (_, reason) in enumerate(cases, 801):
        rc, lines, _ = invoke('mixed-unmonitor-apply', '--author-id', str(aid), '--yes', '--backup', str(backup))
        assert rc == 4 and f'BLOCKED {reason}' in lines
        assert not client.puts and not backup.exists()


@pytest.mark.parametrize(('row', 'reason'), [
    ({'id': 802, 'audiobookMonitored': True}, 'invalid monitoring backup'),
    ({'id': 802, 'audiobookMonitored': True, 'audiobookMonitorNewItems': 'bad'},
     'author 802: the author editor cannot restore unset or invalid audiobook monitoring'),
])
def test_author_roots_rollback_rejects_bad_monitoring_backup(run, row, reason):
    invoke, client, _, backup, _ = run
    client.authors[801] = author(801, f'{SHADOW}/Venn 801')
    backup.write_text(json.dumps([{'id': 801, 'audiobookMonitored': True, 'audiobookMonitorNewItems': 'new'}, row]))
    rc, lines, summary = invoke('rollback', '--yes', '--backup', str(backup))
    assert rc == 4 and lines == [f'ERROR {reason}'] and summary['written'] == 0
    assert client.gets == ['rootfolder'] and not client.puts
