"""Match WARN notice company names against the watch list.

Matching runs in order, first hit wins:
  1. exact    - normalized names are equal                         (score 100)
  2. prefix   - notice name starts with the watch term's tokens    (score 95, or 90 for one-word terms)
                e.g. "amazon com services" starts with "amazon"
  3. contains - a multi-word watch term appears as whole tokens    (score 92)
                e.g. "whole foods market" in "whole foods market group"
  4. fuzzy    - rapidfuzz ratio / token_sort_ratio >= threshold    (score = similarity)
                catches typos like "Microsft Corp"

Terms shorter than 4 characters (e.g. "IBM", "GE") only match by exact/prefix, never fuzzy,
because fuzzy scores on short strings are meaningless. Each watch company can list `exclude`
names that must never match (e.g. "Target Logistics" when watching "Target").
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rapidfuzz import fuzz

from .normalize import name_variants, normalize_name


@dataclass
class WatchCompany:
    name: str
    role: str = "target"  # employer | target
    aliases: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    states: list[str] = field(default_factory=list)  # empty = any state
    notes: str = ""
    # Optional extra-signal settings
    ticker: str = ""  # stock ticker, used to find the SEC CIK (e.g. "BLPK")
    cik: str = ""  # SEC Central Index Key, if you know it
    jobs: str = ""  # careers board, e.g. "greenhouse:acme", "lever:acme", "ashby:acme"
    news_query: str = ""  # custom news search; default = company name

    def terms(self) -> list[tuple[str, str]]:
        """(original, normalized) pairs for the name and every alias."""
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        for term in [self.name, *self.aliases]:
            norm = normalize_name(term)
            if norm and norm not in seen:
                seen.add(norm)
                out.append((term, norm))
        return out

    def excluded(self) -> set[str]:
        return {normalize_name(x) for x in self.exclude if normalize_name(x)}


@dataclass
class MatchResult:
    watch: WatchCompany
    term: str
    score: int
    method: str


def _tokens_start_with(haystack: list[str], needle: list[str]) -> bool:
    return len(needle) <= len(haystack) and haystack[: len(needle)] == needle


def _tokens_contain(haystack: list[str], needle: list[str]) -> bool:
    n = len(needle)
    return any(haystack[i : i + n] == needle for i in range(len(haystack) - n + 1))


def score_name(notice_norm: str, term_norm: str, threshold: int = 92) -> tuple[int, str] | None:
    """Score one normalized notice name against one normalized watch term."""
    if not notice_norm or not term_norm:
        return None
    if notice_norm == term_norm:
        return 100, "exact"
    hay, needle = notice_norm.split(), term_norm.split()
    if _tokens_start_with(hay, needle):
        # One-word terms ("meta") are weaker evidence than multi-word ones ("meta platforms").
        return (95 if len(needle) >= 2 else 90), "prefix"
    if len(needle) >= 2 and _tokens_contain(hay, needle):
        return 92, "contains"
    if len(term_norm.replace(" ", "")) < 4:
        return None
    sim = max(fuzz.ratio(notice_norm, term_norm), fuzz.token_sort_ratio(notice_norm, term_norm))
    # Also compare against the notice name cut to the term's length, so
    # "microsft corporation services" vs "microsoft" still scores on "microsft".
    head = " ".join(hay[: len(needle)])
    sim = max(sim, fuzz.ratio(head, term_norm) if len(head) >= 4 else 0)
    if sim >= threshold:
        return int(round(sim)), "fuzzy"
    return None


def match_company(
    company: str, state: str | None, watchlist: list[WatchCompany], threshold: int = 92
) -> list[MatchResult]:
    """Return the best match per watch company for one notice company name."""
    variants = name_variants(company)
    results: list[MatchResult] = []
    for watch in watchlist:
        if watch.states and state and state.upper() not in {s.upper() for s in watch.states}:
            continue
        excluded = watch.excluded()
        if any(
            v in excluded or any(_tokens_start_with(v.split(), e.split()) for e in excluded) for v in variants
        ):
            continue
        best: MatchResult | None = None
        for term, term_norm in watch.terms():
            for v in variants:
                scored = score_name(v, term_norm, threshold)
                if scored and (best is None or scored[0] > best.score):
                    best = MatchResult(watch=watch, term=term, score=scored[0], method=scored[1])
        if best:
            results.append(best)
    return sorted(results, key=lambda r: r.score, reverse=True)
