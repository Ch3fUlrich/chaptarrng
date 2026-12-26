"""Read, identify and validate Chaptarr configuration state."""
import os
import json
import posixpath
import re
import urllib.error
from pathlib import PurePosixPath

OPTIONAL_CONFIG_SECTIONS = (
    "config/downloadclient", "config/indexer", "config/wantedversions", "config/shelfrouting",
    "config/metadataprovider",
)
SECTIONS = [
    "tag", "metadataprofile", "downloadclient", "remotepathmapping",
    "notification", "rootfolder", "config/mediamanagement", "config/naming",
    *OPTIONAL_CONFIG_SECTIONS,
]
CONFIG_SECTIONS = {"config/mediamanagement", "config/naming", *OPTIONAL_CONFIG_SECTIONS}
RENAME_FLAGS = ("renameBooks", "ebookRenameBooks")
# Not a list/id section: a single provider token set via POST config/hardcover.
HARDCOVER_KEY = "hardcover"
SECRET_RE = re.compile(r"apikey|api_key|password|passkey|token|secret", re.I)
PLACEHOLDER_VALUES = {"<redacted>", "********"}
# Download clients and root folders carry media-type tags.
TAG_KEYS = ("tags", "audiobookTags", "ebookTags")
ROOT_PROFILE_SECTIONS = {
    "audiobookQualityProfileId": "qualityprofile",
    "audiobookMetadataProfileId": "metadataprofile",
    "ebookQualityProfileId": "qualityprofile",
    "ebookMetadataProfileId": "metadataprofile",
}


class PlanError(ValueError):
    def __init__(self, section="desired", name="config", message="", unresolved_tag=None):
        super().__init__(message)
        self.section = section
        self.name = name
        self.message = message
        self.unresolved_tag = unresolved_tag

    def __iter__(self):
        return iter((self.section, self.name, self.message))

    def __getitem__(self, idx):
        return (self.section, self.name, self.message)[idx]

    def __len__(self):
        return 3

    def __eq__(self, other):
        if isinstance(other, PlanError):
            return (self.section, self.name, self.message) == (other.section, other.name, other.message)
        if isinstance(other, tuple):
            return (self.section, self.name, self.message) == other
        return False

    def __repr__(self):
        return f"PlanError(section={self.section!r}, name={self.name!r}, message={self.message!r})"

    def __str__(self):
        return f"ERROR {self.section} {self.name}: {self.message}"


class PlanResult(tuple):
    def __new__(cls, creates, updates, unmanaged, lines, writes, errors=None):
        instance = super().__new__(cls, (creates, updates, unmanaged, lines, writes))
        instance.creates = creates
        instance.updates = updates
        instance.unmanaged = unmanaged
        instance.lines = lines
        instance.writes = writes
        instance.errors = list(errors) if errors else []
        return instance


def is_masked_secret(val):
    if val is None:
        return True
    if isinstance(val, str):
        if val in ("", "<redacted>"):
            return True
        if len(val) >= 3 and all(c in ('*', '•', 'x', 'X') for c in val):
            return True
    return False


def strip_comments(o):
    if isinstance(o, dict): return {k: strip_comments(v) for k, v in o.items() if k != "_comment"}
    return [strip_comments(x) for x in o] if isinstance(o, list) else o


SECRET_META = ("apikey", "password")


def is_secret_field(name, meta=None, desired=None):
    """Secret by name, by privacy/type metadata, or because desired is an @secret: ref."""
    if isinstance(desired, str) and desired.startswith("@secret:"):
        return True
    if SECRET_RE.search(str(name or "")):
        return True
    if isinstance(meta, dict):
        return any(str(meta.get(m, "")).lower() in SECRET_META for m in ("privacy", "type"))
    return False


def scrub_secrets(o):
    if isinstance(o, dict):
        res = {}
        for k, v in o.items():
            if SECRET_RE.search(k): res[k] = "<redacted>"
            elif k == "fields" and isinstance(v, list):
                res[k] = [
                    dict(scrub_secrets(f), value="<redacted>")
                    if isinstance(f, dict) and is_secret_field(f.get("name"), f)
                    else scrub_secrets(f) for f in v
                ]
            else: res[k] = scrub_secrets(v)
        return res
    return [scrub_secrets(x) for x in o] if isinstance(o, list) else o


def check_placeholders(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ("_comment", "sab_categories"): continue
            check_placeholders(v, f"{path}.{k}" if path else k)
    elif isinstance(o, list):
        for idx, item in enumerate(o):
            check_placeholders(item, f"{path}[{idx}]")
    elif isinstance(o, str):
        if o in PLACEHOLDER_VALUES:
            raise PlanError("desired", "config", f"Placeholder value '{o}' at '{path}' is forbidden")


def check_payload_guard(payload):
    """Reject unresolved references anywhere in the write payload."""
    def _check(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                _check(k)
                _check(v)
        elif isinstance(obj, list):
            for item in obj:
                _check(item)
        elif isinstance(obj, str):
            if obj.startswith(("@secret:", "__deferred_tag__", "@qualityprofile:", "@metadataprofile:")):
                raise ValueError(f"Payload contains unresolved marker: '{obj}'")
    _check(payload)


def _item_key(sec, it):
    """Identity of a list item within a section: name, else label, else host.
    remotepathmapping items carry no name/label; key them by host plus remotePath
    (host alone when remotePath is absent) so two mappings on one host diff/apply
    independently. Returns None when the item has no identity (nameless)."""
    if sec == "remotepathmapping":
        host = it.get("host")
        if not host:
            return None
        remote = it.get("remotePath")
        return f"{host} {remote}" if remote else host
    if sec == "rootfolder":
        return it.get("name")
    return it.get("name") or it.get("label") or it.get("host")


def _normalize_library_path(path):
    """Normalize an absolute path in Chaptarr's POSIX filesystem."""
    return PurePosixPath(posixpath.normpath("/" + path.lstrip("/")))


def _library_recycle_path(desired, live):
    """Check naming policy and require a desired recycle bin when managing roots."""
    naming = desired.get("config/naming") or {}
    has_desired_roots = bool(desired.get("rootfolder"))
    live_naming = (live.get("config/naming") or {}) if has_desired_roots else {}
    for field in RENAME_FLAGS:
        if naming.get(field, live_naming.get(field)) is True:
            raise PlanError("config/naming", "naming", f"{field} must stay false")
    if has_desired_roots:
        recycle = (desired.get("config/mediamanagement") or {}).get("recycleBin")
        if not isinstance(recycle, str) or not recycle.startswith("/"):
            raise PlanError("config/mediamanagement", "mediamanagement",
                            "An absolute recycleBin path is required when managing root folders")
        return _normalize_library_path(recycle)


def _check_root_path(name, path, recycle):
    """Return a normalized root path after checking for recycle-bin overlap."""
    if not isinstance(path, str) or not path.startswith("/"):
        raise PlanError("rootfolder", name, "An absolute path is required")
    root = _normalize_library_path(path)
    if root == recycle or root in recycle.parents or recycle in root.parents:
        raise PlanError("rootfolder", name, "path overlaps the desired recycleBin")
    return root


def _check_rootfolder(name, desired, live, recycle, live_paths):
    """Validate settings and identity, then return the normalized root path."""
    for media in ("audiobook", "ebook"):
        if media in desired:
            raise PlanError("rootfolder", name, f"Nested '{media}' settings are unsupported. Use top-level fields "
                            f"such as {media}Monitored, {media}QualityProfileId, {media}MetadataProfileId and {media}Tags")
    if live is not None:
        for field in ("path", "folderType"):
            if field in desired and desired[field] != live.get(field):
                raise PlanError("rootfolder", name, f"{field} is immutable")
    path = desired.get("path", (live or {}).get("path"))
    root = _check_root_path(name, path, recycle)
    for live_name, live_path in live_paths.items():
        if live_name != name and live_path == root:
            raise PlanError("rootfolder", name, f"path {root} is already used by live root '{live_name}'")
    return root


def _resolve_root_profiles(item, live_profiles, planned_metadata=()):
    """Resolve named profile references and retain names for plan output."""
    resolved = item.copy()
    labels = {}
    for field, section in ROOT_PROFILE_SECTIONS.items():
        value = item.get(field)
        if not isinstance(value, str):
            continue
        prefix = f"@{section}:"
        profile_name = value.removeprefix(prefix)
        if profile_name == value or not profile_name.strip():
            raise PlanError("rootfolder", item["name"], f"{field} requires an ID or {prefix}<name>")
        matches = [profile for profile in live_profiles[section] if profile.get("name") == profile_name]
        if len(matches) > 1:
            raise PlanError("rootfolder", item["name"], f"ambiguous {section} name '{profile_name}'")
        if matches and matches[0].get("id"):
            resolved[field] = matches[0]["id"]
        elif section != "metadataprofile" or profile_name not in planned_metadata:
            raise PlanError("rootfolder", item["name"], f"unknown {section} name '{profile_name}'")
        # A metadata profile created by this plan receives its ID before the root write.
        labels[field] = profile_name
    return resolved, labels


def save_json(path, data, mode=0o600):
    if os.path.dirname(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(path, flags, mode)
    try:
        os.fchmod(fd, mode)
        with open(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, sort_keys=True)
            f.write("\n")
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise



def get_available_section(get_section, section):
    """Treat a missing optional API route as unavailable."""
    try:
        return get_section(section)
    except urllib.error.HTTPError as error:
        if section not in OPTIONAL_CONFIG_SECTIONS or error.code != 404:
            raise
        error.close()
        return None


def export_all(get_section, strict=True):
    """Export a snapshot without values in secret fields."""
    out = {}
    for section in sorted(SECTIONS):
        try:
            data = get_available_section(get_section, section)
        except Exception:
            if strict:
                raise
            data = {} if section in CONFIG_SECTIONS else []
        if data is not None or section not in OPTIONAL_CONFIG_SECTIONS:
            out[section] = scrub_secrets(data)
    return out
