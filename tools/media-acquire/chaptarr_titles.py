"""Title normalization and edition suffix rules."""

import re
import unicodedata


def norm(s):
    """Match key: casefold, fold umlauts both ways (a-umlaut<->ae, o-umlaut<->oe, u-umlaut<->ue, sharp-s<->ss),
    strip punctuation, collapse spaces."""
    s = (s or "").casefold()
    for um, flat in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(um, flat)
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _title_cut(t, colon_needs_space=False):
    """Return the shared boundary between a title and its suffix.

    The alias tier requires whitespace after a colon before treating it as a subtitle
    delimiter. Both callers use the same boundaries for dashes and parentheses."""
    colon = t.find(": ") if colon_needs_space else t.find(":")
    return min([i for i in (colon, t.find("\u2014"), t.find("\u2013"), t.find(" - "),
                            t.find("(")) if i >= 0] or [len(t)])


def strip_subtitle(title):
    """norm() of the title cut at the first ':', em/en dash, ' - ' or '(' -- subtitle,
    edition tag, parenthetical (falls back to the full normalised title when nothing is left)."""
    t = title or ""
    return norm(t[:_title_cut(t)]) or norm(t)


DERIVATIVE_RE = re.compile(
    r"\b(?:graphic|adapt\w*|abridged|study guide|novel-ties|plays?|summary|children|versione"
    r"|book \d+|workbook|sparknotes|cliffsnotes)\b", re.I)


def _derivative(x):
    """True when the part after the main title (subtitle / edition tag) marks a derivative."""
    t = x.get("title") or ""
    return bool(DERIVATIVE_RE.search(t[_title_cut(t):]))



# A weak exact row may yield only to another edition of the same work.
# Inspect the whole suffix, including any subtitle before a parenthetical.
EDITION_MARKER_PAREN_WORDS = ("hardcover", "paperback", "edition", "classics", "ausgabe",
                              "collector")
EDITION_MARKER_SUBTITLES = (": a novel", ": roman", ": novelle")
# Marker groups may include these publisher and descriptor words.
# Each other token must be an edition marker word.
EDITION_MARKER_FILLER_WORDS = ("a", "the", "penguin", "reclam", "taschenbuch", "modern",
                               "library", "große")

# Casefolded whole-word lookups for the marker rule, umlaut-safe: 'große' folds to 'grosse' and
# the letters ö ä ü ß stay intact, while digits and ':' ';' ',' '-' split words (never glue them).
_WORD_RE = re.compile(r"[^\W\d_]+")
_EDITION_MARKER_WORDS = frozenset(w.casefold() for w in EDITION_MARKER_PAREN_WORDS)
_EDITION_MARKER_FILLERS = frozenset(w.casefold() for w in EDITION_MARKER_FILLER_WORDS)


def _trailing_paren_group(t):
    """(start, inner text) of the parenthetical group closing at the very end of t (nesting
    aware), or None when t does not end with a balanced group."""
    if not t.endswith(")"):
        return None
    depth = 0
    for i in range(len(t) - 1, -1, -1):
        if t[i] == ")":
            depth += 1
        elif t[i] == "(":
            depth -= 1
            if depth == 0:
                return i, t[i + 1:len(t) - 1]
    return None


def _marker_tokens(inner):
    """The casefolded whole WORDS inside a parenthetical: runs of letters split on any non-letter,
    so digits, ':' ';' ',' and '-' separate words (they never glue two together) and umlauts stay
    intact -- 'classicsmith' is one token, never 'classics' + 'smith'."""
    return [w.casefold() for w in _WORD_RE.findall(inner)]


def _is_marker_group(inner):
    """A parenthetical that is a clean EDITION MARKER: no ':' ';' ',' anywhere, at least one WHOLE
    marker word, and no token that is neither a marker nor an allowed filler. A marker word buried
    in a longer token ('Classicsmith') or sharing the group with a real work name
    ('Der Schatten am Hafen: Ausgabe') is therefore not a marker group."""
    if any(ch in inner for ch in ":;,"):
        return False
    words = _marker_tokens(inner)
    return (any(w in _EDITION_MARKER_WORDS for w in words)
            and all(w in _EDITION_MARKER_WORDS or w in _EDITION_MARKER_FILLERS for w in words))


def is_edition_marker_tail(tail):
    """Check that the entire suffix consists of genre or edition markers.

    Each trailing parenthetical must be flat and contain a whole edition-marker
    word with only allowed words around it. After stripping those groups and
    terminal punctuation, any remaining subtitle must be a recognized genre."""
    t = (tail or "").strip().casefold()
    if not t:
        return False
    depth = 0
    for ch in t:
        if ch == "(":
            depth += 1
            if depth > 1:
                return False            # nested parentheses: fail closed, never peeled
        elif ch == ")":
            depth -= 1
    while True:
        group = _trailing_paren_group(t)
        if group is None:
            break
        if not _is_marker_group(group[1]):
            return False
        t = t[:group[0]].rstrip()
    rem = t.rstrip(" .")
    return not rem or rem in EDITION_MARKER_SUBTITLES


def _subtitle_tail(x):
    """What strip_subtitle cuts off the end of a catalogue row's title (the find_target tiers)."""
    t = x.get("title") or ""
    return t[_title_cut(t):]


def _alias_head_norm(title):
    """norm() of a catalogue row's main title as the ALIAS tier cuts it -- the same single
    _title_cut parse behind _alias_tail, with colon_needs_space=True (a bare
    ':' is not a subtitle lead-in here, so 'Mondglas:Roman' stays one title). A row belongs to the
    alias tier's stripped candidates when this equals the alias's catalogue title."""
    t = title or ""
    return norm(t[:_title_cut(t, colon_needs_space=True)])


def _alias_tail(x):
    """The part the ALIAS tier cuts off the end of a catalogue row's title -- the WHOLE subtitle and
    trailing group(s) together -- split by the one shared parse (_title_cut, colon_needs_space=True)
    that also names the head in _alias_head_norm. It hands is_edition_marker_tail -- the SAME rule
    find_target's _subtitle_tail feeds -- the whole cut-off part, so 'Mondglas: Roman (Taschenbuch
    Ausgabe)', 'Mondglas (Hardcover) (Reclam Ausgabe)' and a non-colon ' - Reclam' all reach the marker
    rule the way they do in find_target: one split, one rule, both tiers."""
    t = x.get("title") or ""
    head = t[:_title_cut(t, colon_needs_space=True)].rstrip()
    return t[len(head):].strip() if len(head) < len(t) else ""
