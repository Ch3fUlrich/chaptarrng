"""Omnibus and lower-tier title matching."""

import re
import unicodedata

from chaptarr_titles import (
    EDITION_MARKER_SUBTITLES, _EDITION_MARKER_FILLERS, _EDITION_MARKER_WORDS,
    _WORD_RE, is_edition_marker_tail, norm,
)


_OMNIBUS_JOIN_RE = re.compile(r"\s+(?:-|\u2013|\u2014|/|&|und)\s+|;", re.I)

_DASH_RE = re.compile("[\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u2e3a\u2e3b\ufe58\ufe63\uff0d]")


def _omnibus_form(s):
    """The one form the omnibus rule compares: norm()'s letter folding (casefold, ß->ss, umlauts
    flattened, accents stripped) with every dash variant folded to a plain hyphen, but its spaces
    and punctuation kept -- norm() drops them, and the delimiter between two works is exactly what
    the rule has to see."""
    s = (s or "").casefold()
    for um, flat in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(um, flat)
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return _DASH_RE.sub("-", s)


_OMNIBUS_GENRE_WORDS = frozenset(_omnibus_form(s.partition(": ")[2])
                                 for s in EDITION_MARKER_SUBTITLES)


def _seed_prefix_remainder(row_form, seed_form):
    """The row's part beyond a leading seed title, or None when the seed title is not a leading
    WORD of the row: both forms come from _omnibus_form, and the seed counts as a prefix only when
    what follows it is the end of the row, a space or punctuation -- 'Mondglasus' is not 'Mondglas' +
    'us'. Nothing here answers 'not an omnibus': the caller falls back to the whole-title rule
    whenever the seed is not a prefix."""
    if not seed_form or not row_form.startswith(seed_form):
        return None
    rest = row_form[len(seed_form):]
    return None if rest and rest[0].isalnum() else rest


def _omnibus_part_is_work(part):
    """True when one joiner-separated part of a title names a work on its own: two or more real
    words, or a single one of five letters and up. A bare numeral or roman numeral ('3', 'II'), a
    volume marker ('Band 3'), one of the genre words (_OMNIBUS_GENRE_WORDS: 'Roman', 'Novelle',
    'a novel') and a part made only of the edition-marker / filler words ('Reclam Ausgabe') name no
    work -- they are details of an edition or of the work in front of them, not another title."""
    p = _omnibus_form(part or "").strip().rstrip(".")
    if p in _OMNIBUS_GENRE_WORDS:
        return False
    words = [w for w in _WORD_RE.findall(p) if len(w) >= 3]
    if not words:
        return False
    if all(w in _EDITION_MARKER_WORDS or w in _EDITION_MARKER_FILLERS for w in words):
        return False
    return len(words) >= 2 or max(len(w) for w in words) >= 5


def _omnibus_remainder_is_second_work(remainder):
    """What a row adds BEYOND a leading seed title: nothing, a ': subtitle' or an edition tag
    continue the seed's own work; a joiner that leads another work-like part (' - Nebelglas',
    '; Nebelglas', ' / Kranichschnee') makes the row an omnibus."""
    if not remainder.strip() or remainder.lstrip().startswith(":"):
        return False
    if not _OMNIBUS_JOIN_RE.match(remainder):
        return False
    parts = _OMNIBUS_JOIN_RE.split(remainder)
    return sum(1 for p in parts if _omnibus_part_is_work(p)) >= 1


def is_omnibus(title, seed_title=None):
    """Identify catalogue titles that list more than one work.

    A normalized seed title qualifies as one work even if it contains a joiner.
    When the seed is a whole-word prefix, look for a joiner introducing a second
    work after that prefix. Otherwise count work-like parts across the entire title."""
    t = title or ""
    t_form = _omnibus_form(t)
    s_form = _omnibus_form(seed_title) if seed_title else ""
    if s_form:
        if norm(t) == norm(seed_title):
            return False
        remainder = _seed_prefix_remainder(t_form, s_form)
        if remainder is not None:
            return _omnibus_remainder_is_second_work(remainder)
    parts = _OMNIBUS_JOIN_RE.split(t_form)
    return sum(1 for p in parts if _omnibus_part_is_work(p)) >= 2


_LOOSE_TAIL_SEP_RE = re.compile(r"^(?::|;|-)\s*(.*)$")


def _literal_remainder(title, folded_rem):
    """The literal part of a title whose _omnibus_form is FOLDED_REM (a suffix of the folded
    title). is_edition_marker_tail keeps its umlauts ('(Große Ausgabe)' holds a filler with a
    sharp-s in it) while the word-boundary cut needs the folded form, so the two have to be
    bridged: the fold maps one character to one or more and never deletes one, so the suffix is
    the last literal part that folds to exactly FOLDED_REM; no such part (a cut that landed inside
    one expanded character) hands the marker rule the folded text instead -- it fails closed."""
    if not folded_rem:
        return ""
    for i in range(len(title) - 1, -1, -1):
        if _omnibus_form(title[i:]) == folded_rem:
            return title[i:]
    return folded_rem


def _loose_remainder_ok(remainder, literal=""):
    """True when what a row adds beyond the compared title is an allowance the whitelist knows:
    an EMPTY remainder (punctuation only -- 'Mondglas.' and 'Zinnvögel -' name no second work), an
    EDITION MARKER tail (is_edition_marker_tail) or exactly one genre word (roman / novelle /
    a novel, the parts of EDITION_MARKER_SUBTITLES past their ': ') behind a ':' / ';' / dash,
    which names the genre of the work in front of it and no second work. False for None (the
    compared title is not a leading WORD of the row) and for everything else."""
    if remainder is None:
        return False
    body = remainder.strip()
    if not any(c.isalnum() for c in body):
        return True
    if is_edition_marker_tail(literal or remainder):
        return True
    cut = _LOOSE_TAIL_SEP_RE.match(body)
    return bool(cut) and cut.group(1).strip().rstrip(".") in _OMNIBUS_GENRE_WORDS


def loose_title_ok(row_title, tier_title):
    """The whitelist a lower tier applies to the row it is about to pick: True when the row title
    is norm-equal to the title the tier compared (the exact tier's own test), or the two differ by
    nothing but an allowance _loose_remainder_ok accepts AT A WORD BOUNDARY -- the same
    _omnibus_form / _seed_prefix_remainder machinery as the omnibus guard (ß and the dash variants
    folded, the delimiter kept, 'Mondglasus' is not 'Mondglas' + 'us'). Either direction counts: the row
    may add the allowance ('Zinnvögel: Roman' for 'Zinnvögel') or be the shorter spelling of
    the same title ('Frostsegel' for 'Frostsegel: A Novel'). A row that does not start with the compared
    title at all -- 'Gesammelte Werke (Zinnvögel / Ader aus Kalk)' for 'Zinnvögel' -- is not
    accepted however it reads, so an empty tier is a fall-through (None -> PENDING), never a
    guess. With no tier title to compare to (empty) nothing is accepted."""
    r, k = _omnibus_form(row_title or ""), _omnibus_form(tier_title or "")
    if not r or not k:
        return False
    if norm(row_title) == norm(tier_title):
        return True
    rem = _seed_prefix_remainder(r, k)
    if rem is not None and _loose_remainder_ok(rem, _literal_remainder(row_title, rem)):
        return True
    rem = _seed_prefix_remainder(k, r)
    return rem is not None and _loose_remainder_ok(rem, _literal_remainder(tier_title, rem))


def _loose_row_ok(row_title, match_title, seed_title):
    """loose_title_ok against EITHER name a seed row goes by -- the lookup/match title and the
    seed's own title, which differ for a translated work (a translated title may have a different catalogue title): a row the tier can name under
    either spelling is that work, a row it can name under neither is not."""
    return (loose_title_ok(row_title, match_title)
            or loose_title_ok(row_title, seed_title))
