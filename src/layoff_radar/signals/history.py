"""WARN history per watched company, computed from stored matches."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from ..db import Match, Notice


def warn_history(session, watch_name: str, today: date | None = None) -> dict:
    today = today or date.today()
    rows = list(session.execute(select(Notice).join(Match).where(Match.watch_name == watch_name)).scalars())

    def d(n: Notice) -> date | None:
        return n.notice_date or n.effective_date

    def window(days: int) -> list[Notice]:
        cut = today - timedelta(days=days)
        return [n for n in rows if d(n) and d(n) >= cut]

    def total(ns: list[Notice]) -> int:
        return sum(n.employees or 0 for n in ns)

    last = max((d(n) for n in rows if d(n)), default=None)
    upcoming = sorted(n.effective_date for n in rows if n.effective_date and n.effective_date >= today)
    by_year: dict[int, int] = {}
    for n in rows:
        if d(n):
            by_year[d(n).year] = by_year.get(d(n).year, 0) + 1
    return {
        "notices_total": len(rows),
        "notices_90d": len(window(90)),
        "notices_365d": len(window(365)),
        "workers_90d": total(window(90)),
        "workers_365d": total(window(365)),
        "states_365d": sorted({n.state for n in window(365)}),
        "last_notice": last.isoformat() if last else None,
        "next_layoff_date": upcoming[0].isoformat() if upcoming else None,
        "by_year": dict(sorted(by_year.items())),
    }
