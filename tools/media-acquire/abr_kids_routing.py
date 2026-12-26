"""Build deployment routing expressions from local seeds and request logs."""

import re

from abr_kids_series import author_matches, form_in, norm, raw_series_re, series_forms


NEVER_MATCH = "(?!)"


def relaxed(text):
    """Allow release separators and alternate umlaut spellings in literal names."""
    parts = [p for p in re.split(r"[^a-z0-9?!äöüß]+", text.lower()) if p]
    escaped = []
    for part in parts:
        word = re.escape(part)
        for letter, romanized in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
            word = word.replace(letter, f"(?:{romanized}|{letter})")
        escaped.append(word)
    return r"[ ._-]*".join(escaped)


def alternation(texts, *, suffix=""):
    """Return longest-first unique alternatives with a leading word boundary."""
    branches = list(dict.fromkeys(filter(None, map(relaxed, texts))))
    if not branches:
        return NEVER_MATCH
    branches.sort(key=len, reverse=True)
    return "(?i)(?<![a-z0-9])(" + "|".join(branches) + ")" + suffix


def kids_regex(rows):
    """Export series that are specific enough to route by name."""
    return alternation(row.series for row in rows if "weak" not in row.flags)


def kids_authors_regex(rows):
    """Export full author names explicitly eligible for routing."""
    return alternation((row.author for row in rows
                        if "noauthor" not in row.flags and len(norm(row.author).split()) >= 2),
                       suffix="(?![a-z0-9])")


def log_titles(file, min_len):
    """Yield title prefixes from current four-column and older three-column logs."""
    for line in file:
        columns = line.rstrip("\n").split("\t")
        if len(columns) < 3:
            continue
        series, title = columns[1].strip(), columns[2].strip()
        if len(columns) < 4:
            normalized = norm(title)
            for form in sorted(series_forms(series), key=len, reverse=True):
                if form in normalized:
                    prefix = normalized[:normalized.index(form)]
                    title = " ".join(title.split()[:len(prefix.split())]) or title
                    break
        if len(norm(title)) >= min_len:
            yield " ".join(title.split()[:10])


def kids_titles_regex(path, min_len=10):
    """Read the request log and export its distinctive episode names."""
    with path.open(encoding="utf-8") as file:
        return alternation(log_titles(file, min_len))


def request_log_rows(rows, books, lang):
    """Match existing ABR requests to the most specific eligible seed series."""
    forms = []
    for row in rows:
        raw = raw_series_re(row.series)
        form = norm(row.series.replace("???", " ").replace("!!!", " "))
        if raw is not None or len(form) >= 4:
            forms.append((row.series, row.author_gate(lang), form, raw))
    for book in books:
        title = book.get("title") or ""
        subtitle = book.get("subtitle") or ""
        text = f"{title} {subtitle}"
        haystack = norm(text)
        best = None
        for series, author, form, raw in forms:
            if author and not author_matches(author, book):
                continue
            if raw is not None:
                if raw.search(text) and (best is None or len(series) > len(best)):
                    best = series
            elif form_in(form, haystack) and (best is None or len(form) > len(norm(best))):
                best = series
        if best:
            yield f"{book.get('asin') or ''}\t{best}\t{title}\t{subtitle}\n"
