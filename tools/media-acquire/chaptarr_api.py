"""API access and media-lane configuration for Chaptarr."""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import quote, quote_plus, urlsplit


class ToolError(Exception):
    """Printable ERROR lines; exit 4."""


class Client:
    """One Chaptarr API client. `errors` counts every HTTP/URL error it converts to a
    ToolError. HTTP diagnostics include the response
    body with the API key removed."""

    def __init__(self, url, api_key):
        self.url, self.api_key = url.rstrip("/"), api_key
        self.errors = 0

    RETRY_BACKOFF = 5.0     # seconds before the single GET retry after a TimeoutError

    @staticmethod
    def _open(r):
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                return resp.read().decode("utf-8", "replace")
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):     # connect timeout arrives wrapped
                raise TimeoutError(str(exc.reason)) from None
            raise

    def _build_request(self, method, path, body):
        """Create an API request without forwarding credentials on redirect."""
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            f"{self.url}/api/v1/{path.lstrip('/')}", data=data, method=method,
            headers={"Content-Type": "application/json"})
        request.add_unredirected_header("X-Api-Key", self.api_key)
        return request

    def request(self, method, path, body=None):
        """Send one request and let callers handle HTTP errors and retries."""
        raw = self._open(self._build_request(method, path, body))
        return json.loads(raw) if raw.strip() else {}

    def req(self, method, path, body=None):
        """Send a request with the standard diagnostics and GET timeout retry."""
        r = self._build_request(method, path, body)
        route = f"/api/v1/{path.lstrip('/').split('?', 1)[0]}"
        try:
            try:
                raw = self._open(r)
            except TimeoutError:
                if method != "GET":     # never replay a write: it may have been applied
                    raise
                time.sleep(self.RETRY_BACKOFF)
                raw = self._open(r)     # exactly one retry, idempotent lookups only
        except TimeoutError as exc:
            self.errors += 1
            raise ToolError([f"ERROR TimeoutError {method} {route}: "
                             f"{redact_key(exc, self.api_key)}"]) from None
        except urllib.error.HTTPError as exc:
            self.errors += 1
            try:
                msg = redact_key(exc.read().decode("utf-8", "replace"), self.api_key)
            except Exception:
                msg = ""
            msg = re.sub(r"\s+", " ", msg).strip()[:300]
            raise ToolError([f"ERROR HTTP {exc.code} {method} {route}: {msg}"]) from None
        except urllib.error.URLError as exc:
            self.errors += 1
            raise ToolError([f"ERROR URLError: {redact_key(exc, self.api_key)}"]) from None
        return json.loads(raw) if raw.strip() else {}


def check_guard(client, action="apply"):
    """SAFETY GUARD (read-only): refuse apply
    before ANY write -- while any indexer has RSS or automatic search on. diff is
    read-only and only prints the guard line (nothing secret)."""
    first = None
    auto = False
    for ix in client.req("GET", "indexer") or []:
        if isinstance(ix, dict) and (ix.get("enableRss") or ix.get("enableAutomaticSearch")):
            if first is None:
                first = ix
            auto = auto or bool(ix.get("enableAutomaticSearch"))
    if first is None:
        print("GUARD indexers rss=off auto=off")
        return
    if action == "apply":
        raise ToolError([f"ERROR guard: indexer {first.get('name')} rss/auto on"])
    print(f"GUARD indexers rss=on auto={'on' if auto else 'off'} (diff is read-only, apply refuses)")


def _letters(s):
    return re.sub(r"[^a-z]", "", str(s or "").lower())


def _is_ebook_marker(v):
    """Enum marker: int 2 or the string 'ebook' (case-insensitive)."""
    return (v == 2 and not isinstance(v, bool)) or \
        (isinstance(v, str) and v.strip().lower() == "ebook")


def _is_media_marker(v, media):
    """Enum marker for `media`: ebook = int 2 / "ebook"; audiobook = int 1 / "audiobook"."""
    if media == "ebook":
        return _is_ebook_marker(v)
    return (v == 1 and not isinstance(v, bool)) or \
        (isinstance(v, str) and v.strip().lower() == "audiobook")


def pick_ebook_item(client, section, what, explicit=None, media="ebook"):
    """The single live <section> entry for the `media` type (default ebook); else
    ToolError. With `explicit` (exact name; path for rootfolder) exactly that entry is
    picked. Otherwise never hard-coded: prefer a type marker (profileType /
    metadataProfileType / mediaType = 2 or "ebook"), fall back to a name/path whose
    letters contain 'ebook' ("E-Book"); exactly one candidate is required (more
    than one -> error, never pick). media="audiobook" does the same for the audiobook
    lane (marker 1 / "audiobook", letters 'audiobook') -- the lanes never cross."""
    records = [r for r in (client.req("GET", section) or []) if isinstance(r, dict)]
    if explicit:
        key = "path" if section == "rootfolder" else "name"
        cand = [r for r in records if r.get(key) == explicit]
        if len(cand) != 1:
            raise ToolError([f"ERROR {media} {what}: {explicit!r} not found exactly once "
                             f"(found {len(cand)})"])
        markers = [cand[0][k] for k in ("profileType", "metadataProfileType", "mediaType")
                   if cand[0].get(k) is not None]
        if markers and not any(_is_media_marker(m, media) for m in markers):
            raise ToolError([f"ERROR {media} {what}: {explicit!r} is not {media} "
                             f"(type {markers[0]!r})"])
        return cand[0]
    cand = [r for r in records
            if any(_is_media_marker(r.get(k), media)
                   for k in ("profileType", "metadataProfileType", "mediaType"))]
    if not cand:
        cand = [r for r in records
                if media in _letters(r.get("name")) or media in _letters(r.get("path"))]
        other = "audiobook" if media == "ebook" else "ebook"
        cand = [r for r in cand if other not in _letters(r.get("name"))
                and other not in _letters(r.get("path"))]
    if len(cand) != 1:
        names = ", ".join(str(r.get("name") or r.get("path")) for r in cand)
        raise ToolError([f"ERROR {media} {what}: exactly one determinable, found {len(cand)}"
                         + (f" ({names}); pass an explicit option" if cand else "")])
    return cand[0]


def build_add_payload(lk_author, ctx, de_tag_id, foreign_book_id, media="ebook",
                      search_new=False):
    """Build the author add payload for the requested media lane.

    Request monitoring for the target book when its foreign ID is provided.
    Clear both the lane-specific and general author monitoring flags because
    Chaptarr reads the lane-specific flag."""
    other = "audiobook" if media == "ebook" else "ebook"
    # Chaptarr validates the quality profile for the requested lane.
    src = {k: v for k, v in (lk_author or {}).items()
           if k != "id" and not k.lower().startswith(other)}
    src[f"{media}QualityProfileId"] = ctx["qualityProfileId"]
    src[f"{media}MetadataProfileId"] = ctx["metadataProfileId"]
    src[f"{media}RootFolderPath"] = ctx["rootFolderPath"]
    src[f"{media}MonitorExisting"] = 0
    src[f"{media}MonitorFuture"] = False
    src[f"{media}Monitored"] = False
    src["monitored"] = False
    for k in ("monitorFuture", "monitorExisting"):
        if k in src:
            src[k] = False
    # An author-only add leaves every catalogue row unmonitored.
    src["addOptions"] = {"monitor": "specificBook" if foreign_book_id is not None else "none",
                         "booksToMonitor": ([str(foreign_book_id)]
                                            if foreign_book_id is not None else []),
                         "mediaType": media, "searchForNewBook": bool(search_new),
                         "searchForMissingBooks": False}
    if de_tag_id is not None:
        tags = list(src.get(f"{media}Tags") or [])
        if de_tag_id not in tags:
            tags.append(de_tag_id)
        src[f"{media}Tags"] = tags     # only this lane's tags
    return src


def resolve_ctx(client, adds, root_folder=None, quality_profile=None, metadata_profile=None,
                media="ebook", *, language_tag_label=None):
    """Read-only: -> (ctx, de_tag_id, ctx_line). Resolves the `media` (default ebook)
    root folder / quality / metadata profile (explicit exact name/path when given, else
    auto-detected) and the configured tag when any ADD row is lang=de; ToolError
    when a required selection is not determinable. Used by diff and apply alike."""
    rf = pick_ebook_item(client, "rootfolder", "rootfolder", root_folder, media)
    qp = pick_ebook_item(client, "qualityprofile", "qualityprofile", quality_profile, media)
    mp = pick_ebook_item(client, "metadataprofile", "metadataprofile", metadata_profile, media)
    ctx = {"rootFolderPath": rf.get("path"), "qualityProfileId": qp.get("id"),
           "metadataProfileId": mp.get("id"), "metadataProfileName": mp.get("name")}
    ctx_line = (f"CTX rootfolder={rf.get('path')} qualityprofile={qp.get('name')} "
                f"metadataprofile={mp.get('name')}")
    de_tag_id = None
    if language_tag_label and any((a["row"]["lang"] or "").lower() == "de" for a in adds):
        tags = {t.get("label"): t.get("id") for t in (client.req("GET", "tag") or [])
                if isinstance(t, dict)}
        de_tag_id = tags.get(language_tag_label)
        if de_tag_id is None:
            raise ToolError([f"ERROR missing tag label {language_tag_label}"])
    return ctx, de_tag_id, ctx_line




class SettingsError(ValueError):
    """A missing or invalid startup setting."""


def redact_key(value, key):
    """Remove literal and common escaped forms of the API key before logging."""
    value = str(value)
    if key:
        variants = {key, quote(key, safe=""), quote_plus(key), json.dumps(key)[1:-1],
                    json.dumps(key, ensure_ascii=False)[1:-1]}
        for variant in sorted(variants, key=len, reverse=True):
            value = value.replace(variant, "<redacted>")
    return value


def connection_settings(url=None, keys_file=None):
    """Validate the API endpoint and resolve credentials from file or environment."""
    url = url if url is not None else os.getenv("CHAPTARR_URL", "")
    try:
        parts = urlsplit(url)
        valid = (parts.scheme in ("http", "https") and parts.hostname and
                 parts.username is None and not any(c in url for c in "?#") and
                 not any(c.isspace() for c in url))
        if valid:
            parts.port  # Validate the optional port before making a request.
    except ValueError:
        valid = False
    if not valid:
        raise SettingsError("Set CHAPTARR_URL or --url to an HTTP(S) base URL "
                            "without credentials, query, or fragment.")
    if keys_file is None:
        data = {}
        key = os.getenv("CHAPTARR_API")
        setting = "CHAPTARR_API"
    else:
        try:
            with open(keys_file, encoding="utf-8") as file:
                data = json.load(file)
        except FileNotFoundError:
            raise SettingsError("The named keys file does not exist.") from None
        except (OSError, ValueError):
            raise SettingsError("Expected a readable UTF-8 JSON keys file.") from None
        if not isinstance(data, dict):
            raise SettingsError("Expected a JSON object in the keys file.")
        key = data.get("CHAPTARR_API")
        setting = "CHAPTARR_API in the keys file"
    if not isinstance(key, str) or not key.strip() or any(c in key for c in "\r\n"):
        raise SettingsError(f"Set {setting} to a nonempty API key.")
    return url, key, data


def configured_client(url=None, keys_file=None):
    """Build a client from explicit settings or the environment."""
    url, key, _ = connection_settings(url, keys_file)
    return Client(url, key)
