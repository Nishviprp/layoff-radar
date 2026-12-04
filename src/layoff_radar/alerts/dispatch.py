"""Send each new watch-list match exactly once, across every configured channel."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import select

from ..db import Match, Signal, utcnow
from .channels import Channel
from .message import AlertItem, AlertMessage, SignalItem

log = logging.getLogger(__name__)


@dataclass
class DispatchResult:
    sent: list[AlertItem] = field(default_factory=list)
    baselined: int = 0  # old history marked as seen without alerting
    pending: int = 0  # recent matches left unsent (no channel configured / all failed)
    channels: dict[str, str] = field(default_factory=dict)  # name -> "ok" | error text


def is_recent(match: Match, cutoff: date) -> bool:
    """A match is worth alerting if its notice or layoff date is recent (or unknown but newly seen)."""
    n = match.notice
    if n.notice_date and n.notice_date >= cutoff:
        return True
    if n.effective_date and n.effective_date >= cutoff:
        return True
    if not n.notice_date and not n.effective_date:
        return bool(n.first_seen_at and n.first_seen_at.date() >= cutoff)
    return False


def dispatch_pending(
    session,
    channels: list[Channel],
    max_age_days: int = 120,
    today: date | None = None,
    dry_run: bool = False,
    roles: dict[str, str] | None = None,
) -> DispatchResult:
    """roles: {watch_name: role} - only signals for companies still on the watch list are sent."""
    today = today or date.today()
    cutoff = today - timedelta(days=max_age_days)
    result = DispatchResult()
    pending = list(session.scalars(select(Match).where(Match.alerted_at.is_(None))))

    recent: list[Match] = []
    for m in pending:
        if is_recent(m, cutoff):
            recent.append(m)
        elif not dry_run:
            # Years-old history of a newly watched company: record it, don't spam it.
            m.alerted_at, m.alert_status = utcnow(), "baseline"
            result.baselined += 1
    sec_recent: list[Signal] = []
    if roles is not None:
        for sig in session.scalars(
            select(Signal).where(Signal.alerted_at.is_(None), Signal.kind == "sec_8k")
        ):
            if sig.watch_name not in roles:
                continue
            if sig.signal_date and sig.signal_date >= cutoff:
                sec_recent.append(sig)
            elif not dry_run:
                sig.alerted_at = utcnow()
                result.baselined += 1
    session.commit()

    if not recent and not sec_recent:
        return result
    msg = AlertMessage(
        [AlertItem.from_match(m, m.notice) for m in recent],
        [
            SignalItem(
                s.watch_name,
                roles.get(s.watch_name, "target"),
                s.title,
                s.signal_date,
                s.url,
                (s.detail or {}).get("excerpt", ""),
            )
            for s in sec_recent
        ],
    )
    if dry_run or not channels:
        result.pending = len(recent) + len(sec_recent)
        result.sent = [] if not dry_run else msg.ordered()
        return result

    for ch in channels:
        try:
            ch.send(msg)
            result.channels[ch.name] = "ok"
        except Exception as exc:  # one broken channel must not block the others
            log.warning("Alert channel %s failed: %s", ch.name, exc)
            result.channels[ch.name] = f"{type(exc).__name__}: {exc}"[:300]

    if any(v == "ok" for v in result.channels.values()):
        now = utcnow()
        for m in recent:
            m.alerted_at, m.alert_status = now, "sent"
        for sig in sec_recent:
            sig.alerted_at = now
        session.commit()
        result.sent = msg.ordered()
    else:
        result.pending = len(recent) + len(sec_recent)  # retry next run
    return result


def sample_message() -> AlertMessage:
    today = date.today()
    return AlertMessage(
        [
            AlertItem(
                watch_name="Bluepeak Software (TEST - fictional)",
                role="employer",
                company="Bluepeak Software, Inc.",
                state="NJ",
                location="Jersey City",
                employees=120,
                notice_date=today,
                notice_date_estimated=False,
                effective_date=today + timedelta(days=60),
                layoff_type="Layoff",
                match_method="exact",
                match_score=100,
                source_url=None,
            )
        ]
    )


def send_test(channels: list[Channel]) -> dict[str, str]:
    out: dict[str, str] = {}
    msg = sample_message()
    for ch in channels:
        try:
            ch.send(msg)
            out[ch.name] = "ok"
        except Exception as exc:
            out[ch.name] = f"{type(exc).__name__}: {exc}"[:300]
    return out
