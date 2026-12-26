"""Read-only planning for the Chaptarr seed importer."""

import re
import unicodedata
import urllib.parse

from chaptarr_core import _short, author_key, author_name_of, find_target, known_authors, lookup_match, norm
from chaptarr_seed_catalogue import all_books_of, ambiguous_candidates, resolve_known
from chaptarr_seed_io import is_ebook_seed


def plan(client, rows, limit=None, author_fallback=True, *,
         author_aliases=None, title_aliases=None):
    """Classify each row and make a write plan without mutating Chaptarr."""
    author_list = [a for a in (client.req("GET", "author") or []) if isinstance(a, dict)]
    authors = {a.get("id"): a for a in author_list}
    known = known_authors(client)

    books = all_books_of(client, author_list)
    have_foreign, have_ta = set(), set()
    for b in books:
        if not isinstance(b, dict) or b.get("monitored") is False:
            continue
        if b.get("foreignBookId") is not None:
            have_foreign.add(str(b["foreignBookId"]))
        au = b.get("author") if isinstance(b.get("author"), dict) else \
            authors.get(b.get("authorId")) or {}
        have_ta.add((norm(b.get("title") or ""), norm(author_name_of(au))))

    monitored_ids = {b.get("id") for b in books
                     if isinstance(b, dict) and b.get("monitored") is True and b.get("id") is not None}
    lines, adds, counts = [], [], {"add": 0, "present": 0, "unmatched": 0, "skip_type": 0,
                                "deferred": 0, "new_authors": 0, "pending": 0}
    new_keys = set()
    seed_authors, matched_authors, ebook_rows = set(), set(), 0
    seed_order, seed_names = [], {}
    seed_langs = {}
    looked = []
    for row in rows:
        if not is_ebook_seed(row):
            counts["skip_type"] += 1
            lines.append(f"SKIP-TYPE {row['id']}")
            continue
        ebook_rows += 1
        n = norm(row["author"])
        if n not in seed_names:
            seed_names[n] = row["author"]
            seed_order.append(n)
        seed_authors.add(n)
        if (row["lang"] or "").lower() == "de" or n not in seed_langs:
            seed_langs[n] = row["lang"] or ""
        info = {}
        match = lookup_match(client, row, collapse=True, info=info)
        if match is not None and not info.get("relaxed"):
            matched_authors.add(n)
        looked.append((row, match, info))
    author_memo = {}

    def author_level(row):
        """Try a unique author lookup when this author has no exact book match."""
        n = norm(row["author"])
        if n not in author_memo:
            ainfo = {}
            author_memo[n] = author_lookup_match(client, row["author"], ainfo, variants=True,
                                               aliases=author_aliases) + (ainfo,)
        status, payload, ainfo = author_memo[n]
        if status == "ambiguous":
            return None, "", f"author-ambiguous({payload})"
        if status != "ok":
            near = ainfo.get("near")
            return None, "", "author-nohit" + (" near=[" + "; ".join(near) + "]" if near else "")
        aid, kvia, _lib = resolve_known(known, payload, row["author"])
        if kvia == "name-collision":
            return None, "", "author-known-other-id"
        if kvia == "xref-ambiguous":
            return None, "", "author-xref-ambiguous"
        if aid is None:
            tag = "via=author"
            if ainfo.get("alias"):
                tag = f'via=author-alias got="{_short(ainfo["alias"])}"'
            elif ainfo.get("variant"):
                tag = f'via=author-variant got="{_short(ainfo["variant"])}"'
            return ({"title": row["title"], "foreignBookId": None, "author": payload}, tag, "")
        rows_of = [x for x in books if isinstance(x, dict) and
                   (x.get("authorId") == aid or (isinstance(x.get("author"), dict)
                                                 and x["author"].get("id") == aid))]
        target = find_target(rows_of, None, {"title": row["title"]}, row["id"], row["title"],
                             seed_lang=row.get("lang"), title_aliases=title_aliases)
        if target is None:
            return None, "", "title-not-in-catalogue"
        rec = dict(target)

        rec["author"] = payload
        return rec, "via=author-catalogue", ""

    for row, match, info in looked:
        n = norm(row["author"])
        tag, why = "", info.get("why", "")
        if info.get("near"):
            why += " near=[" + "; ".join(info["near"]) + "]"
        if match is None and author_fallback and n not in matched_authors:
            match, tag, why = author_level(row)
        if match is None:
            counts["unmatched"] += 1
            lines.append(f"UNMATCHED {row['id']} {row['title']} why={why}")
            continue
        fbid = match.get("foreignBookId")
        if tag == "via=author-catalogue":
            present = match.get("monitored") is True or match.get("id") in monitored_ids
        else:
            present = (fbid is not None and str(fbid) in have_foreign) or \
                (norm(match.get("title") or ""), norm(author_name_of(match))) in have_ta
        if present:
            counts["present"] += 1
            lines.append(f"PRESENT {row['id']}")
            continue
        if limit is not None and len(adds) >= limit:
            counts["deferred"] += 1
            lines.append(f"DEFER {row['id']}")
            continue
        lk_author = match.get("author") if isinstance(match.get("author"), dict) else None
        akey = author_key(row, lk_author)
        aid, kvia, lib = resolve_known(known, lk_author, row["author"])
        if kvia in ("name-collision", "xref-ambiguous"):
            counts["unmatched"] += 1
            lkf = str((lk_author or {}).get("foreignAuthorId") or "")
            if kvia == "name-collision":
                lines.append(f"AUTHOR-NAME-COLLISION {row['id']} {row['author']} lookup={lkf} "
                             f"library={lib} aid={aid}")
                lines.append(f"UNMATCHED {row['id']} {row['title']} why=author-name-collision")
            else:
                lines.append(f"AUTHOR-XREF-AMBIGUOUS {row['id']} {row['author']} lookup={lkf}")
                lines.append(f"UNMATCHED {row['id']} {row['title']} why=author-xref-ambiguous")
            continue
        if aid is not None:
            rows_of = [x for x in books if isinstance(x, dict)
                       and (x.get("authorId") == aid or
                            (isinstance(x.get("author"), dict) and x["author"].get("id") == aid))]
            target = find_target(rows_of, fbid, match, row["id"], row["title"],
                                 seed_lang=row.get("lang"), title_aliases=title_aliases)
            if target is None:
                cands = ambiguous_candidates(rows_of, match, row["title"])
                if len(cands) > 1:
                    lines.append(f"PENDING-AMBIGUOUS {row['id']} n={len(cands)}: " + " | ".join(
                        re.sub(r"\s+", " ", str(x.get("title") or "")).strip()[:80] for x in cands[:10]))
                lines.append(f"PENDING {row['id']} {row['title']} — {row['author']} [{row['lang']}] "
                             f"why=book-not-in-author-catalogue author=known({kvia}) aid={aid}")
                counts["pending"] += 1
                continue
        counts["add"] += 1
        is_new = aid is None and kvia == "" and akey not in new_keys
        adds.append({"row": row, "match": match, "akey": akey, "new": is_new,
                     "aid": aid, "kvia": kvia,
                     "via": "author" if tag.startswith("via=author") and tag != "via=author-catalogue" else ""})
        extra = []
        if kvia:
            extra.append(f"author=known({kvia}) aid={aid}")
        if info.get("collapsed"):
            extra.append(f"collapsed fb={fbid}")
        if info.get("relaxed"):
            extra.append(f'relaxed fb={fbid} got="{_short(match.get("title"))}"')
        if tag:
            extra.append(tag + (f" fb={fbid}" if fbid is not None else ""))
        lines.append(f"ADD {row['id']} {row['title']} — {row['author']} [{row['lang']}]"
                     + ("".join(" " + e for e in extra)))
        if is_new:
            new_keys.add(akey)
            counts["new_authors"] += 1
            lines.append(f"NEWAUTHOR {row['author']}")
    counts.update(ebook_rows=ebook_rows, seed_authors=len(seed_authors),
                  matched_authors=len(matched_authors),
                  unmatched_only_authors=len(seed_authors - matched_authors),
                  unmatched_only_names=[seed_names[x] for x in seed_order
                                        if x not in matched_authors],
                  unmatched_only_langs={seed_names[x]: seed_langs.get(x, "")
                                        for x in seed_order if x not in matched_authors})
    return lines, adds, counts


def select_batch(adds, n, index):
    """Slice distinct authors while keeping their planned rows together."""
    order, by_key = [], {}
    for a in adds:
        if a["akey"] not in by_key:
            by_key[a["akey"]] = []
            order.append(a["akey"])
        by_key[a["akey"]].append(a)
    total = len(order)
    picked = set(order[index * n:(index + 1) * n])
    batch_adds = [a for a in adds if a["akey"] in picked]
    rest_adds = [a for a in adds if a["akey"] not in picked]
    return batch_adds, rest_adds, total, (total + n - 1) // n

_TRANSLIT = (("ё", "e"), ("й", "i"), ("ы", "y"), ("ю", "yu"), ("я", "ya"), ("ж", "zh"),
             ("х", "kh"), ("ц", "ts"), ("ч", "ch"), ("ш", "sh"), ("щ", "shch"))


def name_key(s):
    """Fold transliteration variants for the secondary author-name matching tier."""
    s = unicodedata.normalize("NFKD", (s or "").casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    for a, b in _TRANSLIT:
        s = s.replace(a, b)
    s = "".join({"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "з": "z",
                 "и": "i", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p",
                 "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "ь": "", "ъ": ""}.get(c, c)
                for c in s)
    s = norm(s).replace(" ", "")
    for a, b in (("y", "i"), ("ij", "i"), ("ii", "i"), ("ie", "e"), ("w", "v")):
        s = s.replace(a, b)
    return s


def variant_key(name):
    """Normalize first and last names while ignoring initials and suffixes."""
    n = unicodedata.normalize("NFKD", (name or "").casefold())
    n = "".join(c for c in n if not unicodedata.combining(c))
    toks = []
    for raw in n.replace(",", " ").split():
        if re.fullmatch(r"(?:[a-z]\.)+[a-z]?|[a-z]", raw):
            continue
        t = re.sub(r"[^a-z]", "", raw)
        if t and t not in ("jr", "sr"):
            toks.append(t)
    return (toks[0], toks[-1]) if len(toks) >= 2 else None

def _alias_fold(s):
    """Fold names for exact comparison with a curated author alias."""
    s = unicodedata.normalize("NFKD", (s or "").casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return norm(s.replace("\u00f8", "o").replace("\u0142", "l"))

def author_lookup_match(client, name, info=None, variants=False, *, aliases=None):
    """Return exactly one author or explain why lookup cannot choose one."""
    def collect(results, keyf):
        seen = {}
        for r in results:
            if not isinstance(r, dict) or keyf(r.get("authorName") or "") != keyf(name):
                continue
            faid = r.get("foreignAuthorId")
            if faid is None or str(faid) == "":
                continue
            seen.setdefault(str(faid), r)
        return seen

    def verdict(seen):
        if len(seen) == 1:
            return "ok", next(iter(seen.values()))
        if len(seen) > 1:
            return "ambiguous", len(seen)
        return None

    results = client.req("GET", f"author/lookup?{urllib.parse.urlencode({'term': name})}") or []
    v = verdict(collect(results, norm))
    if v:
        return v
    terms = [t for t in (unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode(),
                         name.split()[-1] if name.split() else "") if t and t != name]
    pool = list(results)
    for t in dict.fromkeys(terms):
        pool += client.req("GET", f"author/lookup?{urllib.parse.urlencode({'term': t})}") or []
    v = verdict(collect(pool, name_key))
    vk = variant_key(name) if variants and not v else None
    if vk:
        seen = {}
        for r in pool:
            faid = r.get("foreignAuthorId") if isinstance(r, dict) else None
            if faid is not None and str(faid) != "" and \
                    variant_key(r.get("authorName") or "") == vk:
                seen.setdefault(str(faid), r)
        v = verdict(seen)
        if v and v[0] == "ok" and info is not None:
            info["variant"] = v[1].get("authorName") or ""
    if variants and not v and norm(name) in (aliases or {}):
        target = aliases[norm(name)]
        res2 = client.req("GET", f"author/lookup?{urllib.parse.urlencode({'term': target})}") or []
        pool += res2
        seen = {}
        for r in res2:
            faid = r.get("foreignAuthorId") if isinstance(r, dict) else None
            if faid is not None and str(faid) != "" and \
                    _alias_fold(r.get("authorName") or "") == _alias_fold(target):
                seen.setdefault(str(faid), r)
        v = verdict(seen)
        if v and v[0] == "ok" and info is not None:
            info["alias"] = v[1].get("authorName") or ""
    if info is not None:
        names = []
        for r in pool:
            n = _short(r.get("authorName")) if isinstance(r, dict) else ""
            if n and n not in names:
                names.append(n)
        info["near"] = names[:3]
    return v or ("nomatch", 0)


def plan_author_lookup(client, names, langs=None):
    """Plan unmonitored author-only adds for authors without a matched seed row."""
    known = known_authors(client)
    lines, adds = [], []
    counts = {"add": 0, "present": 0, "unmatched": 0, "ambiguous": 0, "nomatch": 0, "pending": 0}
    used = set()
    for name in names:
        name_key = "name:" + norm(name)
        if name_key in known:
            counts["present"] += 1
            lines.append(f"AUTHOR-PRESENT {name}")
            continue
        status, payload = author_lookup_match(client, name)
        if status == "ok":
            rec = payload
            faid = str(rec.get("foreignAuthorId"))
            if faid in known or faid in used:
                counts["present"] += 1
                lines.append(f"AUTHOR-PRESENT {name}")
                continue
            used.add(faid)
            counts["add"] += 1
            row = {"id": "au-" + norm(name).replace(" ", "-"), "title": "",
                   "author": name, "lang": (langs or {}).get(name, "")}
            adds.append({"row": row, "match": None, "lk_author": rec,
                         "akey": faid, "new": True})
            lines.append(f"LOOKUP-ADD {name} faid={faid}")
        elif status == "ambiguous":
            counts["ambiguous"] += 1
            counts["unmatched"] += 1
            lines.append(f"LOOKUP-AMBIGUOUS {name} n={payload}")
        else:
            counts["nomatch"] += 1
            counts["unmatched"] += 1
            lines.append(f"LOOKUP-NOMATCH {name}")
    return lines, adds, counts
