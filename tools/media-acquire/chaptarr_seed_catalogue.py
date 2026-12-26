"""Catalogue reads and identity resolution for the seed importer."""

from chaptarr_core import _loose_row_ok, gr_xref, is_omnibus, norm, strip_subtitle


def lib_faid(known, aid):
    """Return the library foreign identity for a local author."""
    return known.get("lib:" + str(aid)) if aid is not None else None


def resolve_known(known, lk_author, seed_name):
    """Resolve by foreign ID, cross-reference or name while detecting collisions."""
    faid = str((lk_author or {}).get("foreignAuthorId") or "")
    if not faid:
        aid = known.get("name:" + norm(seed_name))
        return (aid, "id", lib_faid(known, aid)) if aid is not None else (None, "", None)
    aid = known.get(faid)
    if aid is not None:
        return aid, "id", lib_faid(known, aid)
    xkey = gr_xref(faid)
    if xkey is not None and xkey in known:
        if known[xkey] is None:
            return None, "xref-ambiguous", None
        ax = known[xkey]
        return ax, "gr-link", lib_faid(known, ax)
    for nm in ((lk_author or {}).get("authorName"), seed_name):
        key = "name:" + norm(nm)
        if nm and key in known:
            aid = known[key]
            return aid, "name-collision", lib_faid(known, aid)
    return None, "", None


def record_known(known, lk_author, seed_name, aid):
    """Keep the resolved author identity for subsequent rows."""
    if aid is None:
        return
    known.setdefault("name:" + norm(seed_name), aid)
    xkey = gr_xref((lk_author or {}).get("foreignAuthorId"))
    if xkey is not None:
        known.setdefault(xkey, aid)

def all_books_of(client, authors):
    """Walk author catalogues and deduplicate rows without an unpaged book read."""
    seen, out = set(), []
    for a in authors:
        aid = a.get("id") if isinstance(a, dict) else None
        if aid is None:
            continue
        for x in client.req("GET", f"book?authorId={aid}") or []:
            if not isinstance(x, dict):
                continue
            key = catalogue_key(x)
            if key is not None:
                if key in seen:
                    continue
                seen.add(key)
            out.append(x)
    return out


def catalogue_key(x):
    """Identify a catalogue row by local ID, foreign ID, or author and normalized title."""
    if not isinstance(x, dict):
        return None
    if x.get("id") is not None:
        return ("id", x.get("id"))
    if x.get("foreignBookId") is not None:
        return ("foreignBookId", str(x.get("foreignBookId")))
    aid = x.get("authorId")
    if aid is None and isinstance(x.get("author"), dict):
        aid = x["author"].get("id")
    title = norm(str(x.get("titleSlug") or x.get("title") or ""))
    if aid is None or not title:
        return None
    return ("authorTitle", aid, title)


def all_books(client):
    """Read current author catalogues."""
    authors = [a for a in (client.req("GET", "author") or []) if isinstance(a, dict)]
    return all_books_of(client, authors)


def author_rows(client, aid):
    """Read only the rows belonging to the requested author."""
    return [x for x in (client.req("GET", f"book?authorId={aid}") or []) if isinstance(x, dict)
            and (x.get("authorId") == aid or
                 (isinstance(x.get("author"), dict) and x["author"].get("id") == aid))]

def ambiguous_candidates(rows_of, match, seed_title=None):
    """Find catalogue candidates to report when matching cannot choose a row."""
    rows_of = [x for x in rows_of if not is_omnibus(x.get("title"), seed_title)]
    title = match.get("title") or ""
    exact = [x for x in rows_of if norm(x.get("title") or "") == norm(title)]
    if len(exact) > 1:
        return exact
    want = strip_subtitle(title)
    return [x for x in rows_of if strip_subtitle(x.get("title") or "") == want
            and _loose_row_ok(x.get("title"), title, seed_title)]
