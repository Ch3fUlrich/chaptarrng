"""Title, release and overview signals for the language and the audience of a book."""

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class AudienceRules:
    """Compiled audience signals."""

    german: re.Pattern
    english: re.Pattern
    german_seed: re.Pattern


_RULES_FILE = Path(__file__).with_name("book_audience_rules.json")
_GROUPS = ("german", "english", "german_seed")
_GENERIC_GERMAN = (r"kinderohren", r"kinderh(oe|ö)r", r"kinderbuch", r"f(ue|ü)r[ ._-]*kinder")
_GENERIC_ENGLISH = (r"childrens[ ._-]*audiobook", r"children'?s[ ._-]*audiobook", r"for[ ._-]*children")


def load_rules(path=None):
    """Read three lists of regex fragments from a named JSON file or the bundled catalog."""
    with Path(path or _RULES_FILE).open(encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict) or set(data) != set(_GROUPS) or any(
        not isinstance(data[group], list)
        or any(not isinstance(fragment, str) or not fragment.strip() for fragment in data[group])
        for group in _GROUPS
    ):
        raise ValueError("Invalid audience rules: expected german, english and german_seed lists.")
    try:
        # Keep the seed word boundaries separate from the broader curated patterns.
        seed = "|".join(data["german_seed"]) or r"(?!)"
        return AudienceRules(
            re.compile("|".join([*data["german"], *_GENERIC_GERMAN]), re.IGNORECASE),
            re.compile("|".join([*data["english"], *_GENERIC_ENGLISH]), re.IGNORECASE),
            re.compile(r"(?<![a-z0-9])(?:" + seed + r")(?![a-z0-9])", re.IGNORECASE),
        )
    except re.error:
        raise ValueError("Invalid audience rules: expected valid regular expressions.") from None


@lru_cache(maxsize=1)
def default_rules():
    """Load the catalog once for callers that use the bundled rules."""
    return load_rules()


_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss",
                         "Ä": "ae", "Ö": "oe", "Ü": "ue"})


def normalize_signal(text):
    """Normalize signals with ASCII word boundaries."""
    return re.sub(r"[^a-z0-9]+", " ", text.translate(_UMLAUTS).lower()).strip()


DE_MARKERS = ("german", "deutsch", "ungekuerzt", "ungekurzt", "-de-", "hoerbuch",
              "hörbuch", "gekuerzt", "gekürzt")

# A title is too short for stopwords to be reliable. Several are English words.
DE_STOPWORDS = (" und ", " der ", " die ", " das ", " nicht ", " eine ", " einen ",
                " ist ", " wird ", " werden ", " sich ", " auch ", " wie ", " mit ",
                " fuer ", " ueber ", " zwischen ", " haben ", " sind ")


def is_german(*texts, overview=""):
    """Match German orthography, release markers or two distinct overview stopwords."""
    raw = " ".join(t or "" for t in texts)
    if any(ch in raw for ch in "äöüÄÖÜß"):
        return True
    blob = normalize_signal(raw)
    if any(m in blob for m in DE_MARKERS):
        return True
    ov = " " + normalize_signal(overview or "") + " "
    return sum(word in ov for word in DE_STOPWORDS) >= 2


def is_kids(*texts, german=False, include_seed=False, rules=None):
    """Match the chosen audience list, optionally adding the German seed rules."""
    rules = rules or default_rules()
    blob = " ".join(t or "" for t in texts)
    if not german:
        return bool(rules.english.search(blob))
    return bool(rules.german.search(blob) or (include_seed and rules.german_seed.search(blob)))


def de_category(title, author="", *, adult_category, kids_category, rules=None):
    """Select one of the caller's categories using the German audience and seed rules."""
    if is_kids(title, author, german=True, include_seed=True, rules=rules):
        return kids_category
    return adult_category
