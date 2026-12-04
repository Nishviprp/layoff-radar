"""Refresh extra signals for each watched company and build a per-company report."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import select

from ..ai.summary import facts_text, input_hash, summarize
from ..db import CompanySummary, JobSnapshot, Signal, utcnow
from ..matching import WatchCompany, normalize_name
from . import jobs as jobs_mod
from . import news as news_mod
from . import sec as sec_mod
from .history import warn_history
from .risk import Risk, risk_score

log = logging.getLogger(__name__)


@dataclass
class CompanyReport:
    watch: WatchCompany
    history: dict
    filings: list[dict]
    news: list[dict]
    hiring: dict
    risk: Risk
    summary: str = ""
    summary_model: str = ""
    errors: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "company": self.watch.name,
            "role": self.watch.role,
            "risk": {"score": self.risk.score, "level": self.risk.level, "factors": self.risk.factors},
            "warn_history": self.history,
            "sec_filings": self.filings,
            "news": self.news,
            "hiring": self.hiring,
            "summary": self.summary,
            "summary_model": self.summary_model,
            "errors": self.errors,
        }


def _fp(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def _add_signal(
    session,
    watch: str,
    kind: str,
    key: str,
    when: date | None,
    title: str,
    url: str | None,
    detail: dict,
    source: str = "live",
) -> bool:
    fp = _fp(watch, kind, key)
    if session.scalar(select(Signal.id).where(Signal.fingerprint == fp)):
        return False
    session.add(
        Signal(
            fingerprint=fp,
            watch_name=watch,
            kind=kind,
            signal_date=when,
            title=title[:500],
            url=url,
            detail=detail,
            source=source,
        )
    )
    return True


def fetch_sec(session, watch: WatchCompany, data_dir: Path, today: date) -> int:
    tickers = sec_mod.load_tickers(data_dir / "sec_tickers.json")
    cik = sec_mod.resolve_cik(watch, tickers)
    if cik is None:
        raise LookupError("no SEC company found - add `ticker:` (public companies only)")
    new = 0
    for f in sec_mod.fetch_filings(cik, today - timedelta(days=365)):
        new += _add_signal(
            session,
            watch.name,
            "sec_8k",
            f.accession,
            f.filing_date,
            f.title,
            f.url,
            {"items": f.items, "excerpt": f.excerpt, "cik": cik, "form": f.form},
        )
    return new


def fetch_news(session, watch: WatchCompany, today: date) -> int:
    new = 0
    for a in news_mod.fetch_news(watch, today - timedelta(days=90)):
        new += _add_signal(
            session,
            watch.name,
            "news",
            normalize_name(a.title),
            a.published,
            a.title,
            a.url,
            {"source": a.source},
        )
    return new


def fetch_jobs(session, watch: WatchCompany, today: date, source: str = "live") -> int:
    count = jobs_mod.fetch_open_jobs(watch.jobs)
    row = session.scalar(
        select(JobSnapshot).where(JobSnapshot.watch_name == watch.name, JobSnapshot.snapshot_date == today)
    )
    if row:
        row.open_jobs = count
    else:
        session.add(
            JobSnapshot(
                watch_name=watch.name, board=watch.jobs, snapshot_date=today, open_jobs=count, source=source
            )
        )
    return count


def build_report(
    session, watch: WatchCompany, today: date | None = None, llm=None, errors: dict | None = None
) -> CompanyReport:
    today = today or date.today()
    history = warn_history(session, watch.name, today)
    sigs = list(session.scalars(select(Signal).where(Signal.watch_name == watch.name)))
    year_ago, d180, d90, d30 = (today - timedelta(days=n) for n in (365, 180, 90, 30))

    def recent(s: Signal, since: date) -> bool:
        return s.signal_date is None or s.signal_date >= since

    filings = sorted(
        [
            {
                "date": s.signal_date.isoformat() if s.signal_date else None,
                "title": s.title,
                "url": s.url,
                "items": s.detail.get("items", []),
                "excerpt": s.detail.get("excerpt", ""),
            }
            for s in sigs
            if s.kind == "sec_8k" and recent(s, year_ago)
        ],
        key=lambda f: f["date"] or "",
        reverse=True,
    )
    news = sorted(
        [
            {
                "date": s.signal_date.isoformat() if s.signal_date else None,
                "title": s.title,
                "url": s.url,
                "source": s.detail.get("source", ""),
            }
            for s in sigs
            if s.kind == "news" and recent(s, d90)
        ],
        key=lambda n: n["date"] or "",
        reverse=True,
    )
    snaps = [
        (j.snapshot_date, j.open_jobs)
        for j in session.scalars(select(JobSnapshot).where(JobSnapshot.watch_name == watch.name))
    ]
    hiring = jobs_mod.hiring_trend(snaps, today)
    sec_180 = sum(1 for f in filings if f["date"] and f["date"] >= d180.isoformat())
    news_30 = sum(1 for n in news if n["date"] and n["date"] >= d30.isoformat())
    risk = risk_score(history, sec_180, news_30, len(news), hiring)
    report = CompanyReport(watch, history, filings, news, hiring, risk, errors=dict(errors or {}))

    # Summary: cached until the inputs change
    h = input_hash(facts_text(watch.name, history, filings, news, hiring) + (llm.label if llm else ""))
    cached = session.scalar(select(CompanySummary).where(CompanySummary.watch_name == watch.name))
    if cached and cached.input_hash == h:
        report.summary, report.summary_model = cached.text, cached.model
    else:
        text, model = summarize(llm, watch.name, history, filings, news, hiring)
        if cached:
            cached.input_hash, cached.text, cached.model, cached.created_at = h, text, model, utcnow()
        else:
            session.add(CompanySummary(watch_name=watch.name, input_hash=h, text=text, model=model))
        session.commit()
        report.summary, report.summary_model = text, model
    return report


def refresh_company(
    session,
    watch: WatchCompany,
    data_dir: Path,
    today: date | None = None,
    fetch: bool = True,
    sources: tuple[str, ...] = ("sec", "news", "jobs"),
) -> dict[str, str]:
    """Fetch live signals. Returns {source: error} for sources that failed (others still saved)."""
    today = today or date.today()
    errors: dict[str, str] = {}
    if not fetch:
        return errors
    steps = {
        "sec": lambda: fetch_sec(session, watch, data_dir, today),
        "news": lambda: fetch_news(session, watch, today),
    }
    if watch.jobs:
        steps["jobs"] = lambda: fetch_jobs(session, watch, today)
    for name, step in steps.items():
        if name not in sources:
            continue
        try:
            step()
            session.commit()
        except Exception as exc:
            session.rollback()
            log.info("signal %s failed for %s: %s", name, watch.name, exc)
            errors[name] = f"{type(exc).__name__}: {exc}"[:200]
    return errors
