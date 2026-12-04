"""A transparent, points-based layoff-risk score (0-100). Not a prediction - a summary of signals."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Risk:
    score: int
    level: str  # low | elevated | high
    factors: list[str] = field(default_factory=list)


def _level(score: int) -> str:
    return "high" if score >= 60 else "elevated" if score >= 25 else "low"


def risk_score(history: dict, sec_180d: int, news_30d: int, news_90d: int, hiring: dict) -> Risk:
    pts, factors = 0, []

    def add(p: int, why: str) -> None:
        nonlocal pts
        pts += p
        factors.append(f"+{p} {why}")

    n90, n365 = history.get("notices_90d", 0), history.get("notices_365d", 0)
    if n90:
        add(min(40, 25 + 5 * (n90 - 1)), f"{n90} WARN notice(s) in the last 90 days")
    elif n365:
        add(min(20, 10 + 3 * (n365 - 1)), f"{n365} WARN notice(s) in the last 12 months")
    if history.get("next_layoff_date"):
        add(10, f"a WARN layoff date is still ahead ({history['next_layoff_date']})")
    if len(history.get("states_365d", [])) >= 2:
        add(5, f"notices in {len(history['states_365d'])} states this year")
    if sec_180d:
        add(min(30, 20 + 5 * (sec_180d - 1)), f"{sec_180d} SEC 8-K restructuring filing(s) in 180 days")
    if news_30d:
        add(min(15, 5 * news_30d), f"{news_30d} layoff news headline(s) in 30 days")
    elif news_90d:
        add(5, f"{news_90d} layoff news headline(s) in 90 days")
    change = hiring.get("change_pct")
    if change is not None and change <= -50:
        add(15, f"open jobs down {abs(change):.0f}% in {hiring.get('days')} days")
    elif change is not None and change <= -25:
        add(8, f"open jobs down {abs(change):.0f}% in {hiring.get('days')} days")
    score = min(100, pts)
    return Risk(score=score, level=_level(score), factors=factors or ["no warning signals found"])
