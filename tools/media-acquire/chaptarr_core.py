"""Shared Chaptarr API client, catalogue matching and payload helpers."""

import json
import os
import re
import sys

from chaptarr_api import (
    Client, SettingsError, ToolError, _is_ebook_marker, _is_media_marker, _letters,
    build_add_payload, check_guard, configured_client, pick_ebook_item, redact_key,
    resolve_ctx,
)
from chaptarr_lookup import (
    ARTICLES, GR_FAID, GR_LINK, _lookup_author_id, _short, author_key, author_name_of,
    collapse_editions, drop_article, gr_xref, known_authors, link_xref, lookup_match,
    near_titles, relaxed_hit,
)
from chaptarr_title_matching import _loose_row_ok, is_omnibus, loose_title_ok
from chaptarr_titles import (
    DERIVATIVE_RE, EDITION_MARKER_FILLER_WORDS, EDITION_MARKER_PAREN_WORDS,
    EDITION_MARKER_SUBTITLES, _alias_head_norm, _alias_tail, _derivative, _subtitle_tail,
    _title_cut, is_edition_marker_tail, norm, strip_subtitle,
)

# A weak exact tier falls through to the next tier.
EXACT_TIER_MIN_VOTES = 100
# A close result requires unique language evidence to resolve.
CLOSE_TIE_RATIO = 0.8


def _tier_weak(exact):
    """Return whether the highest-voted non-derivative exact row falls below the floor."""
    rest = [x for x in exact if not _derivative(x)]
    return bool(rest) and max(row_votes(x) for x in rest) < EXACT_TIER_MIN_VOTES


def weak_exact_keep(exact, target, tail_of):
    """Resolve a weak exact tier after checking a lower tier.

    A winner from the exact tier keeps its place. A candidate outside the exact tier
    must have more votes and an edition-marker suffix to replace the exact rows.
    Otherwise keep a sole exact row or return None for an unresolved tie."""
    if target is not None and any(target is x for x in exact):
        return target
    if (target is not None
            and row_votes(target) > max(row_votes(x) for x in exact)
            and is_edition_marker_tail(tail_of(target))):
        return target
    return exact[0] if len(exact) == 1 else None


_LANG_FIELDS = ("language", "languageCode", "originalLanguage", "lang")
_DE_TITLE_RE = re.compile(r"[\u00e4\u00f6\u00fc\u00df\u00c4\u00d6\u00dc]"
                          r"|\b(?:der|die|das|dem|den|des|ein|eine|und|oder|von|im|aus|mit|"
                          r"nach|am|zum)\b", re.I)
_EN_TITLE_RE = re.compile(r"\b(?:the|a|an|of|on|in|and|to|for|with)\b", re.I)


def row_votes(x):
    """Chaptarr `ratings.votes` as a number; absent or NaN is no evidence at all (0)."""
    r = x.get("ratings")
    v = r.get("votes") if isinstance(r, dict) else None
    return v if isinstance(v, (int, float)) and v == v else 0     # NaN -> 0


def tier_floor(cands):
    """Apply the exact tier's votes floor when any candidate has positive votes."""
    return EXACT_TIER_MIN_VOTES if any(row_votes(x) > 0 for x in cands) else None


def row_lang(x):
    """The language a catalogue row actually carries: a two-letter code in its language field
    when it has one, else a title heuristic (German diacritics or a German function word -> 'de',
    an English function word -> 'en'), else None. None means the row says nothing, so it is never
    a mismatch: the seed row's language is a preference, never a filter."""
    for k in _LANG_FIELDS:
        v = x.get(k)
        if isinstance(v, str) and len(v.strip()) == 2:
            return v.strip().lower()
    t = x.get("title") or ""
    if _DE_TITLE_RE.search(t):
        return "de"
    if _EN_TITLE_RE.search(t):
        return "en"
    return None


def tier_pick(cands, seed_id, floor=None, seed_lang=None, *, out=print):
    """Return the chosen row, derivative count and decision rule for one title tier.

    Discard derivative editions and check the vote floor first. A clear votes leader
    wins. A close band needs a unique match in the seed language. Without votes,
    a unique earliest release date can break a tie among fully dated candidates."""
    rest = [x for x in cands if not _derivative(x)]
    dropped = len(cands) - len(rest)
    if not rest:
        return None
    top = max(row_votes(x) for x in rest)
    if floor is not None and top < floor:
        return None
    picked = rule = None
    if len(rest) == 1:
        picked, rule = rest[0], "votes"
    else:
        band = [x for x in rest if row_votes(x) >= CLOSE_TIE_RATIO * top] if top > 0 else rest
        if len(band) == 1:
            picked, rule = band[0], "votes"
        else:
            hits = ([x for x in band if row_lang(x) == seed_lang]
                    if seed_lang in ("de", "en") else [])
            if len(hits) == 1:
                picked, rule = hits[0], "lang"
            elif top == 0:
                dated = [x for x in band if x.get("releaseDate")]
                if len(dated) == len(band):
                    first = min(str(x["releaseDate"]) for x in dated)
                    best = [x for x in dated if str(x["releaseDate"]) == first]
                    if len(best) == 1:
                        picked, rule = best[0], "date"
    if picked is None:
        return None
    if len(cands) > 1 or dropped:
        out(f"TIEBREAK {seed_id} picked={picked.get('title')} dropped={dropped} rule={rule}")
    return picked, dropped, rule


def find_target(rows_of, fbid, match, seed_id="?", seed_title=None, seed_lang=None, *,
                out=print, title_aliases=None, alias_seed_title=None):
    """Resolve a unique catalogue row through foreign ID, exact title, stripped title or alias.

    Omnibus filtering runs before all tiers. Foreign IDs and stripped titles require a
    compatible title. A lower tier can displace an exact row below the votes floor
    only under the edition-marker rule. Supply title_aliases to reuse a validated
    table and alias_seed_title to use a separate title for alias lookup."""
    rows_of = [x for x in rows_of if not is_omnibus(x.get("title"), seed_title)]
    title = match.get("title") or ""
    if fbid is not None:
        found = next((x for x in rows_of if str(x.get("foreignBookId")) == str(fbid)), None)
        if found is not None and _loose_row_ok(found.get("title"), title, seed_title):
            return found
    exact = [x for x in rows_of if norm(x.get("title") or "") == norm(title)]
    picked = tier_pick(exact, seed_id, floor=EXACT_TIER_MIN_VOTES,
                       seed_lang=seed_lang, out=out) if exact else None
    if picked is not None:
        return picked[0]
    weak = _tier_weak(exact)
    last_resort = exact[0] if len(exact) == 1 else None
    want = strip_subtitle(title)
    loose = [x for x in rows_of if strip_subtitle(x.get("title") or "") == want
             and _loose_row_ok(x.get("title"), title, seed_title)]
    picked = tier_pick(loose, seed_id, floor=tier_floor(loose),
                       seed_lang=seed_lang, out=out) if loose else None
    target = picked[0] if picked is not None else \
        title_alias_target(rows_of, seed_id, title, alias_seed_title or seed_title, seed_lang=seed_lang,
                           out=out, title_aliases=title_aliases)
    if weak:
        return weak_exact_keep(exact, target, _subtitle_tail)
    if last_resort is not None and (target is None or row_votes(target) <= row_votes(last_resort)):
        return last_resort
    return target




class AliasTableError(Exception):
    """The configured title alias file could not be read or validated."""


ALIASES_ENABLED = True
_reported_missing_aliases = set()


def _missing_aliases(path):
    if path not in _reported_missing_aliases:
        _reported_missing_aliases.add(path)
        message = "configured file is missing" if path else "CHAPTARR_TITLE_ALIASES is unset"
        print(f"Title aliases: {message}; using no title aliases.", file=sys.stderr)
    return {}


def load_title_aliases(path=None, *, required=False):
    """Read the exact (row, normalized seed title) aliases from a JSON document."""
    path = path or os.getenv("CHAPTARR_TITLE_ALIASES")
    if not path:
        if required:
            raise AliasTableError("A title alias file is required.")
        return _missing_aliases(None)
    try:
        with open(path, encoding="utf-8") as f:
            entries = json.load(f)["aliases"]
        if not isinstance(entries, list):
            raise ValueError("aliases is not a list")
        table = {}
        for e in entries:       # every entry must be usable: a half-bad table is not a table
            if not (isinstance(e, dict) and isinstance(e.get("row"), str) and e["row"].strip()
                    and isinstance(e.get("seed"), str) and e["seed"].strip()):
                raise ValueError(f"bad entry {e!r}")
            cat = e.get("catalogue")
            fid = e.get("foreignBookId")
            has_cat = isinstance(cat, str) and cat.strip()
            # if foreignBookId key is present, it must be a non-empty string
            if "foreignBookId" in e and not (isinstance(fid, str) and fid.strip()):
                raise ValueError(f"bad entry {e!r}: foreignBookId must be a non-empty string")
            has_fid = isinstance(fid, str) and fid.strip()
            if not (has_cat or has_fid):
                raise ValueError(f"bad entry {e!r}")
            table[(e["row"], norm(e["seed"]))] = (cat if has_cat else None, e)
        return table
    except FileNotFoundError:
        if required:
            raise AliasTableError("The named title alias file does not exist.") from None
        return _missing_aliases(os.fspath(path))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise AliasTableError(f"Title alias table is unusable ({type(error).__name__}).") from None


def title_alias_target(rows_of, seed_id, match_title, seed_title=None, seed_lang=None, *,
                       out=print, title_aliases=None):
    """Resolve a row-scoped alias using the supplied table or the configured file."""
    if not ALIASES_ENABLED:
        return None
    rows_of = [x for x in rows_of if not is_omnibus(x.get("title"), seed_title or match_title)]
    table = load_title_aliases() if title_aliases is None else title_aliases
    hit = next((table[k] for k in ((seed_id, norm(t)) for t in (match_title, seed_title) if t)
                if k in table), None)
    if hit is None:
        return None
    cat_title, entry = hit
    fid = entry.get("foreignBookId")
    if isinstance(fid, str) and fid.strip():
        cands = [x for x in rows_of if str(x.get("foreignBookId") or "") == fid
                 and (not cat_title or loose_title_ok(x.get("title"), cat_title))]
        if len(cands) != 1:
            return None
        out(f"TITLE-ALIAS {seed_id} via=alias seed={entry['seed']} got={cands[0].get('title')}")
        return cands[0]
    cands = [x for x in rows_of if norm(x.get("title") or "") == norm(cat_title)]
    picked = tier_pick(cands, seed_id, floor=EXACT_TIER_MIN_VOTES,
                       seed_lang=seed_lang, out=out) if cands else None
    if picked is not None:
        out(f"TITLE-ALIAS {seed_id} via=alias seed={entry['seed']} got={picked[0].get('title')}")
        return picked[0]
    weak = _tier_weak(cands)
    last_resort = cands[0] if len(cands) == 1 else None

    # Apply the same suffix rules to the alias catalogue title as to a direct match.
    target_norm = norm(cat_title)
    stripped_cands = [x for x in rows_of
                      if _alias_head_norm(x.get("title")) == target_norm
                      and loose_title_ok(x.get("title"), cat_title)]
    picked = tier_pick(stripped_cands, seed_id, floor=tier_floor(stripped_cands),
                       seed_lang=seed_lang, out=out) if stripped_cands else None
    target = picked[0] if picked is not None else None
    if weak:
        target = weak_exact_keep(cands, target, _alias_tail)
    elif last_resort is not None and (target is None or
                                      row_votes(target) <= row_votes(last_resort)):
        target = last_resort
    if target is None:
        return None
    out(f"TITLE-ALIAS {seed_id} via=alias seed={entry['seed']} got={target.get('title')}")
    return target
