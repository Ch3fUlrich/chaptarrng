"""Preflight, back up, and verify author routing and monitoring writes."""
import json
import os

from chaptarr_author_routes import (
    AUDIO_PATH, AUTHOR_FIELDS, BACKUP_FIELDS, ROOT_FIELD, RootError, relative_parts, select,
)

UNMONITOR = {'audiobookMonitored': False, 'audiobookMonitorNewItems': 'none'}
MONITOR_BACKUP_FIELDS = ('id', *UNMONITOR)
PASSTHROUGH_FIELDS = ('audiobookQualityProfileId', 'audiobookTags', 'lastSelectedMediaType')
PRESERVE_FIELDS = (*PASSTHROUGH_FIELDS, 'ebookQualityProfileId', 'ebookTags',
                   'qualityProfileId', 'ebookRootFolderPath', 'ebookPath',
                   'audiobookMetadataProfileId', 'ebookMetadataProfileId', 'audiobookMonitored',
                   'audiobookMonitorNewItems', 'ebookMonitored', 'ebookMonitorNewItems',
                   'syncMonitoredAcrossFormats')
ROOT_SETTING_FIELDS = tuple(f'{media}{setting}' for media in ('audiobook', 'ebook')
                            for setting in ('QualityProfileId', 'MetadataProfileId', 'Monitored', 'MonitorNewItems'))


def save_backup(path, records):
    """Create an owner-only backup without replacing an earlier snapshot."""
    # Exclusive creation preserves the original snapshot if a path is reused.
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as out:
        os.fchmod(out.fileno(), 0o600)
        json.dump(records, out, indent=2)
        out.write('\n')
        out.flush()
        os.fsync(out.fileno())


def sorted_selected(rows, ids):
    """Validate identities and return selected authors in ID order."""
    if not isinstance(rows, list) or any(type(row.get('id')) is not int or row['id'] <= 0 for row in rows):
        raise RootError('invalid author list')
    if len({row['id'] for row in rows}) != len(rows):
        raise RootError('duplicate author id')
    return sorted((row for row in rows if not ids or row['id'] in ids), key=lambda row: row['id'])


def preserved_value(author, key):
    """Compare tags by membership and other protected fields by value."""
    value = author.get(key)
    return set(value or ()) if key.endswith('Tags') else value


def preflight_author(before, change, move, live):
    """Reject writes where native path repair or root defaults would affect other settings."""
    audio_root = change.get(ROOT_FIELD, before[ROOT_FIELD])
    ebook_root, ebook_path = before['ebookRootFolderPath'], before['ebookPath']
    affected = []
    audio_settings, ebook_settings = live.get(audio_root, {}), live.get(ebook_root, {})
    for key in ROOT_SETTING_FIELDS:
        if key in change:
            continue
        defaults = audio_settings if key.startswith('audiobook') else ebook_settings
        default = defaults.get(key)
        if key.endswith('ProfileId'):
            if not (before[key] or 0) > 0 and (default or 0) > 0:
                affected.append(key)
        elif before[key] is None and default is not None:
            affected.append(key)

    if ebook_root and (ebook_root == audio_root or not relative_parts(ebook_path, ebook_root)
                       or any(ebook_path and (path == ebook_path or relative_parts(path, ebook_path))
                              for path in live)):
        affected.append('ebookPath')
    if move and ebook_path and (ebook_path == before['path'] or relative_parts(ebook_path, before['path'])):
        affected.append('ebookPath')

    if ebook_settings.get('folderType') in (0, 2):
        was_eligible = live.get(before[ROOT_FIELD], {}).get('folderType') in (0, 1)
        eligible = audio_settings.get('folderType') in (0, 1)
        defaults = {root.get('defaultSyncMonitoredAcrossFormats')
                    for root in (audio_settings, ebook_settings)} - {None}
        if ((eligible and not was_eligible and before['syncMonitoredAcrossFormats'] is None and len(defaults) == 1)
                or (was_eligible and not eligible and before['syncMonitoredAcrossFormats'] is True)):
            affected.append('syncMonitoredAcrossFormats')
    if affected:
        raise RootError(f"author {before['id']} would change protected fields: " + ','.join(sorted(set(affected))))


def check_monitoring_snapshot(row):
    """Reject values the author editor cannot restore through its nullable editor fields."""
    if (type(row['audiobookMonitored']) is not bool
            or row['audiobookMonitorNewItems'] not in ('all', 'none', 'new')):
        raise RootError(f"author {row['id']}: the author editor cannot restore unset or invalid audiobook monitoring")


def preflight_monitoring(before, live):
    """Reject audiobook paths that the editor would implicitly repair."""
    aid, root = before['id'], before[ROOT_FIELD]
    if not root:
        raise RootError(f'author {aid} has no configured audiobook root')
    for field in (AUDIO_PATH, 'path'):
        path = before[field]
        if not relative_parts(path, root) or any(candidate == path or relative_parts(candidate, path)
                                                for candidate in live):
            raise RootError(f'author {aid} would change protected fields: {field}')


def preflight_monitoring_change(before, change, live, rollback=False):
    """Check that a monitoring edit can preserve paths and protected settings."""
    if not rollback:
        check_monitoring_snapshot(before)
    preflight_monitoring(before, live)
    preflight_author(before, change, False, live)


def read_planned_author(client, aid, planned):
    """Read the selected detail fields and reject changes since planning."""
    before = select(client.get_section(f'author/{aid}'), (*AUTHOR_FIELDS, *PRESERVE_FIELDS))
    if before['id'] != aid or (planned is not None and select(before, planned) != planned):
        raise RootError(f'author {aid} changed while planning; rerun the diff')
    return before


def write_author(client, before, change, move, rollback, report):
    """Write the selected author settings and return fields that failed verification."""
    aid = before['id']
    endpoint = f'author/{aid}'
    if UNMONITOR.keys() == change.keys():
        # The editor updates per-format monitoring without setting the manual-override flag.
        client._write('PUT', 'author/editor', dict(change, authorIds=[aid]))
        after = select(client.get_section(endpoint), (*BACKUP_FIELDS, *PRESERVE_FIELDS))
        expected = dict(before, **change)
        return [key for key in after if preserved_value(after, key) != preserved_value(expected, key)]

    # Use a narrow update to avoid replaying legacy aggregate monitoring or view fields.
    # Omit legacy qualityProfileId so NormalizeLegacySingleFields cannot overwrite a per-format profile.
    body = {key: before[key] for key in PASSTHROUGH_FIELDS if before.get(key) is not None}
    if 'audiobookQualityProfileId' not in body and before['ebookQualityProfileId'] is not None:
        body['ebookQualityProfileId'] = before['ebookQualityProfileId']
    body.setdefault('audiobookTags', [])
    # Equal, nonempty lists can be the GET projection of a shared legacy tag set.
    if body['audiobookTags'] and set(body['audiobookTags']) == preserved_value(before, 'ebookTags'):
        body['ebookTags'] = before['ebookTags']
    body.update(change, id=aid)
    client._write('PUT', f'{endpoint}?moveFiles={str(move).lower()}', body)
    if move:
        report(f"NOTICE {aid} transfer is asynchronous. Check {change['path']} after it completes.")
    after = select(client.get_section(endpoint), (*BACKUP_FIELDS, *PRESERVE_FIELDS))
    mismatch = []
    for key in BACKUP_FIELDS:
        expected = body[key]
        actual = after[key]
        # EnsureAuthorPaths may fill a cleared override with the submitted primary path.
        if key == AUDIO_PATH and not expected and body[ROOT_FIELD] and actual == body['path']:
            if rollback:
                report(f'WARN {aid} Chaptarr re-derived the blank audiobookPath from path')
            continue
        if (actual or '') != (expected or ''):
            mismatch.append(key)
    mismatch.extend(key for key in PRESERVE_FIELDS
                    if preserved_value(before, key) != preserved_value(after, key))
    return mismatch
