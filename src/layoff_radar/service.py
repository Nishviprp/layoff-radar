"""Glue: match stored notices against the watch list and record new matches."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select

from .db import Match, Notice
from .matching import WatchCompany, match_company


@dataclass
class NewMatch:
    match: Match
    notice: Notice


def run_matching(
    session, watchlist: list[WatchCompany], notices: list[Notice] | None = None, threshold: int = 92
) -> list[NewMatch]:
    """Match notices (default: all) against the watch list. Returns matches not seen before."""
    if not watchlist:
        return []
    if notices is None:
        notices = list(session.scalars(select(Notice)))
    known = {(m.notice_id, m.watch_name) for m in session.scalars(select(Match))}
    created: list[NewMatch] = []
    for notice in notices:
        for res in match_company(notice.company, notice.state, watchlist, threshold):
            if (notice.id, res.watch.name) in known:
                continue
            m = Match(
                notice_id=notice.id,
                watch_name=res.watch.name,
                role=res.watch.role,
                matched_term=res.term,
                score=res.score,
                method=res.method,
            )
            session.add(m)
            known.add((notice.id, res.watch.name))
            created.append(NewMatch(match=m, notice=notice))
    session.commit()
    return created


def prune_stale_matches(session, watchlist: list[WatchCompany]) -> int:
    """Remove matches for companies no longer on the watch list."""
    names = {w.name for w in watchlist}
    stale = [m for m in session.scalars(select(Match)) if m.watch_name not in names]
    for m in stale:
        session.delete(m)
    session.commit()
    return len(stale)


def recent_matches(session, days: int = 365) -> list[Match]:
    cutoff = date.today() - timedelta(days=days)
    q = (
        select(Match)
        .join(Notice)
        .where((Notice.notice_date.is_(None)) | (Notice.notice_date >= cutoff))
        .order_by(Notice.notice_date.desc())
    )
    return list(session.scalars(q))
