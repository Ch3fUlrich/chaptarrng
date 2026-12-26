"""Regression tests for the Chaptarr author routing CLI."""
import io
import json
import urllib.request
from urllib.error import HTTPError

import pytest

from chaptarr_author_roots_test_support import (
    DESIRED, ORCHARD, EXTRA_SECRET, KEY, NAMING, SHADOW, URL, FakeClient, author, fake_clock, run,
)

@pytest.mark.parametrize(('rate_args', 'interval'), [((), 0.2), (('--rate', '120'), 0.5)])
def test_author_roots_uses_native_http_routes(tmp_path, monkeypatch, capsys, fake_clock, rate_args, interval):
    import chaptarr_author_roots as script

    desired = tmp_path / 'wanted-fixture.json'
    desired.write_text(json.dumps(DESIRED))
    keys = tmp_path / 'credentials-fixture.json'
    keys.write_text(json.dumps({'CHAPTARR_API': KEY}))
    current = author(801, f'{ORCHARD}/Pressing')
    requests = []
    request_times = []

    def handle(request, timeout):
        assert request.get_header('X-api-key') == KEY
        path = request.full_url.removeprefix('http://catalogue-fixture.example.invalid')
        requests.append((request.method, path))
        request_times.append(fake_clock.monotonic())
        if request.method == 'PUT':
            changes = json.loads(request.data)
            assert 'apiSecret' not in changes and not any(key.startswith('ebook') for key in changes)
            assert changes['audiobookPath'] == ''
            current.update(changes, audiobookPath=changes['path'])
            return io.BytesIO(b'1')
        payload = {'/api/v1/rootfolder': FakeClient().roots, '/api/v1/tag': [],
                   '/api/v1/config/naming': NAMING, '/api/v1/author': [current],
                   '/api/v1/bookfile?authorId=801&mediaType=audiobook': [
                       {'path': f'{ORCHARD}/Pressing/coil.m4b', 'apiSecret': EXTRA_SECRET}],
                   '/api/v1/author/801': current}[path]
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setenv('CHAPTARR_URL', URL)
    monkeypatch.setattr(urllib.request, 'urlopen', handle)
    rc = script.main(['apply', '--yes', '--backup', str(tmp_path / 'snapshot-fixture.json'),
                      '--shadow-root', SHADOW, '--shadow-dir', str(tmp_path), '--hold-root', SHADOW,
                      '--desired', str(desired), '--keys-file', str(keys), *rate_args])
    assert rc == 0
    assert set(requests[:-3]) == {('GET', f'/api/v1/{path}') for path in
                                  ('rootfolder', 'config/naming', 'tag', 'author',
                                   'bookfile?authorId=801&mediaType=audiobook')}
    assert requests[-3:] == [('GET', '/api/v1/author/801'), ('PUT', '/api/v1/author/801?moveFiles=false'),
                             ('GET', '/api/v1/author/801')]
    assert request_times == pytest.approx([index * interval for index in range(len(requests))])
    out = capsys.readouterr().out
    assert KEY not in out and EXTRA_SECRET not in out


@pytest.mark.parametrize(('failures', 'retry_after', 'expected_times'), [
    (1, None, [0, 60]), (1, '7', [0, 7]), (4, None, [0, 60, 120, 180]),
])
def test_author_roots_retries_http_429(run, fake_clock, failures, retry_after, expected_times):
    invoke, client, _, _, _ = run
    request_times = []
    get_section = client.get_section

    def throttled(path):
        if path == 'rootfolder':
            request_times.append(fake_clock.monotonic())
            if len(request_times) <= failures:
                headers = {} if retry_after is None else {'Retry-After': retry_after}
                raise HTTPError('http://catalogue-fixture.example.invalid', 429, KEY, headers, io.BytesIO(EXTRA_SECRET.encode()))
        return get_section(path)

    client.get_section = throttled
    rc, lines, _ = invoke('diff')
    assert request_times == expected_times
    if failures == 4:
        assert (rc, lines) == (4, ['ERROR Chaptarr API HTTP 429'])
        assert not client.gets
    else:
        assert (rc, lines) == (0, [])


def test_author_roots_http_error_with_secret_body_is_redacted(run):
    invoke, client, _, backup, _ = run
    client.authors[801] = author(801, f'{ORCHARD}/Pressing')
    get_section = client.get_section

    def broken(path):
        if path.startswith('bookfile?'):
            raise HTTPError('http://catalogue-fixture.example.invalid', 500, KEY, {}, io.BytesIO(EXTRA_SECRET.encode()))
        return get_section(path)

    client.get_section = broken
    assert invoke('apply', '--yes', '--backup', str(backup))[:2] == (4, ['ERROR Chaptarr API HTTP 500'])
    assert not client.puts and not backup.exists()
