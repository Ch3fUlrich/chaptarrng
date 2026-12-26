"""Plan audiobook author routes from API and local file evidence."""
import os
import posixpath
import re
import stat
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT_FIELD = 'audiobookRootFolderPath'
AUDIO_PATH = 'audiobookPath'
BACKUP_FIELDS = ('id', ROOT_FIELD, AUDIO_PATH, 'path')
AUTHOR_FIELDS = (*BACKUP_FIELDS, 'authorName', 'authorNameLastFirst', 'audiobookTags')
AUTHOR_FOLDER_FORMAT = '{Author NameFirstLast}'
SMART_COLON = 4
COLON_REPLACEMENTS = {0: '', 1: '-', 2: ' -', 3: ' - ', SMART_COLON: '-'}
ILLEGAL_REPLACEMENTS = {'\\': '+', '/': '+', '<': '', '>': '', '?': '!', '*': '-', '|': '', '"': ''}

class RootError(Exception):
    """An error with a message assembled from selected fields."""


@dataclass(frozen=True)
class Plan:
    kind: str
    detail: str = ''
    root: str = ''
    path: str = ''

    @property
    def writes(self):
        """Identify plans that can submit an author update."""
        return bool(self.path) and self.kind != 'DEFER-MOVE'


def select(row, fields):
    """Project an API row onto the selected fields."""
    return {field: row.get(field) for field in fields}


def relative_parts(path, root):
    """Return a strict descendant's components, or an empty tuple."""
    parent, child = PurePosixPath(root), PurePosixPath(path or '')
    if child.is_relative_to(parent) and '..' not in child.parts:
        return child.relative_to(parent).parts
    return ()


@dataclass(frozen=True)
class RoutingSettings:
    """Caller-supplied roots and tag rules for a routing plan."""

    shelves: dict[str, frozenset[str]]
    tags: frozenset[str]
    shadow_root: str
    shadow_dir: Path
    hold_root: str
    excluded_roots: tuple[str, ...]


def load_shelves(desired, shadow_root):
    """Read exactly four direct child audiobook shelves from desired state."""
    rows = desired.get('rootfolder')
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise RootError('expected a rootfolder array in --desired')
    shelves = {}
    for row in rows:
        if row.get('folderType') != 1:
            continue
        root, tags = row.get('path'), row.get('audiobookTags')
        if (not isinstance(root, str) or not valid_root_path(root)
                or len(relative_parts(root, shadow_root)) != 1 or root in shelves
                or not isinstance(tags, list)
                or any(not isinstance(tag, str) or not tag for tag in tags)):
            raise RootError('invalid desired audiobook shelf entry')
        shelves[root] = frozenset(tags)
    if len(shelves) != 4:
        raise RootError('expected four desired audiobook shelves')
    return shelves


def valid_root_path(path):
    """Check that an API root path is absolute and already normalized."""
    return path.startswith('/') and path != '/' and posixpath.normpath(path) == path


def tag_shelf(shelves, author_tags):
    """Find the unique most specific shelf covering the configured tags."""
    matches = {root: tags for root, tags in shelves.items() if tags <= author_tags}
    if not matches or author_tags != set().union(*matches.values()):
        return None
    best = max(map(len, matches.values()))
    winners = [root for root, tags in matches.items() if len(tags) == best]
    return winners[0] if len(winners) == 1 else None


def to_last_first(name):
    """Mirror Chaptarr's name fallback when NameLastFirst is blank."""
    brackets = dict(zip('([{', ')]}'))
    depth = dict.fromkeys(brackets.values(), 0)
    unbracketed = []
    for char in name:
        if char in brackets:
            depth[brackets[char]] += 1
        elif char in depth:
            depth[char] = max(0, depth[char] - 1)
        elif not any(depth.values()):
            unbracketed.append(char)
    tokens = re.split(r'\s', ''.join(unbracketed).strip())
    lower = [token.lower() for token in tokens]
    copywords = {'agency', 'corporation', 'company', 'co.', 'council', 'committee',
                 'inc.', 'institute', 'national', 'society', 'club', 'team'}
    surname_prefixes = {'da', 'de', 'di', 'la', 'le', 'van', 'von'}
    if len(tokens) < 2 or copywords.intersection(lower) or (len(tokens) == 2 and lower[0] in surname_prefixes):
        return name
    prefixes = {'mr', 'mr.', 'mrs', 'mrs.', 'ms', 'ms.', 'dr', 'dr.', 'prof', 'prof.'}
    suffixes = {'jr', 'sr', 'inc', 'ph.d', 'phd', 'md', 'm.d', 'i', 'ii', 'iii', 'iv', 'junior', 'senior'}
    first = next((i for i, token in enumerate(lower) if token not in prefixes), len(tokens))
    last = next((i for i in range(len(tokens) - 1, first - 1, -1) if lower[i] not in suffixes), -1)
    if last < first:
        return name
    suffix = ' '.join(tokens[last + 1:])
    surname = tokens[last]
    if last > first and lower[last - 1] in surname_prefixes:
        last -= 1
        surname = f'{tokens[last]} {surname}'
    if last > first:
        surname += ','
    ordered = [surname, *tokens[first:last]]
    if suffix.strip():
        ordered.append(suffix)
    return ' '.join(ordered)


def clean_file_name(name, colon_format, replace_illegal):
    """Mirror CleanFileName in Chaptarr's FileNameBuilder."""
    if replace_illegal and colon_format == SMART_COLON:
        name = name.replace(': ', ' - ')
    name = name.replace(':', COLON_REPLACEMENTS[colon_format] if replace_illegal else '')
    replacements = ILLEGAL_REPLACEMENTS if replace_illegal else dict.fromkeys(ILLEGAL_REPLACEMENTS)
    return name.translate(str.maketrans(replacements)).lstrip(' .').rstrip(' ')


def author_folder(author, naming):
    """Compute the single directory for the {Author NameFirstLast} format."""
    name = (author['authorName'] or '').strip()
    last_first = author['authorNameLastFirst'] or ''
    surname, comma, given = (last_first if last_first.strip() else to_last_first(name)).partition(',')
    if name and comma and surname.strip() and given:
        tokens = [token for token in given.strip().split(' ') if token]
        initials = []
        for token in tokens[1:]:
            segments = re.findall(r'[^\W_]+', token)
            if segments and all(len(segment) == 1 for segment in segments):
                initials.append(token)
        name = ' '.join((*tokens[:1], *initials, surname.strip()))
    name = clean_file_name(name, naming['colonReplacementFormat'], naming['replaceIllegalCharacters'])
    # Chaptarr's CleanFolderName collapses repeated separators and trims spaces and dots.
    name = re.sub(r'([- ._])\1+', r'\1', name).strip(' .')
    if not name or any(ord(char) < 32 for char in name) or len(name.encode()) > 240:
        raise RootError('author name cannot be used as a single folder')
    return name


def count_files(folder):
    """Inspect a local author directory without following directory symlinks."""
    def unreadable(error):
        raise error

    try:
        mode = folder.lstat().st_mode
    except FileNotFoundError:
        return 0
    if stat.S_ISLNK(mode):
        raise RootError('shadow author path is a symlink')
    if not stat.S_ISDIR(mode):
        return 0
    return sum(len(files) for _, _, files in os.walk(folder, onerror=unreadable))


def containing_shelf(path, shelves):
    """Find the first configured root containing the path."""
    path = posixpath.normpath(path or '')
    return next((root for root in shelves if path == root or relative_parts(path, root)), None)


def shadow_sources(author, folder, routing):
    """Inspect known author names and the first segment of either legacy shadow path."""
    names = {folder, author['authorName']}
    excluded = routing.excluded_roots
    if routing.hold_root != routing.shadow_root:
        excluded = (*excluded, routing.hold_root)
    reserved_roots = (*excluded, *routing.shelves)
    for path in (author[AUDIO_PATH], author['path']):
        if not containing_shelf(path, excluded):
            names.update(relative_parts(path, routing.shadow_root)[:1])
    reserved = {parts[0] for root in reserved_roots
                if len(parts := relative_parts(root, routing.shadow_root)) == 1}
    files = {}
    for name in sorted(name for name in names - reserved if relative_parts(name, '.') == (name,)):
        count = count_files(routing.shadow_dir / name)
        if count:
            files[f'{routing.shadow_root}/{name}'] = count
    return files


def routing_plan(author, kind, detail, root, path):
    """Suppress writes when the author already has the desired path."""
    if author[ROOT_FIELD] == root and author['path'] == path and (author[AUDIO_PATH] or '') in ('', path):
        return Plan(kind, detail) if kind in ('HOLD', 'CONFLICT') else Plan('OK')
    return Plan(kind, detail, root, path)


def plan_author(author, book_paths, routing, labels, naming, allow_move):
    """Determine the author's route from its audiobook paths, tags and shadow files."""
    root, audio, primary = (author[key] for key in (ROOT_FIELD, AUDIO_PATH, 'path'))
    paths = (*book_paths, audio, primary)
    shelves, hold_root = routing.shelves, routing.hold_root
    evidence = {containing_shelf(path, shelves) for path in paths} - {None}
    excluded = any(containing_shelf(path, routing.excluded_roots) for path in paths)
    if not (root or audio or book_paths or evidence or excluded):
        return Plan('SKIP', 'no-audiobook')

    tags = {labels.get(tag_id) for tag_id in author['audiobookTags'] or []} & routing.tags
    tag_target = tag_shelf(shelves, tags) if tags else None
    shelf = next(iter(evidence)) if len(evidence) == 1 else None
    target = shelf or tag_target
    folder = author_folder(author, naming)
    if (len(evidence) > 1 or (tags and (not tag_target or (shelf and tag_target != shelf)))):
        tag_detail = tag_target or ('tied-or-unknown' if tags else 'none')
        detail = f"files={','.join(sorted(evidence)) or 'none'} tags={tag_detail} root={hold_root}"
        return routing_plan(author, 'CONFLICT', detail, hold_root, f'{hold_root}/{folder}')

    sources = shadow_sources(author, folder, routing)
    if not target:
        if sources or excluded:
            return routing_plan(author, 'HOLD', f'root={hold_root}', hold_root, f'{hold_root}/{folder}')
        return Plan('SKIP', 'untagged')

    destination = f'{target}/{folder}'
    if sources:
        detail = f'root={target} files={sum(sources.values())}'
        if allow_move and set(sources) == {primary}:
            return Plan('MOVE', detail, target, destination)
        reason = ' move-source-is-not-unique-primary-shadow-folder' if allow_move else ''
        return Plan('DEFER-MOVE', detail + reason, target, destination)
    kind, detail = ('REROOT', f'root={target} path-cleared') if shelf else ('ROUTE', f'root={target}')
    return routing_plan(author, kind, detail, target, destination)


def audiobook_paths(client, aid):
    """Read and validate the native audiobook file paths for an author."""
    rows = client.get_section(f'bookfile?authorId={aid}&mediaType=audiobook')
    if not isinstance(rows, list):
        raise RootError(f'author {aid} has an invalid audiobook file list')
    paths = [row.get('path') for row in rows]
    if any(not isinstance(path, str) or not path.startswith('/') for path in paths):
        raise RootError(f'author {aid} has an invalid audiobook file path')
    return paths


def destination_collisions(authors, plans):
    """Check proposed destinations against other proposals and currently occupied paths."""
    occupants = defaultdict(set)
    destinations = set()
    for author in authors:
        aid = author['id']
        path = plans[aid].path
        if path:
            destinations.add(path)
            occupants[path].add(aid)
        for current in (author['path'], author[AUDIO_PATH]):
            if current:
                occupants[posixpath.normpath(current)].add(aid)
    collisions = defaultdict(list)
    for path in sorted(destinations):
        if len(occupants[path]) > 1:
            for aid in occupants[path]:
                collisions[aid].append(path)
    return collisions


def invariant_violations(authors, pending, collisions, shelves, naming):
    """Count authors with a duplicate destination or a noncanonical shelf path."""
    violations = set(collisions)
    changes = {aid: change for aid, _, change, _ in pending}
    for author in authors:
        aid = author['id']
        routing = changes.get(aid, author)
        for path in (routing['path'], routing[AUDIO_PATH]):
            shelf = containing_shelf(path, shelves)
            if shelf and path != f'{shelf}/{author_folder(author, naming)}':
                violations.add(aid)
    return len(violations)
