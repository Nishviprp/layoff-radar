"""Download WARN notices with warn-scraper and load them into the database."""

from __future__ import annotations

import csv
import logging
import sys
import warnings
from dataclasses import dataclass, field
from pathlib import Path

from ..db import FetchRun, Notice, utcnow
from .normalize import NormalizedNotice, normalize_rows

log = logging.getLogger(__name__)

# openpyxl warns about spreadsheet headers/footers it can't parse - harmless noise.
warnings.filterwarnings("ignore", message="Cannot parse header or footer", module="openpyxl")

# Some states publish very large CSV cells.
csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


@dataclass
class FetchResult:
    state: str
    ok: bool
    rows: int = 0
    new: list[Notice] = field(default_factory=list)
    error: str | None = None


def read_csv_rows(path: Path | str) -> list[dict]:
    path = Path(path)
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            with path.open(newline="", encoding=encoding) as fh:
                return list(csv.DictReader(fh))
        except UnicodeDecodeError:
            continue
    return []


def source_url_for(state: str) -> str | None:
    try:
        from importlib import import_module

        mod = import_module(f"warn.scrapers.{state.lower()}")
        return getattr(mod, "__source__", {}).get("url")
    except Exception:
        return None


def scrape_state(state: str, data_dir: Path, cache_dir: Path) -> Path:
    """Run warn-scraper for one state; returns the CSV path it wrote."""
    try:
        from warn.runner import Runner  # type: ignore
    except ImportError as exc:  # pragma: no cover - depends on install
        raise RuntimeError("warn-scraper is not installed: pip install warn-scraper") from exc
    data_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    return Path(Runner(data_dir=data_dir, cache_dir=cache_dir).scrape(state.lower()))


_PARSED_FIELDS = (
    "company",
    "company_norm",
    "location",
    "notice_date",
    "notice_date_estimated",
    "effective_date",
    "employees",
    "layoff_type",
    "source_url",
)


def store_notices(session, notices: list[NormalizedNotice]) -> list[Notice]:
    """Insert notices we have not seen before; refresh parsed fields of known ones.

    Returns only the new rows.
    """
    from sqlalchemy import select

    by_fp: dict[str, NormalizedNotice] = {}
    for n in notices:
        by_fp.setdefault(n.fingerprint, n)
    known: dict[str, Notice] = {}
    fps = list(by_fp)
    for i in range(0, len(fps), 500):
        for row in session.scalars(select(Notice).where(Notice.fingerprint.in_(fps[i : i + 500]))):
            known[row.fingerprint] = row
    new_rows: list[Notice] = []
    for fp, n in by_fp.items():
        if fp in known:  # parser improvements flow into existing rows
            row = known[fp]
            for f in _PARSED_FIELDS:
                if getattr(row, f) != getattr(n, f):
                    setattr(row, f, getattr(n, f))
            continue
        row = Notice(
            fingerprint=fp,
            state=n.state,
            source=n.source,
            raw=n.raw,
            **{f: getattr(n, f) for f in _PARSED_FIELDS},
        )
        session.add(row)
        new_rows.append(row)
    session.commit()
    return new_rows


def ingest_csv(session, path: Path | str, state: str, source: str = "csv") -> FetchResult:
    rows = read_csv_rows(path)
    notices = normalize_rows(rows, state, source=source, source_url=source_url_for(state))
    new = store_notices(session, notices)
    return FetchResult(state=state.upper(), ok=True, rows=len(notices), new=new)


def fetch_states(session, states: list[str], data_dir: Path, cache_dir: Path) -> list[FetchResult]:
    """Scrape + ingest each state. One failing state never stops the others."""
    results: list[FetchResult] = []
    for state in states:
        run = FetchRun(state=state.upper())
        session.add(run)
        session.commit()
        try:
            csv_path = scrape_state(state, data_dir, cache_dir)
            res = ingest_csv(session, csv_path, state, source="warn-scraper")
            run.status, run.rows, run.new_rows = "ok", res.rows, len(res.new)
        except Exception as exc:  # network errors, site changes, parse errors
            log.warning("WARN fetch failed for %s: %s", state, exc)
            session.rollback()
            res = FetchResult(state=state.upper(), ok=False, error=f"{type(exc).__name__}: {exc}"[:2000])
            run.status, run.error = "error", res.error
        run.finished_at = utcnow()
        session.add(run)
        session.commit()
        results.append(res)
    return results
