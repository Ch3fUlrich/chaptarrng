#!/usr/bin/env python3
"""Tag Chaptarr authors de / kids / kids-de: diff | apply (dry-run default, add-only).

Language and audience signals come from book_audience.
Tag labels must already exist in Chaptarr.
Writes audiobookTags via PUT /author/{id} (the /author/editor endpoint ignores tags) and
reads each author back. Exit codes: 0 nothing to do, 1 changes pending (diff), 2 bad settings,
3 read-back verify failed, 4 errors.
"""
import argparse
import json
import os
import sqlite3
import sys
import urllib.request
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit

import book_audience as audience
import book_requests_ledger as ledger

LABELS = ("de", "kids", "kids-de")


class TagError(Exception):
    """Report one or more tag planning errors."""


class RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """Keep author requests on the configured Chaptarr endpoint."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """Let urllib report the redirect as an HTTP error."""
        return None


def save_json(path, data, mode=0o600):
    """Save the pre-write snapshot with owner-only permissions."""
    if os.path.dirname(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    os.fchmod(fd, mode)
    with open(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")


class Client:
    def __init__(self, url, api_key):
        """Bind requests to a specific Chaptarr base URL and key."""
        self.url, self.api_key = url.rstrip("/"), api_key
        self.opener = urllib.request.build_opener(RefuseRedirects())

    def req(self, method, path, body=None):
        """Send an authenticated Chaptarr API request and decode its JSON."""
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            f"{self.url}/api/v1/{path.lstrip('/')}", data=data, method=method,
            headers={"Content-Type": "application/json"})
        request.add_unredirected_header("X-Api-Key", self.api_key)
        with self.opener.open(request, timeout=60) as response:
            raw = response.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


def ledger_rows(path):
    """Read the ledger's current view if the configured file is available."""
    try:
        path = Path(path) if path else ledger.default_db_path()
        if not path.is_file():
            return []
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            conn.row_factory = sqlite3.Row
            return [dict(r) for r in conn.execute(
                "SELECT author, language, title FROM current")]
        finally:
            conn.close()
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        print(f"WARN ledger unreadable ({type(exc).__name__}); de signal from titles only", file=sys.stderr)
        return []


EN_MIN_OVERVIEW = 40


def language_votes(books):
    """-> (de, en, abstain). A book votes EN only on a positive English signal
    (overview >= 40 chars that is not German); signal-less books abstain."""
    de = en = ab = 0
    for b in books:
        title, ov = b.get("title") or "", (b.get("overview") or "").strip()
        if audience.is_german(title, overview=ov):
            de += 1
        elif len(ov) >= EN_MIN_OVERVIEW:
            en += 1
        else:
            ab += 1
    return de, en, ab


def classify(books, led_rows, rules=None):
    """-> (de, kids, (de_votes, en_votes, abstain)) for one author."""
    rules = rules or audience.default_rules()
    votes = language_votes(books)
    de = votes[0] > votes[1] and votes[0] >= 1
    de = de or any((r.get("language") or "").lower() == "de" for r in led_rows)
    titles = [b.get("title") or "" for b in books] + [r.get("title") or "" for r in led_rows]
    # German-kids implies German only with a German signal: a German catalog hit
    # outside the English list, or a seed hit with a German language signal.
    kids_de = kids_any = False
    for t in titles:
        en = rules.english.search(t)
        if rules.german.search(t) and not en:
            kids_de = True
        elif rules.german_seed.search(t) and not en:
            kids_any = True
            kids_de = kids_de or audience.is_german(t)
        elif en:
            kids_any = True
    kids = kids_de or kids_any
    return de or kids_de, kids, votes


def load_override(path):
    """-> {lowercased author name: set(labels)}; unknown label => TagError."""
    if not path:
        return {}
    with open(path, encoding="utf-8") as file:
        data = json.load(file) or {}
    if not isinstance(data, dict):
        raise ValueError("Invalid author override file: expected a JSON object.")
    authors = data.get("authors")
    if authors is None:
        return {}
    if not isinstance(authors, dict):
        raise ValueError("Invalid author override file: expected an authors map.")
    out, errs = {}, []
    for name, labels in authors.items():
        if not isinstance(labels, list):
            raise ValueError("Invalid author override file: expected a list of labels per author.")
        invalid = [label for label in labels if label not in ("de", "kids")]
        if invalid:
            errs.extend(f"ERROR override {name}: unknown label {label}" for label in invalid)
            continue
        out[name.strip().lower()] = set(labels)
    if errs:
        raise TagError(errs)
    return out


def plan(client, ledger_path, verbose, override=None, rules=None):
    """Calculate add-only audiobook tag changes from Chaptarr and ledger reads."""
    override = override or {}
    tags = {t.get("label"): t.get("id") for t in client.req("GET", "tag") or []}
    missing = [l for l in LABELS if l not in tags]
    if missing:
        raise TagError([f"ERROR missing tag label {l}" for l in missing])
    led = {}
    for r in ledger_rows(ledger_path):
        led.setdefault((r.get("author") or "").strip().lower(), []).append(r)
    todo, unmatched, lines = [], 0, []
    for au in client.req("GET", "author") or []:
        name = au.get("authorName") or au.get("name") or ""
        books = client.req("GET", f"book?authorId={au['id']}") or []
        rows = led.get(name.strip().lower(), [])
        de, kids, votes = classify(books, rows, rules)
        ov = override.get(name.strip().lower())
        if ov is not None:
            de, kids = "de" in ov, "kids" in ov
            lines.append(f"OVERRIDE {au['id']} {name}: de={de} kids={kids}")
        want = [l for l, on in (("de", de), ("kids", kids), ("kids-de", de and kids)) if on]
        if not want:
            unmatched += 1
            if ov is not None:
                continue
            lines.append(f"UNMATCHED {au['id']} {name}: de_votes={votes[0]} "
                         f"en_votes={votes[1]} abstain={votes[2]} kids=no")
            continue
        have = set(au.get("audiobookTags") or [])
        need = [l for l in want if tags[l] not in have]
        if not need:
            continue
        todo.append({"id": au["id"], "name": name, "prior": sorted(have),
                     "ebook": sorted(au.get("ebookTags") or []),
                     "labels": need, "ids": sorted(tags[l] for l in need)})
        lines.append(f"TAG {au['id']} {name}: " + " ".join(f"+{l}" for l in need))
    return todo, unmatched, lines


def chaptarr_url():
    """Validate the configured HTTP(S) base URL without echoing its contents."""
    url = os.getenv("CHAPTARR_URL", "").strip()
    try:
        parts = urlsplit(url)
        if (
            parts.scheme in {"http", "https"} and parts.hostname
            and parts.username is None and "?" not in url and "#" not in url
            and not any(char.isspace() for char in url)
            and (parts.port is None or parts.port > 0)
        ):
            return url.rstrip("/")
    except ValueError:
        pass
    raise ValueError("Set CHAPTARR_URL to an HTTP(S) base URL without credentials, query, or fragment.")


def chaptarr_key(path):
    """Read the API key from the named JSON file or the environment."""
    if path is None:
        key = os.getenv("CHAPTARR_API")
        setting = "CHAPTARR_API"
    else:
        try:
            with path.open(encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, ValueError):
            raise ValueError("Cannot read the Chaptarr keys file as UTF-8 JSON.") from None
        key = data.get("CHAPTARR_API") if isinstance(data, dict) else None
        setting = "CHAPTARR_API in the keys file"
    if not isinstance(key, str) or not key.strip() or "\r" in key or "\n" in key:
        raise ValueError(f"Set {setting} to a nonempty key on one line.")
    return key


def main(argv=None):
    """Run the tagger with explicit settings and opt-in writes."""
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="action", required=True)
    diff = sub.add_parser("diff")
    apply = sub.add_parser("apply")
    apply.add_argument("--yes", action="store_true")
    apply.add_argument("--backup", help="Write the pre-change tags to this file (required with --yes).")
    for parser in (ap, diff, apply):
        # Shared options may precede or follow the action. Suppressed defaults
        # keep the subparser from overwriting options parsed by the parent.
        parser.add_argument("--keys-file", type=Path, default=argparse.SUPPRESS,
                            help="Private JSON file containing CHAPTARR_API.")
        parser.add_argument("--ledger", type=Path, default=argparse.SUPPRESS,
                            help="Read-only request ledger path.")
        parser.add_argument("--verbose", action="store_true", default=argparse.SUPPRESS,
                            help="No effect: every unmatched author is printed.")
        parser.add_argument("--override", type=Path, default=argparse.SUPPRESS,
                            help="JSON authors map from a name to labels de and/or kids.")
        parser.add_argument("--audience-rules", type=Path, default=argparse.SUPPRESS,
                            help="Replace the bundled audience rules with a JSON file.")
    args = ap.parse_args(argv)
    if args.action == "apply" and args.yes and not args.backup:
        ap.error("--backup FILE is required when --yes is specified")

    try:
        url = chaptarr_url()
        key = chaptarr_key(getattr(args, "keys_file", None))
        ledger_path = getattr(args, "ledger", None) or ledger.default_db_path()
    except (RuntimeError, ValueError) as exc:
        ap.error(str(exc))
    try:
        rules_path = getattr(args, "audience_rules", None)
        rules = audience.load_rules(rules_path) if rules_path else audience.default_rules()
    except (OSError, ValueError):
        ap.error("Cannot load audience rules. Supply a readable audience rules JSON file.")

    client = Client(url, key)
    summary = {"action": args.action, "tag": 0, "unmatched": 0, "written": 0}
    written, failed = 0, False
    try:
        try:
            override = load_override(getattr(args, "override", None))
        except (OSError, ValueError):
            ap.error("Cannot load the author override file. Supply a readable JSON authors map.")
        todo, unmatched, lines = plan(client, ledger_path, getattr(args, "verbose", False),
                                      override, rules)
        summary.update(tag=len(todo), unmatched=unmatched)
        for l in lines:
            print(l)
        if args.action == "apply" and args.yes and todo:
            labels_of = {t.get("id"): t.get("label") for t in client.req("GET", "tag") or []}
            save_json(args.backup, {str(a["id"]): {
                "name": a["name"], "audiobookTags": a["prior"], "ebookTags": a["ebook"]}
                for a in todo}, mode=0o600)
            for a in todo:
                body = client.req("GET", f"author/{a['id']}")
                body["audiobookTags"] = sorted(set(body.get("audiobookTags") or []) | set(a["ids"]))
                client.req("PUT", f"author/{a['id']}?moveFiles=false", body)
                have = set((client.req("GET", f"author/{a['id']}") or {}).get("audiobookTags") or [])
                if set(a["ids"]) <= have:
                    written += 1
                    summary["written"] = written
                else:
                    failed = True
                    print(f"VERIFY-FAILED {a['id']} {a['name']}: want "
                          f"{','.join(labels_of[i] for i in a['ids'])} have "
                          f"{','.join(labels_of.get(i, str(i)) for i in sorted(have))}")
    except TagError as exc:
        for l in exc.args[0]:
            print(l)
        summary["errors"] = len(exc.args[0])
        print(json.dumps(summary))
        return 4
    except Exception as exc:
        status = f" {exc.code}" if isinstance(exc, HTTPError) else ""
        print(f"ERROR {type(exc).__name__}{status}")
        summary.update(errors=1, written=written)
        print(json.dumps(summary))
        return 4
    print(json.dumps(summary))
    if failed:
        return 3
    if args.action == "diff":
        return 1 if todo else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
