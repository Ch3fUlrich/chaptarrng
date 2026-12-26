"""Synthetic state and a paced CLI harness for author routing tests."""
import json
from pathlib import Path

import pytest

SHADOW = '/fixture-depot/narration'
ORCHARD, MEADOW, ESTUARY, CROSSING = (f'{SHADOW}/{name}' for name in ('birch', 'ash', 'elm', 'cedar'))
EXCLUDED = f'{SHADOW}/quarantine'
URL = 'http://catalogue-fixture.example.invalid'
DESIRED = json.loads(Path(__file__).with_name('chaptarr_config.example.json').read_text(encoding='utf-8'))
# Use a separate routing matrix to exercise empty, partial, and tied tag sets.
SHELVES = [dict(row, audiobookTags=tags) for row, tags in zip(
    DESIRED['rootfolder'], ([], ['amber'], ['silver'], ['amber', 'silver-amber']),
)]
DESIRED['rootfolder'] = SHELVES
NAMING = {'authorFolderFormat': '{Author NameFirstLast}', 'replaceIllegalCharacters': True,
          'colonReplacementFormat': 4}
KEY = 'synthetic-route-api-key'
EXTRA_SECRET = 'synthetic-extra-route-key'
BACKUP_FIELDS = {'id', 'audiobookRootFolderPath', 'audiobookPath', 'path'}


def author(aid, audio='', tags=(), root=SHADOW, primary=None):
    return {'id': aid, 'authorName': f'Venn {aid}', 'path': audio if primary is None else primary,
            'audiobookPath': audio, 'audiobookRootFolderPath': root, 'audiobookTags': list(tags),
            'audiobookQualityProfileId': 873, 'audiobookMetadataProfileId': 874,
            'audiobookMonitored': False, 'audiobookMonitorNewItems': 'none',
            'ebookPath': f'/fixture-depot/ebooks/Venn {aid}', 'ebookRootFolderPath': '/fixture-depot/ebooks',
            'ebookQualityProfileId': 875, 'ebookMetadataProfileId': 876, 'ebookTags': [891],
            'ebookMonitored': True, 'ebookMonitorNewItems': 'all', 'apiSecret': EXTRA_SECRET}


class FakeClient:
    def __init__(self):
        self.authors = {}
        self.roots = [{'path': shelf['path'], 'folderType': 1} for shelf in SHELVES]
        self.roots.append({'path': SHADOW, 'folderType': 1})
        self.naming = dict(NAMING, apiSecret=EXTRA_SECRET)
        self.bookfiles = {}
        self.puts = []
        self.gets = []
        self.persist = True
        self.before_put = lambda: None

    def get_section(self, path):
        self.gets.append(path)
        if path == 'rootfolder':
            return self.roots
        if path == 'config/naming':
            return self.naming
        if path == 'tag':
            return [{'id': i, 'label': label} for i, label in zip((841, 842, 843, 844), ('amber', 'silver', 'silver-amber', 'copper'))]
        if path == 'author':
            return list(self.authors.values())
        if path.startswith('bookfile?'):
            aid, media = path.removeprefix('bookfile?authorId=').split('&')
            assert media == 'mediaType=audiobook'
            return [{'path': path, 'apiSecret': EXTRA_SECRET} for path in self.bookfiles.get(int(aid), [])]
        return dict(self.authors[int(path.split('/')[1])])

    def _write(self, method, path, body):
        assert method == 'PUT'
        self.before_put()
        self.puts.append((path, dict(body)))
        if self.persist:
            if path == 'author/editor':
                [aid] = body['authorIds']
                self.authors[aid].update({key: value for key, value in body.items() if key != 'authorIds'})
                return
            # The native service re-derives a blank AudiobookPath from the supplied primary path.
            if body.get('audiobookPath') == '':
                body = dict(body, audiobookPath=body['path'])
            self.authors[body['id']].update(body)


@pytest.fixture
def fake_clock(monkeypatch):
    import chaptarr_author_roots as script

    class FakeClock:
        now = 0.0

        def monotonic(self):
            return self.now

        def sleep(self, seconds):
            assert seconds >= 0
            self.now += seconds

    clock = FakeClock()
    monkeypatch.setattr(script.time, 'monotonic', clock.monotonic)
    monkeypatch.setattr(script.time, 'sleep', clock.sleep)
    return clock


@pytest.fixture
def run(tmp_path, monkeypatch, capsys, fake_clock):
    import chaptarr_author_roots as script

    desired = tmp_path / 'wanted-fixture.json'
    desired.write_text(json.dumps(DESIRED))
    keys = tmp_path / 'credentials-fixture.json'
    keys.write_text(json.dumps({'CHAPTARR_API': KEY}))
    shadow = tmp_path / 'shadow'
    shadow.mkdir()
    backup = tmp_path / 'snapshot-fixture.json'
    client = FakeClient()

    def connect(url, api_key, **kwargs):
        assert api_key == KEY
        return client

    monkeypatch.setattr(script, 'AuthorAccess', connect)

    def invoke(*args, expected_progress=()):
        rc = script.main(['--keys-file', str(keys), '--desired', str(desired),
                          '--url', URL, '--shadow-root', SHADOW, '--hold-root', SHADOW,
                          '--excluded-root', EXCLUDED, '--shadow-dir', str(shadow), *args])
        output = capsys.readouterr()
        assert KEY not in output.out + output.err
        assert EXTRA_SECRET not in output.out + output.err
        assert output.err.splitlines() == list(expected_progress)
        *lines, summary = output.out.splitlines()
        return rc, lines, json.loads(summary)

    return invoke, client, shadow, backup, desired
