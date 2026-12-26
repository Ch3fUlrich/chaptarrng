"""Author creation, discovery and monitoring helpers for seed writes."""

import re
import time

from chaptarr_core import ToolError, norm


def print_catalogue_titles(author, rows_of):
    """Summarize a catalogue miss with a bounded list of titles."""
    titles = [re.sub(r"\s+", " ", str(x.get("title") or "")).strip()[:80] for x in rows_of[:40]]
    print(f"CATALOGUE-TITLES {author}: " + " | ".join(titles))


def post_author(client, payload, lk_author):
    """Post once and resolve an already-added response against the live library."""
    try:
        return client.req("POST", "author", payload), None
    except ToolError as exc:
        text = "; ".join(str(x) for x in exc.args[0]) if exc.args and isinstance(exc.args[0], list) else str(exc)
        if "HTTP 400" not in text or "already been added" not in text:
            raise
    client.errors = max(0, client.errors - 1)
    faid = str((lk_author or {}).get("foreignAuthorId") or "")
    nm = norm((lk_author or {}).get("authorName") or "")
    live = [x for x in (client.req("GET", "author") or []) if isinstance(x, dict)]
    hits = [x for x in live if faid and str(x.get("foreignAuthorId")) == faid] or \
           [x for x in live if nm and norm(x.get("authorName") or "") == nm]
    if len(hits) != 1:
        raise ToolError([f"ERROR author already added but {len(hits)} live matches for "
                         f"{(lk_author or {}).get('authorName')!r}; resolve by hand"])
    return None, hits[0].get("id")


def find_live_author(client, lk_author):
    """Find live authors by foreign identity, or by name when no ID is available."""
    faid = str((lk_author or {}).get("foreignAuthorId") or "")
    nm = norm((lk_author or {}).get("authorName") or "")
    live = [x for x in (client.req("GET", "author") or []) if isinstance(x, dict)]
    if faid:
        return [x for x in live if str(x.get("foreignAuthorId")) == faid]
    return [x for x in live if nm and norm(x.get("authorName") or "") == nm]


def settle_new_author(client, args, resp, lk_author, seed_id, name):
    """Wait for an unambiguous live ID when a POST has returned without one."""
    faid = (lk_author or {}).get("foreignAuthorId")
    aid = resp.get("id") if isinstance(resp, dict) else None
    print(f"POST-AUTHOR {seed_id} {name} faid={faid} "
          f"response={'id=' + str(aid) if aid is not None else 'no-id'}")
    if aid is not None:
        return aid
    waited, delay = 0.0, max(args.poll_start, 0.01)
    limit = getattr(args, "author_wait", 30.0)
    while True:
        hits = find_live_author(client, lk_author)
        if len(hits) == 1 and hits[0].get("id") is not None:
            return hits[0].get("id")
        if len(hits) > 1 or waited >= limit:
            break
        step = min(delay, limit - waited)
        time.sleep(step)
        waited += step
        delay *= 2
    print(f"NEWAUTHOR-SKIP {seed_id} {name} lookup_hits={1 if lk_author else 0} live_hits={len(hits)} "
          f"chosen={faid if faid is not None else 'none'} post=no-id "
          f"reason={'ambiguous live authors n=%d' % len(hits) if len(hits) > 1 else 'author not listed after %gs (parked or refresh pending)' % waited}")
    print(f"NEWAUTHOR-NOT-REFRESHED {seed_id} {name}")
    return None


def detag_author(client, aid, row, de_tag_id):
    """Check and repair the language tag on a newly created ebook author."""
    au = client.req("GET", f"author/{aid}")
    if isinstance(au, dict) and de_tag_id not in (au.get("ebookTags") or []):
        print(f"DETAG-PUT {row['id']} author={aid}")
        client.req("PUT", f"author/{aid}?moveFiles=false",
                   dict(au, ebookTags=list(au.get("ebookTags") or []) + [de_tag_id]))
        au = client.req("GET", f"author/{aid}")
    return de_tag_id in ((au or {}).get("ebookTags") or [])


def unmonitor_new_author(client, aid, media="ebook"):
    """Turn off author monitoring if the server set it on creation."""
    au = client.req("GET", f"author/{aid}")
    if not isinstance(au, dict) or not (au.get("monitored") or au.get(f"{media}Monitored")):
        return
    client.req("PUT", f"author/{aid}?moveFiles=false",
               dict(au, **{f"{media}Monitored": False, "monitored": False}))
    again = client.req("GET", f"author/{aid}")
    if isinstance(again, dict) and (again.get("monitored") or again.get(f"{media}Monitored")):
        print(f"WARN author-monitored {aid}")
