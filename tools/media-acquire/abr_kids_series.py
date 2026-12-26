"""Seed rows and catalogue matching for the ABR Audible series workflow."""

from dataclasses import dataclass
import re

from book_audience import normalize_signal as norm


STOP = frozenset(
    "the and of a to how why you your for in on with an is are was book audiobook "
    "der die das ein eine einer einem eines und oder von zum zur des dem den im in "
    "auf aus mit fuer ueber unter nach bei wie was warum ohne gegen ist sind".split()
)
GERMAN_WORD = re.compile(
    r"[äöüßÄÖÜ]|\b(der|die|das|und|eine|ein|einer|einem|eines|f[uü]r|fuer|mit|von|nicht|im|zum|"
    r"zur|des|dem|den|auf|aus|ist|sind|wird|werden|dein|deine|wie|was|warum|ohne|gegen|[uü]ber|"
    r"unter|nach|bei|noch|schon|sehr|mehr|selbst|Folge|H[oö]rspiel|H[oö]rbuch|Abenteuer|"
    r"Geschichte|Geschichten|Kinder|Teil|Staffel|Sammelband|Gute|Nacht)\b", re.I
)
ENGLISH_HINT = re.compile(
    r"(?:^|[\s._\-\[(&])(and|the|of|for|with|from|season|episode|english|holidays|"
    r"truth|dare|danger|adventure|adventures|christmas|edition|volume|complete)"
    r"(?:$|[\s._\-\]\)!,?])", re.I
)
NON_ENGLISH_HINT = re.compile(
    r"[äöüßàâçéèêëîïôùûñáíóúõã]"
    r"|(?:^|[\s._\-\[(&])(?:der|die|das|und|ein|eine|einer|eines|f[uü]r|mit|von|nicht|"
    r"h[oö]rbuch|h[oö]rspiel|gek[uü]rzt|ungek[uü]rzt|gelesen|folge|teil|kapitel|"
    r"los|las|una|del|para|por|libro|libros|audiolibro|piedra|les|des|une|pour|avec|livre|"
    r"gli|delle|degli|libri)(?:$|[\s._\-\]\)!,?])", re.I
)
QUESTION = r"\?{3}|fragezeichen"
EXCLAMATION = r"!{3}|ausrufezeichen"
SPINOFF = re.compile(rf"(?:{QUESTION}|{EXCLAMATION})[ ._-]*kids", re.I)


@dataclass(frozen=True)
class Seed:
    """One eligible series and its deployment-specific routing hints."""

    series: str
    author: str
    cap: int
    flags: frozenset

    def author_gate(self, lang):
        """Apply an author gate to English rows unless the seed makes it advisory."""
        return self.author if lang == "en" and "anyauthor" not in self.flags else ""


def read_seed(path, default_cap=20, filter_text=""):
    """Read KIDS rows and use the explicit fallback for omitted caps."""
    rows = []
    with path.open(encoding="utf-8") as file:
        for index, line in enumerate(file, 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            cells = line.rstrip("\n").split("\t")
            if len(cells) < 3 or not cells[0].strip() or cells[2].strip().upper() != "KIDS":
                continue
            series, author = cells[0].strip(), cells[1].strip()
            if filter_text.lower() not in series.lower():
                continue
            raw_cap = cells[3].strip() if len(cells) > 3 else ""
            try:
                cap = int(raw_cap) if raw_cap else default_cap
                if cap < 0:
                    raise ValueError
            except ValueError:
                raise ValueError(f"--seed line {index}: episode cap must be nonnegative") from None
            raw_flags = cells[4] if len(cells) > 4 else ""
            flags = frozenset(flag.strip().lower() for flag in raw_flags.split(",") if flag.strip())
            rows.append(Seed(series, author, cap, flags))
    return rows


def tokens(title):
    """Return significant title tokens for the catalogue and dedupe scores."""
    return {word for word in norm(title).split() if len(word) >= 3 and word not in STOP}


def queries_for(series, cap, lang):
    """Enumerate the cheapest search variant first, with numbered fallbacks."""
    if lang == "en":
        queries = [series, f"{series} audiobook", f"{series} unabridged", f"{series} collection",
                   f"{series} complete series"]
        if cap >= 20:
            queries.extend(f"{series} book {n}" for n in (5, 15, 25))
        return queries
    queries = [series, f"{series} Hörspiel", f"{series} Folge", f"{series} Hörbuch",
               f"{series} Sammelband"]
    if cap >= 40:
        queries.extend(f"{series} {n}" for n in (25, 55, 85, 115))
    spelled = series.replace("!!!", "Ausrufezeichen").replace("???", "Fragezeichen")
    if spelled != series:
        return [spelled, f"{spelled} Hörspiel", f"{spelled} Folge", *queries]
    return queries


def series_forms(series):
    """Build normalized variants used by series membership and legacy log parsing."""
    swapped = series
    for word, glyph in (("Ausrufezeichen", "!!!"), ("Fragezeichen", "???")):
        swapped = swapped.replace(word, glyph).replace(word.lower(), glyph)
    return {f for text in (series, swapped, series.replace("!!!", " ").replace("???", " "))
            if (f := norm(text))}


def raw_series_re(series):
    """Preserve punctuation series markers that normalization would erase."""
    for marker in (QUESTION, EXCLAMATION):
        if re.search(marker, series, re.I):
            stem = re.sub(marker, "", series, flags=re.I)
            words = [re.escape(w) for w in re.split(r"[^0-9A-Za-zÄÖÜäöüß]+", stem) if w]
            lead = [word for word in words if word.lower() != "kids"]
            tail = [word for word in words if word.lower() == "kids"]
            return re.compile(r"[ ._-]*".join([*lead, f"(?:{marker})", *tail]), re.I)
    return None


def form_in(form, haystack):
    """Match normalized series names at token boundaries."""
    return f" {form} " in f" {haystack} "


def author_matches(author, book):
    """Match the seeded author using the store's author strings."""
    parts = norm(author).split()
    if not parts:
        return True
    surname = parts[-1]
    if len(surname) < 4 and len(parts) > 1:
        surname = " ".join(parts[-2:])
    authors = norm(" ".join(a for a in (book.get("authors") or []) if isinstance(a, str)))
    return surname in authors


def belongs(series, book, lang, author, *, min_runtime):
    """Check series identity, runtime and the lane's edition and author gates."""
    forms = [form for form in series_forms(series) if len(form) >= 4]
    if not forms:
        return False
    text = f"{book.get('title') or ''} {book.get('subtitle') or ''}"
    raw = raw_series_re(series)
    if raw is not None:
        if not raw.search(text) or ("kids" not in series.lower() and SPINOFF.search(text)):
            return False
    elif not any(form_in(form, norm(text)) for form in forms):
        wanted = tokens(series)
        if len(wanted) < 2 or len(wanted & tokens(text)) / len(wanted) < 0.75:
            return False
    if (book.get("runtime_length_min") or 0) < min_runtime:
        return False
    if lang == "en":
        return (not author or author_matches(author, book)) and not NON_ENGLISH_HINT.search(text)
    return bool(GERMAN_WORD.search(text) or not ENGLISH_HINT.search(text))
