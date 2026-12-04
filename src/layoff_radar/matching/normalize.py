"""Company-name normalization for matching legal entity names across WARN notices."""

from __future__ import annotations

import re
import unicodedata

# Legal / corporate suffixes removed from the END of a name (repeatedly).
LEGAL_SUFFIXES = {
    "inc",
    "incorporated",
    "llc",
    "llp",
    "lp",
    "ltd",
    "limited",
    "corp",
    "corporation",
    "co",
    "company",
    "plc",
    "pc",
    "pllc",
    "pa",
    "na",
    "nv",
    "sa",
    "ag",
    "gmbh",
    "bv",
    "lc",
    "ltda",
    "srl",
    "the",
}

# Phrases that separate a legal name from a trade name ("ABC LLC dba Acme Foods").
_DBA_RE = re.compile(
    r"\b(?:d\s*/\s*b\s*/\s*a|dba|d\.b\.a\.?|a\s*/\s*k\s*/\s*a|aka|f\s*/\s*k\s*/\s*a|fka"
    r"|formerly(?: known as)?|doing business as)\b",
    re.IGNORECASE,
)


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def normalize_name(name: str | None) -> str:
    """Lowercase, fold accents, drop punctuation and trailing legal suffixes.

    >>> normalize_name("Amazon.com Services, LLC")
    'amazon com services'
    >>> normalize_name("AT&T Services, Inc.")
    'at and t services'
    """
    if not name:
        return ""
    text = strip_accents(str(name)).lower()
    text = text.replace("&", " and ")
    # Remove dotted abbreviations' dots first so "n.a." -> "na", "l.l.c." -> "llc".
    text = re.sub(r"(?<=\b[a-z])\.(?=[a-z]\b)", "", text)
    text = re.sub(r"\([^)]*\)", " ", text)  # drop parentheticals, e.g. "(Plant 2)"
    text = re.sub(r"[^a-z0-9]+", " ", text)
    tokens = text.split()
    while tokens and tokens[0] == "the":
        tokens.pop(0)
    while len(tokens) > 1 and tokens[-1] in LEGAL_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def name_variants(name: str | None) -> list[str]:
    """All normalized names a notice could be filed under (legal name + any d/b/a names)."""
    if not name:
        return []
    parts = [p for p in _DBA_RE.split(str(name)) if p and p.strip(" ,;:-")]
    variants: list[str] = []
    for part in [str(name), *parts]:
        norm = normalize_name(part)
        if norm and norm not in variants:
            variants.append(norm)
    return variants
