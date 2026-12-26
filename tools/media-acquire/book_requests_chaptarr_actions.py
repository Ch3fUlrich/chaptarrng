"""Select and execute per-book request handoffs across Chaptarr media lanes."""

import http.client
import json
import re
from datetime import datetime, timedelta, timezone

import book_requests_ledger as ledger
import chaptarr_core as core


MEDIA_OK = ("ebook", "audiobook")
SOURCE = "bridge"       # ledger SOURCES has no "shelfmark"; the bridge writes these rows
ADDED_MARK = re.compile(r"^chaptarr author=\d+ added; book pending catalogue")


def parse_ts(s):
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def iso(d):
    return d.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def redact_msg(msg, api_key=None, max_len=300):
    """One printable line from a raw error message: drop the Chaptarr API key value,
    strip URL query strings, collapse whitespace, truncate to max_len."""
    msg = str(msg)
    if api_key:
        msg = core.redact_key(msg, api_key)
    msg = re.sub(r"\?\w+=\S*", "", msg)     # a ?key=value query string (may carry the term / a key)
    msg = re.sub(r"&\w+=\S*", "", msg)     # a bare &key=value pair (no leading ?)
    msg = re.sub(r"\s+", " ", msg).strip()
    return msg[:max_len]


def has_added_mark(conn, key):
    """True when the latest ledger note of `key` is the hand-off creator mark."""
    return bool(ADDED_MARK.match(str((ledger.latest(conn, key) or {}).get("note", ""))))


def toolerror_line(exc):
    """The first printable ERROR line of a core.ToolError, else str(exc)."""
    if isinstance(exc, core.ToolError) and exc.args and exc.args[0]:
        return str(exc.args[0][0])
    return str(exc)


def handoff_tries(row):
    try:
        return int(((json.loads(row.get("payload") or "{}") or {}).get("handoff") or {})["tries"])
    except (KeyError, TypeError, ValueError):
        return None


def select_rows(rows, now, retry_hours):
    """-> [(row, tries)]: shelfmark requested rows, plus this tool's own no_source rows
    that are due for a retry."""
    out = []
    for r in rows:
        if not str(r.get("request_key", "")).startswith("shelfmark:") \
                or r.get("media") not in MEDIA_OK:
            continue
        if r.get("state") == "requested":
            out.append((r, 0))
        elif r.get("state") == "no_source":
            tries = handoff_tries(r)
            if tries is not None and now - parse_ts(r["ts"]) >= timedelta(hours=retry_hours):
                out.append((r, tries))
    return out


def status_of(exc):
    """HTTP status carried by a core.ToolError line, else None."""
    m = re.search(r"ERROR HTTP (\d+) ", str(exc.args[0][0]) if exc.args and exc.args[0] else "")
    return int(m.group(1)) if m else None


def transient(exc):
    """5xx, timeout, connection trouble: leave the row alone. A ToolError without an HTTP
    status (missing tag, rootfolder clash) is a config error and is recorded on the row."""
    if isinstance(exc, core.ToolError):
        if "lane guard" in str(exc.args[0][0] if exc.args and exc.args[0] else ""):
            return False                # a refusal, not an outage: record it on the row
        st = status_of(exc)
        return st is not None and st >= 500     # no HTTP status = config error: record it
    return isinstance(exc, OSError)


def note_changed(conn, key, note):
    cur = ledger.latest(conn, key)
    return (cur or {}).get("note") != note


def author_books(client, aid, media):
    """The author's book rows of ONE lane: Chaptarr keeps a row per lane, same foreignBookId."""
    res = client.req("GET", f"book?authorId={aid}") or []
    return [x for x in res if isinstance(x, dict) and (
        x.get("authorId") == aid
        or (isinstance(x.get("author"), dict) and x["author"].get("id") == aid))
        and str(x.get("mediaType") or "").lower() == media]


def other_lane_roots(client, other):
    """Paths of every rootfolder that identifies as lane `other` (pick_ebook_item's rules:
    a type marker, else name/path letters). Never requires exactly one; none -> empty set."""
    records = [r for r in (client.req("GET", "rootfolder") or []) if isinstance(r, dict)]
    cand = [r for r in records
            if any(core._is_media_marker(r.get(k), other)
                   for k in ("profileType", "metadataProfileType", "mediaType"))]
    if not cand:
        mine = "audiobook" if other == "ebook" else "ebook"
        cand = [r for r in records
                if (other in core._letters(r.get("name")) or other in core._letters(r.get("path")))
                and mine not in core._letters(r.get("name"))
                and mine not in core._letters(r.get("path"))]
    return {r.get("path") for r in cand}


def ctx_for(client, media, cache, pins=None):
    if media not in cache:
        p = (pins or {}).get(media, {})
        ctx, _, ctx_line = core.resolve_ctx(client, [], root_folder=p.get("root_folder"),
                                            quality_profile=p.get("quality_profile"),
                                            metadata_profile=p.get("metadata_profile"), media=media)
        other = "audiobook" if media == "ebook" else "ebook"
        if ctx["rootFolderPath"] in other_lane_roots(client, other):
            raise core.ToolError([f"ERROR {media} rootfolder {ctx['rootFolderPath']!r} is also "
                                  f"the {other} root"])
        print(redact_msg(f"CTX media={media} " + ctx_line[len("CTX "):], api_key=client.api_key))
        cache[media] = ctx
    return cache[media]


def de_tag(client, cache):
    if "de" not in cache:
        tags = {t.get("label"): t.get("id") for t in (client.req("GET", "tag") or [])
                if isinstance(t, dict)}
        if "de" not in tags:
            raise core.ToolError(["ERROR missing tag label de"])
        cache["de"] = tags["de"]
    return cache["de"]


def monitor_and_search(client, bid):
    client.req("PUT", "book/monitor", {"bookIds": [bid], "monitored": True})
    client.req("POST", "command", {"name": "BookSearch", "bookIds": [bid]})


def execute(client, act, ctx_cache, pins=None, conn=None, *, title_aliases=None):
    """One mutation set for one (foreignBookId, media).
    -> (author id, book id or None, stats, created_this_run).
    Raises on any Chaptarr error; the caller classifies it. `stats` reports the created-author
    lane health (all zeros otherwise, also when the target is still missing from the
    catalogue); `created_this_run` says whether THIS run POSTed the author into existence."""
    zero = {"author_books": 0, "monitored_before": 0, "monitored_after": 0, "unmonitored": 0}
    row, match, media = act["rows"][0], act["match"], act["media"]
    fbid = match.get("foreignBookId")
    lk_author = match.get("author") if isinstance(match.get("author"), dict) else None
    akey = core.author_key({"author": row["author"] or ""}, lk_author)
    aid = core.known_authors(client).get(akey)          # fresh read before every POST /author
    created = aid is None
    # An author a PREVIOUS hand-off run created and left pending must be finished exactly like
    # a fresh one: the pending note is the only record that the hand-off
    # made this author, so specificBook may have been ignored on its catalogue.
    handoff_created = created
    if not created and conn is not None:
        cur = ledger.latest(conn, row["request_key"]) or {}
        if str(cur.get("note", "")).startswith(
                f"chaptarr author={aid} added; book pending catalogue"):
            handoff_created = True
    if created:
        is_de = (act["rows"][0].get("language") or "").lower().startswith("de")
        # search_new=False: specificBook may be ignored live, so never let Chaptarr search the
        # whole catalogue; monitor+search exactly the target after unmonitoring any other row.
        resp = client.req("POST", "author", core.build_add_payload(
            lk_author, ctx_for(client, media, ctx_cache, pins),
            de_tag(client, ctx_cache) if is_de else None, fbid, media=media, search_new=False))
        aid = resp.get("id") if isinstance(resp, dict) else None
        if aid is None:                                  # 202: parked by the metadata profile
            aid = core.known_authors(client).get(akey)
        if aid is None:
            raise OSError("author add parked (202), not visible yet")
    if not created:                     # lane guard: never touch another media's author
        author = client.req("GET", f"author/{aid}")
        want = ctx_for(client, media, ctx_cache, pins)["rootFolderPath"]
        got = author.get(f"{media}RootFolderPath") if isinstance(author, dict) else None
        if not got or got != want:
            raise core.ToolError([f"ERROR author {aid} {media} root {got!r} != {want!r} "
                                  "(lane guard)"])
    books = author_books(client, aid, media)
    def print_match(line):
        print(core.redact_key(line, client.api_key))

    target = core.find_target(books, fbid, match, seed_id=row["request_key"],
                              alias_seed_title=row["title"], out=print_match,
                              title_aliases=title_aliases)
    if target is None and not created:
        body = dict(match)
        body.update({"authorId": aid, "author": dict(lk_author or {}, id=aid), "mediaType": media,
                     "monitored": False,
                     "addOptions": {"mediaType": media, "searchForNewBook": False}})
        try:
            resp = client.req("POST", "book", body)
        except core.ToolError as exc:
            if transient(exc):
                raise
            try:
                client.req("POST", "command", {"name": "RefreshAuthor", "authorId": aid})
            except (core.ToolError, OSError) as rexc:
                print(f"WARN RefreshAuthor {core.redact_key(aid, client.api_key)} failed: "
                      f"{redact_msg(toolerror_line(rexc), api_key=client.api_key)}")
            raise
        target = resp if isinstance(resp, dict) and resp.get("id") else None
    if target is None:                  # the book is not in the catalogue yet: retry next run
        return aid, None, zero, created
    if handoff_created:
        # The hand-off made this author: keep the target and every book the ledger already
        # records for this author monitored; prune only genuinely foreign (e.g. seed) rows.
        lane = author_books(client, aid, media)
        protected = {target["id"]}
        if conn is not None:
            pat = re.compile(rf"chaptarr author={aid} book=(\d+)")
            for cur in ledger.current(conn):
                m = pat.search(str(cur.get("note") or ""))
                if m:
                    protected.add(int(m.group(1)))
        others = [b["id"] for b in lane if b.get("monitored") and b["id"] not in protected]
        stats = {"author_books": len(lane),
                 "monitored_before": sum(1 for b in lane if b.get("monitored")),
                 "unmonitored": len(others), "monitored_after": 1}
        if others:
            client.req("PUT", "book/monitor", {"bookIds": others, "monitored": False})
            print(core.redact_key(f"UNMONITOR author={aid} n={len(others)}", client.api_key))
        monitor_and_search(client, target["id"])
        return aid, target["id"], stats, created
    if target.get("monitored"):         # pre-existing author, target already monitored
        return aid, target["id"], zero, created
    monitor_and_search(client, target["id"])
    return aid, target["id"], zero, created


def build_actions(client, selected):
    """-> (actions, failures). actions: [{"key": (fbid, media), "media", "match", "rows"}]
    in ledger order; failures: [(row, tries, reason)] for rows with no unique match.
    Lookup errors leave the rows out of both lists (they stay as they are)."""
    groups, order = {}, []
    for r, tries in selected:
        k = (core.norm(r.get("title")), core.norm(r.get("author")), r["media"])
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append((r, tries))
    actions, by_key, failures = [], {}, []
    for k in order:
        members = groups[k]
        first = members[0][0]
        if not k[0] or not k[1]:
            match = None
        else:
            try:
                match = core.lookup_match(client, {"title": first["title"], "author": first["author"],
                                                   "isbn": next((m["isbn"] for m, _ in members
                                                                 if m.get("isbn")), "")})
            except (core.ToolError, OSError, ValueError, http.client.HTTPException) as exc:
                print(f"LOOKUP-ERROR {core.redact_key(first['request_key'], client.api_key)}: "
                      f"{redact_msg(toolerror_line(exc), api_key=client.api_key)}")
                continue
        if match is None:
            for r, tries in members:
                failures.append((r, tries, "no unique chaptarr match for "
                                 f"{r.get('title')!r} by {r.get('author')!r}"))
            continue
        fbid = match.get("foreignBookId")
        akey = (str(fbid) if fbid is not None else f"{k[0]}|{k[1]}", k[2])
        if akey not in by_key:
            by_key[akey] = {"key": akey, "media": k[2], "match": match, "rows": []}
            actions.append(by_key[akey])
        by_key[akey]["rows"] += [r for r, _ in members]
    return actions, failures
