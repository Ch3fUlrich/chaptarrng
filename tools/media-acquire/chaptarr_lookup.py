"""Author identity and catalogue lookup."""

import datetime
import json
import math
import re
import urllib.parse

from chaptarr_title_matching import is_omnibus, loose_title_ok
from chaptarr_titles import _derivative, norm, strip_subtitle


def author_name_of(rec):
    """Author name on a Chaptarr record: top-level authorName, else the nested
    author object, else a plain string."""
    n = rec.get("authorName")
    if isinstance(n, str) and n.strip():
        return n
    a = rec.get("author")
    if isinstance(a, dict):
        return a.get("authorName") or a.get("name") or ""
    if isinstance(a, str):
        return a
    return ""


def author_key(row, lk_author):
    """Identity of a row's author: the lookup's foreignAuthorId, else the seed name."""
    return str((lk_author or {}).get("foreignAuthorId") or "name:" + norm(row["author"]))


GR_LINK = re.compile(r"goodreads\.com/author/show/(\d+)")
GR_FAID = re.compile(r"gr:\d+$")


def gr_xref(faid):
    """-> the `xref:` key of a namespaced goodreads lookup id (`gr:<n>`); a bare digit id never
    cross-references (no coercion)."""
    m = GR_FAID.match(str(faid or ""))
    return "xref:" + m.group(0) if m else None


def link_xref(link):
    """-> the `xref:gr:<n>` key a Chaptarr author link carries (url, incl. the slug form
    .../author/show/90101.Ada_Briar, or the name field), else None."""
    for field in ("url", "name"):
        m = GR_LINK.search(str(link.get(field) or ""))
        if m:
            return "xref:gr:" + m.group(1)
    return None


def known_authors(client):
    """-> {author key: Chaptarr author id} for every author already in Chaptarr (by
    foreignAuthorId; the name key is only the fallback for lookups without one). A library author's
    goodreads links[] is indexed in the SEPARATE `xref:gr:<n>` key space (value None = more than one
    library author carries that id), and `lib:<author id>` keeps that author's live foreignAuthorId
    for the collision diagnostics."""
    known = {}
    for x in client.req("GET", "author") or []:
        if not isinstance(x, dict):
            continue
        aid = x.get("id")
        if x.get("foreignAuthorId") is not None:
            known[str(x["foreignAuthorId"])] = aid
            known["lib:" + str(aid)] = str(x["foreignAuthorId"])
        known.setdefault("name:" + norm(x.get("authorName") or ""), aid)
        for link in x.get("links") or []:
            if not isinstance(link, dict):
                continue
            key = link_xref(link)
            if key is not None:
                known[key] = None if (key in known and known[key] != aid) else aid
    return known


ARTICLES = ("the", "a", "an", "der", "die", "das", "ein", "eine", "le", "la", "les", "el", "il")


def drop_article(n):
    """norm()ed title without ONE leading article (only when something remains)."""
    w = n.split(" ", 1)
    return w[1] if len(w) == 2 and w[0] in ARTICLES else n


def _short(s, n=80):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[:n - 1] + "\u2026"


def near_titles(res, k=3):
    """First `k` distinct returned titles (<=80 chars each) for the why= diagnostics."""
    out = []
    for r in res:
        t = _short(r.get("title")) if isinstance(r, dict) else ""
        if t and t not in out:
            out.append(t)
    return out[:k]


def relaxed_hit(res, row):
    """-> the single lookup result whose author matches exactly and whose title equals the seed
    title once a leading article is dropped OR the subtitle/edition tag is cut on both sides, else
    None. Fails closed: derivative editions are ignored; more than one distinct work
    (foreignBookId) among the candidates -> None; a qualifying candidate with an empty/missing
    foreignBookId -> None (never skipped, even when another candidate has an id).
    strip_subtitle/drop_article work on norm()ed (casefolded) titles, so case never matters.
    The subtitle cut is a lower tier, so a candidate it names has
    to pass the whitelist loose_title_ok as well -- cutting to the same head only says the two
    titles SHARE a main title, not that the rest of the row is the same work. What a row may add is
    an edition marker or one genre word and nothing else, so seed "Saffron Atlas" no longer matches
    "Saffron Atlas: Sundial" (a different work) and still matches "Saffron Atlas: A Novel" (a genre marker of it).
    The article branch is a same-title equality with no remainder."""
    want, want_author = norm(row["title"]), norm(row["author"])
    cands = {}
    for r in res:
        if (not isinstance(r, dict) or norm(author_name_of(r)) != want_author or _derivative(r)
                or is_omnibus(r.get("title"), row.get("title"))):
            continue
        t = r.get("title") or ""
        if not (drop_article(norm(t)) == drop_article(want) or
                (strip_subtitle(t) == strip_subtitle(row["title"])
                 and loose_title_ok(t, row["title"]))):
            continue
        key = str(r.get("foreignBookId") if r.get("foreignBookId") is not None else "").strip()
        if not key:
            return None
        cands.setdefault(key, r)
    return next(iter(cands.values())) if len(cands) == 1 else None


def lookup_match(client, row, collapse=False, info=None):
    """-> the single lookup result matching the row exactly, else None (never guess).

    Term order: isbn:<isbn>, plain isbn (only when the row has one), then
    "title author". The first term with exactly one distinct normalised match wins;
    a term with >1 distinct matches is ambiguous and ends the search, unless `collapse`
    (opt-in, title+author term only - never an ISBN term) finds them to be editions of one work (collapse_editions).
    When no term has an exact hit, relaxed_hit (exact author + leading article dropped or subtitle cut,
    exactly one distinct work) may still match (info["relaxed"]).
    `info` (optional dict) receives the diagnosis (title-mismatch also info["near"], <=3 returned titles): why = nohit | title-mismatch(<n results>) |
    ambiguous(<n>) | collapse-refused(<n>); collapsed = True when an edition collapse picked the hit."""
    terms = []
    isbn = row.get("isbn") or ""
    if isbn:
        terms += [f"isbn:{isbn}", isbn]
    terms.append(f"{row['title']} {row['author']}".strip())
    nres, last = 0, []
    for term in terms:
        res = client.req("GET", f"book/lookup?{urllib.parse.urlencode({'term': term})}") or []
        nres = sum(1 for r in res if isinstance(r, dict))      # last term = title+author
        last = res
        seen, hits = set(), []
        for r in res:
            if not isinstance(r, dict):
                continue
            if norm(r.get("title") or "") != norm(row["title"]) or \
                    norm(author_name_of(r)) != norm(row["author"]):
                continue
            key = str(r["foreignBookId"]) if r.get("foreignBookId") is not None else \
                json.dumps([norm(r.get("title") or ""), norm(author_name_of(r)),
                            r.get("id")], sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            hits.append(r)
        if len(hits) > 1:
            canon = collapse_editions(hits) if collapse and term == terms[-1] else None
            if canon is None:
                if info is not None:
                    info["why"] = (f"collapse-refused({len(hits)})" if collapse
                                   and term == terms[-1] else f"ambiguous({len(hits)})")
                return None
            hits = [canon]
            if info is not None:
                info["collapsed"] = True
        if len(hits) == 1:
            return hits[0]
    hit = relaxed_hit(last, row) if nres else None
    if hit is not None:
        if info is not None:
            info["relaxed"] = True
        return hit
    if info is not None:
        info["why"] = f"title-mismatch({nres})" if nres else "nohit"
        if nres:
            info["near"] = near_titles(last)
    return None


def _lookup_author_id(r):
    a = r.get("author")
    fid = a.get("foreignAuthorId") if isinstance(a, dict) else None
    return str(fid) if fid not in (None, "") else None


def collapse_editions(hits):
    """-> the one canonical lookup hit when `hits` (same exact normalised title+author,
    filtered by lookup_match) are editions of one work, else None (true ambiguity, fail
    closed). Editions = every hit carries the same non-empty foreignAuthorId, no hit pair
    disagrees on language/mediaType/format where present, and the pick is the unique
    hit with most finite ratings.votes (all hits must carry them), else (the vote leaders
    all dated) the unique earliest releaseDate; anything else is None. A hit with data
    never beats one without."""
    ids = {_lookup_author_id(r) for r in hits}
    if len(ids) != 1 or None in ids:
        return None
    for k in ("language", "languages", "mediaType", "format"):
        if len({json.dumps(r.get(k), sort_keys=True) for r in hits if k in r}) > 1 or \
                (any(k in r for r in hits) and not all(k in r for r in hits)):
            return None

    def votes(r):
        v = r.get("ratings")
        v = v.get("votes") if isinstance(v, dict) else None
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        return v if (isinstance(v, int) or math.isfinite(v)) and v >= 0 else None

    def day(r):
        d = str(r.get("releaseDate") or "")[:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            return None
        try:
            datetime.date.fromisoformat(d)
        except ValueError:
            return None
        return d
    best = hits
    if any(votes(r) is not None for r in hits) and not all(votes(r) is not None for r in hits):
        return None             # mixed: a hit with votes never loses to one without
    if all(votes(r) is not None for r in hits):
        top = max(votes(r) for r in hits)
        best = [r for r in hits if votes(r) == top]
        if top > 0 and len(best) == 1:
            return best[0]
    if not all(day(r) for r in best):
        return None
    first = min(day(r) for r in best)
    best = [r for r in best if day(r) == first]
    return best[0] if len(best) == 1 else None
