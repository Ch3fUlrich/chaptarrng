#!/usr/bin/env python3
"""Plan, apply, or roll back audiobook author routing or conflict monitoring."""

import argparse
import json
import math
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.error import HTTPError

from chaptarr_api import SettingsError, connection_settings, redact_key
from chaptarr_author_root_writes import (
    MONITOR_BACKUP_FIELDS, ROOT_SETTING_FIELDS, UNMONITOR, check_monitoring_snapshot,
    preflight_author, preflight_monitoring_change, read_planned_author, save_backup,
    sorted_selected, write_author,
)
from chaptarr_author_routes import (
    AUDIO_PATH, AUTHOR_FIELDS, AUTHOR_FOLDER_FORMAT, BACKUP_FIELDS, COLON_REPLACEMENTS,
    ROOT_FIELD, Plan, RootError, RoutingSettings, audiobook_paths, author_folder,
    containing_shelf, destination_collisions, invariant_violations, load_shelves,
    plan_author, relative_parts, select, valid_root_path,
)
from chaptarr_config import ChaptarrClient as AuthorAccess, read_desired

DEFAULT_RATE = 300  # Leave half of Chaptarr's default per-IP budget for other clients.
RATE_LIMIT_RETRIES = 3


class PacedClient:
    """Space API attempts and honor Chaptarr's rate-limit responses."""

    def __init__(self, client, rate):
        """Initialize pacing from the configured requests per minute."""
        self.client = client
        self.interval = 60 / rate
        self.next_request = time.monotonic()

    def _request(self, call, *args):
        """Pace a read or write, retrying only requests rejected with HTTP 429."""
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            delay = self.next_request - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self.next_request = time.monotonic() + self.interval
            try:
                return call(*args)
            except HTTPError as exc:
                if exc.code != 429 or attempt == RATE_LIMIT_RETRIES:
                    raise
                try:
                    retry_after = int((exc.headers or {}).get('Retry-After', '60'))
                except ValueError:
                    retry_after = 60
                exc.close()
                self.next_request = max(self.next_request,
                                        time.monotonic() + (retry_after if retry_after >= 0 else 60))

    def get_section(self, path):
        """Read a Chaptarr API resource."""
        return self._request(self.client.get_section, path)

    def _write(self, method, path, body):
        """Write through the shared client's payload and confirmation checks."""
        return self._request(self.client._write, method, path, body)


def plan_changes(args, routing, client, live, summary, report):
    """Build the full author plan before narrowing the eligible writes."""
    shelves, hold_root = routing.shelves, routing.hold_root
    if args.action == 'apply':
        missing = [root for root in shelves if live.get(root, {}).get('folderType') not in (0, 1)]
        if missing:
            raise RootError('missing live audiobook shelf roots: ' + ', '.join(missing))
        if live.get(hold_root, {}).get('folderType') not in (0, 1):
            raise RootError(f'missing live audiobook hold root: {hold_root}')
    naming = select(client.get_section('config/naming'),
                    ('authorFolderFormat', 'replaceIllegalCharacters', 'colonReplacementFormat'))
    incompatible = []
    if naming['authorFolderFormat'] != AUTHOR_FOLDER_FORMAT:
        incompatible.append('authorFolderFormat')
    if type(naming['replaceIllegalCharacters']) is not bool:
        incompatible.append('replaceIllegalCharacters')
    colon_format = naming['colonReplacementFormat']
    if type(colon_format) is not int or colon_format not in COLON_REPLACEMENTS:
        incompatible.append('colonReplacementFormat')
    if incompatible:
        raise RootError('unsupported Chaptarr naming settings: ' + ', '.join(incompatible))

    labels = {row['id']: row['label'] for row in client.get_section('tag')}
    mixed = args.action.startswith('mixed-unmonitor-')
    fields = (*AUTHOR_FIELDS, *UNMONITOR) if mixed else AUTHOR_FIELDS
    authors = [select(row, fields) for row in sorted_selected(client.get_section('author'),
                                                              args.author_id if mixed else None)]
    plans = {}
    for count, author in enumerate(authors, 1):
        aid = author['id']
        plans[aid] = plan_author(author, audiobook_paths(client, aid), routing, labels, naming, args.allow_move)
        if count % 100 == 0:
            print(f'Planned {count} authors', file=sys.stderr, flush=True)
    if mixed:
        conflicts = [author for author in authors if plans[author['id']].kind == 'CONFLICT']
        counts = {'CONFLICT': len(conflicts), 'ALREADY-OFF': 0, 'UNMONITOR': 0, 'BLOCKED': 0}
        pending = []
        notes = []
        for author in conflicts:
            aid, root = author['id'], author[ROOT_FIELD]
            inherits = author['audiobookMonitored'] is False and author['audiobookMonitorNewItems'] is None
            root_mode = live[root]['audiobookMonitorNewItems'] if root in live else 'unknown (missing root)'
            if select(author, UNMONITOR) == UNMONITOR or (inherits and root_mode in (None, 'none')):
                detail = f'inherits {root_mode or "unset"} from {root}' if inherits else 'explicit'
                notes.append(f"ALREADY-OFF {aid} {author['authorName']} {detail}")
                counts['ALREADY-OFF'] += 1
                continue
            if args.limit is not None and len(pending) + counts['BLOCKED'] >= args.limit:
                continue
            try:
                if inherits:
                    raise RootError(f'author {aid}: audiobook new items unset and root {root or "<unset>"} '
                                    f'would give {root_mode}; set it explicitly first')
                before = read_planned_author(client, aid, author)
                preflight_monitoring_change(before, UNMONITOR, live)
            except RootError as exc:
                notes.append(f'BLOCKED {exc}')
                counts['BLOCKED'] += 1
                continue
            report(f"UNMONITOR {aid} {author['authorName']} {plans[aid].detail}")
            pending.append((aid, author, UNMONITOR, False))
        for line in notes:
            report(line)
        counts['UNMONITOR'] = summary['pending'] = len(pending)
        summary['counts'] = counts
        if counts['BLOCKED']:
            summary['errors'] = counts['BLOCKED']
        return pending

    collisions = destination_collisions(authors, plans)
    counts = Counter()
    pending = []
    for author in authors:
        aid = author['id']
        if args.author_id and aid not in args.author_id:
            continue
        plan = Plan('COLLISION', 'path=' + ','.join(collisions[aid])) if aid in collisions else plans[aid]
        counts[plan.kind] += 1
        if plan.writes:
            if args.limit is not None and len(pending) >= args.limit:
                continue
            change = {ROOT_FIELD: plan.root, AUDIO_PATH: '', 'path': plan.path}
            pending.append((aid, author, change, plan.kind == 'MOVE'))
        if plan.kind != 'OK' or args.verbose:
            report(f"{plan.kind} {aid} {author['authorName']} {plan.detail}".rstrip())
    violations = invariant_violations(authors, pending, collisions, shelves, naming)
    summary['counts'] = dict(counts)
    summary['INVARIANT-VIOLATIONS'] = violations
    return pending


def run(args, routing, client, summary, report):
    """Plan or restore author paths or monitoring through the paced API client."""
    rollback = args.action == 'rollback'
    mixed = args.action.startswith('mixed-unmonitor-')
    pending = []
    root_fields = ('folderType', 'defaultSyncMonitoredAcrossFormats', *ROOT_SETTING_FIELDS)
    live = {row['path']: select(row, root_fields) for row in client.get_section('rootfolder')}
    if rollback:
        saved = json.loads(args.backup.read_text(encoding='utf-8'))
        rows = sorted_selected(saved, None)
        mixed = any(UNMONITOR.keys() & row.keys() for row in rows)
        if mixed:
            for row in rows:
                if row.keys() != set(MONITOR_BACKUP_FIELDS):
                    raise RootError('invalid monitoring backup')
                check_monitoring_snapshot(row)
        else:
            rollback_shelves = set(routing.shelves)
            rollback_shelves.update(
                path for path in live
                if path != routing.hold_root and len(relative_parts(path, routing.shadow_root)) == 1
            )
        for row in rows:
            if args.author_id and row['id'] not in args.author_id:
                continue
            if mixed:
                pending.append((row['id'], None, select(row, UNMONITOR), False))
                continue
            # Null values are ignored by ApplyChanges. A blank string explicitly clears an override.
            change = {key: row[key] or '' for key in BACKUP_FIELDS if key != 'id'}
            if not change['path']:
                raise RootError(f"author {row['id']} backup has no primary path; native PUT requires one")
            pending.append((row['id'], None, change, False))
    else:
        pending = plan_changes(args, routing, client, live, summary, report)
        violations = summary.get('INVARIANT-VIOLATIONS', 0)
        if args.action == 'mixed-unmonitor-diff':
            return 4 if summary.get('errors') else int(bool(pending))
        if args.action == 'diff':
            return 1 if pending or summary['counts'].get('DEFER-MOVE') or violations else 0
        if mixed and summary.get('errors'):
            return 4
        if not args.yes:
            return 0
        if violations and not (args.author_id or args.limit):
            raise RootError(f'plan leaves {violations} invariant violations')

    if args.limit is not None:
        pending = pending[:args.limit]
    writes = []
    for aid, planned, change, move in pending:
        before = read_planned_author(client, aid, planned)
        if mixed:
            if select(before, UNMONITOR) == change:
                continue
            preflight_monitoring_change(before, change, live, rollback)
        else:
            preflight_author(before, change, move, live)
        writes.append((before, change, move))
    if writes and not rollback:
        backup_fields = MONITOR_BACKUP_FIELDS if mixed else BACKUP_FIELDS
        save_backup(args.backup, [select(before, backup_fields) for before, _, _ in writes])
        if mixed:
            report(f'BACKUP {args.backup}')

    if rollback and not args.yes:
        for before, _, _ in writes:
            report(f"ROLLBACK {before['id']} {before['authorName']}")
        return 0

    for index, (before, change, move) in enumerate(writes):
        if index and args.sleep:
            time.sleep(args.sleep)
        if index or mixed:
            current = select(client.get_section(f"author/{before['id']}"), before)
            if current != before:
                raise RootError(f"author {before['id']} changed after the backup; rerun the diff")
        if rollback:
            report(f"ROLLBACK {before['id']} {before['authorName']}")
            if (not mixed and relative_parts(change['path'], routing.shadow_root)
                    and not containing_shelf(change['path'], (*rollback_shelves, *routing.excluded_roots))
                    and containing_shelf(before['path'], rollback_shelves)):
                report(f"NOTICE {before['id']} rollback leaves any transferred files at {before['path']}")
        mismatch = write_author(client, before, change, move, rollback, report)
        if mismatch:
            report(f"VERIFY-FAILED {before['id']} {before['authorName']} fields={','.join(mismatch)}")
            return 3
        summary['written'] += 1
    return 0



def routing_settings(args):
    """Validate path settings and load the caller's shelf map."""
    if not valid_root_path(args.shadow_root):
        raise SettingsError('--shadow-root must be a normalized absolute path')
    if any(not valid_root_path(path) for path in args.excluded_root):
        raise SettingsError('--excluded-root must be a normalized absolute path')
    if not args.shadow_dir.is_dir():
        raise SettingsError('--shadow-dir must be an existing directory')
    try:
        shelves = load_shelves(read_desired(args.desired), args.shadow_root)
    except RootError as exc:
        raise SettingsError(str(exc)) from exc
    if not valid_root_path(args.hold_root) or containing_shelf(args.hold_root, shelves):
        raise SettingsError('--hold-root must be an absolute path outside the audiobook shelves')
    if any(containing_shelf(path, args.excluded_root) for path in (args.shadow_root, args.hold_root, *shelves)):
        raise SettingsError('--excluded-root must not contain --shadow-root, --hold-root or an audiobook shelf')
    tags = frozenset().union(*shelves.values())
    return RoutingSettings(shelves, tags, args.shadow_root, args.shadow_dir,
                           args.hold_root, tuple(args.excluded_root))


def main(argv=None):
    """Parse settings, then run the paced plan or guarded write."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', nargs='?', default='diff',
                        choices=('diff', 'apply', 'rollback', 'mixed-unmonitor-diff', 'mixed-unmonitor-apply'))
    parser.add_argument('--keys-file', type=Path, help='private JSON with CHAPTARR_API')
    parser.add_argument('--url')
    parser.add_argument('--desired', required=True, type=Path, help='JSON with the four desired audiobook shelves')
    parser.add_argument('--shadow-root', required=True, help='Chaptarr path that contains the four shelves')
    parser.add_argument('--shadow-dir', required=True, type=Path, help='local directory backing --shadow-root')
    parser.add_argument('--hold-root', required=True, help='live audiobook root for ambiguous authors')
    parser.add_argument('--excluded-root', action='append', default=[],
                        help='legacy media root that signals a hold and is excluded from shadow scans')
    parser.add_argument('--yes', action='store_true')
    parser.add_argument('--backup', type=Path)
    parser.add_argument('--allow-move', action='store_true')
    parser.add_argument('--limit', type=int)
    parser.add_argument('--author-id', type=int, action='append')
    parser.add_argument('--sleep', type=float, default=0, help='seconds between writes')
    parser.add_argument('--rate', type=int, default=DEFAULT_RATE,
                        help='maximum API requests per minute (default: %(default)s)')
    parser.add_argument('-v', '--verbose', action='store_true')
    args = parser.parse_args(argv)
    summary = {'action': args.action, 'written': 0}
    key = ''

    def report(line):
        """Print the planned or verified result without the API key."""
        print(redact_key(line, key))

    try:
        url, api_key, _ = connection_settings(args.url, args.keys_file)
        key = api_key.strip()
        allow_write = args.action in ('apply', 'mixed-unmonitor-apply', 'rollback') and args.yes
        if (allow_write or args.action == 'rollback') and not args.backup:
            raise SettingsError('--backup FILE is required for confirmed apply or rollback')
        if (args.limit is not None and args.limit < 1) or not math.isfinite(args.sleep) or args.sleep < 0:
            raise RootError('--limit must be positive and --sleep must be finite and non-negative')
        if args.rate < 1:
            raise RootError('--rate must be positive')
        routing = routing_settings(args)
        client = AuthorAccess(url, key, allow_write=allow_write)
        result = run(args, routing, PacedClient(client, args.rate), summary, report)
    except SettingsError as exc:
        print(f'ERROR {exc}', file=sys.stderr)
        summary['errors'] = 1
        result = 2
    except Exception as exc:
        if isinstance(exc, RootError):
            detail = str(exc)
        elif isinstance(exc, HTTPError):
            detail = f'Chaptarr API HTTP {exc.code}'
        else:
            detail = type(exc).__name__
        report(f'ERROR {detail}')
        summary['errors'] = 1
        result = 4
    print(json.dumps(summary, sort_keys=True))
    return result


if __name__ == '__main__':
    sys.exit(main())
