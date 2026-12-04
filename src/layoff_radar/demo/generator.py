"""Fictional sample WARN notices so the app works without any network access.

Every company name here is invented. Dates are relative to today so the demo always looks fresh.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

from ..matching import normalize_name
from ..warn.fetch import store_notices
from ..warn.normalize import NormalizedNotice

DEMO_WATCHLIST_PATH = Path(__file__).with_name("watchlist.demo.yaml")

# (legal name as filed, state, city, employees, days ago notice filed, type)
_STORY = [
    # Your employer: a slow build-up of notices -> high risk
    ("Bluepeak Software, Inc.", "WA", "Seattle", 142, 300, "Layoff"),
    ("Bluepeak Cloud Services LLC", "CA", "San Jose", 88, 190, "Layoff"),
    ("BLUEPEAK SOFTWARE INC", "TX", "Austin", 210, 75, "Layoff"),
    ("Bluepeak Analytics LLC d/b/a Peakview Data", "NJ", "Jersey City", 64, 21, "Layoff"),
    ("Bluepeak Software Inc.", "NY", "New York", 120, 6, "Layoff"),
    # Lookalike that must NOT match the employer (shows `exclude`)
    ("Bluepeak Outdoor Gear LLC", "OR", "Bend", 35, 40, "Closure"),
    # Targets
    ("Harborline Freight Solutions LLC", "NJ", "Newark", 175, 120, "Closure"),
    ("Harborline Logistics, Inc.", "PA", "Allentown", 96, 14, "Layoff"),
    ("Vantora Medical Group, P.C.", "NY", "Albany", 52, 230, "Layoff"),
    ("Quillfield Bank, N.A.", "IL", "Chicago", 140, 45, "Layoff"),
    ("Quilfield Bank NA", "OH", "Columbus", 61, 9, "Layoff"),  # typo as filed -> fuzzy match
]

_BACKGROUND_COMPANIES = [
    "Northgate Foods",
    "Silverline Retail Group",
    "Copperleaf Hospitality",
    "Meridian Auto Parts",
    "Lakeshore Printing",
    "Summit Ridge Healthcare",
    "Pinecrest Manufacturing",
    "Redwood Call Centers",
    "Brightwater Packaging",
    "Ironclad Steel Works",
    "Granite State Textiles",
    "Clearview Media",
    "Sunfield Solar",
    "Kestrel Aerospace Parts",
    "Riverbend Distribution",
    "Amberfield Pharmacy",
    "Tidewater Seafood",
    "Westbrook Insurance Services",
    "Crescent Hotel Group",
    "Fairhaven Furniture",
]
_CITIES = {
    "CA": ["Los Angeles", "San Diego", "Fresno"],
    "NY": ["Buffalo", "Rochester", "Queens"],
    "NJ": ["Edison", "Trenton", "Paterson"],
    "TX": ["Houston", "Dallas", "El Paso"],
    "WA": ["Tacoma", "Spokane"],
    "IL": ["Peoria", "Naperville"],
    "OH": ["Cleveland", "Dayton"],
    "PA": ["Pittsburgh", "Erie"],
    "FL": ["Miami", "Tampa"],
    "GA": ["Atlanta", "Savannah"],
}
_SUFFIXES = [" Inc.", " LLC", ", Inc.", " Corporation", " Co.", " Holdings LLC"]


def demo_notices(today: date | None = None, seed: int = 4) -> list[NormalizedNotice]:
    today = today or date.today()
    rng = random.Random(seed)
    out: list[NormalizedNotice] = []

    def add(company, state, city, employees, days_ago, ltype):
        notice_date = today - timedelta(days=days_ago)
        effective = notice_date + timedelta(days=rng.choice([60, 60, 61, 63, 70, 90]))
        out.append(
            NormalizedNotice(
                state=state,
                company=company,
                company_norm=normalize_name(company),
                location=city,
                notice_date=notice_date,
                effective_date=effective,
                employees=employees,
                layoff_type=ltype,
                source="demo",
                source_url=None,
                raw={
                    "Company": company,
                    "City": city,
                    "Notice Date": notice_date.isoformat(),
                    "Effective Date": effective.isoformat(),
                    "Employees": str(employees),
                    "Type": ltype,
                    "Demo": "fictional",
                },
            )
        )

    for row in _STORY:
        add(*row)
    for _ in range(160):
        name = rng.choice(_BACKGROUND_COMPANIES) + rng.choice(_SUFFIXES)
        state = rng.choice(list(_CITIES))
        add(
            name,
            state,
            rng.choice(_CITIES[state]),
            rng.choice([50, 55, 62, 75, 80, 104, 120, 150, 230, 400]),
            rng.randint(1, 540),
            rng.choice(["Layoff", "Layoff", "Layoff", "Closure"]),
        )
    return out


_DEMO_8K = (
    "On the filing date, the Board of Directors of Bluepeak Software, Inc. approved a restructuring plan "
    "to reduce operating costs and focus on its core cloud products. The plan includes a reduction of the "
    "Company's global workforce by approximately 9%. The Company expects to substantially complete the "
    "plan by the end of the next fiscal quarter, subject to local law and consultation requirements."
)


def demo_signals(today: date | None = None) -> tuple[list, list]:
    """Fictional SEC 8-K, news and job-board history for the demo companies."""
    from ..db import JobSnapshot, Signal
    from ..signals.refresh import _fp

    today = today or date.today()
    sigs = [
        (
            "Bluepeak Software",
            "sec_8k",
            38,
            "Bluepeak Software, Inc. 8-K - Item 2.05: Costs associated "
            "with exit or disposal activities (restructuring / layoffs)",
            {"items": ["2.05", "9.01"], "excerpt": _DEMO_8K, "form": "8-K"},
        ),
        (
            "Bluepeak Software",
            "news",
            36,
            "Bluepeak Software to cut about 9% of staff in restructuring",
            {"source": "Demo Business Wire"},
        ),
        (
            "Bluepeak Software",
            "news",
            12,
            "Bluepeak Software layoffs hit cloud and sales teams",
            {"source": "Demo Tech News"},
        ),
        (
            "Bluepeak Software",
            "news",
            4,
            "Bluepeak Software files new WARN notice in New York",
            {"source": "Demo Local News"},
        ),
        (
            "Harborline Logistics",
            "news",
            15,
            "Harborline Logistics closing Newark freight hub, restructuring",
            {"source": "Demo Freight Daily"},
        ),
        (
            "Quillfield Bank",
            "sec_8k",
            130,
            "Quillfield Bank 8-K - Item 2.05: Costs associated with exit or "
            "disposal activities (restructuring / layoffs)",
            {"items": ["2.05"], "excerpt": "", "form": "8-K"},
        ),
    ]
    signal_rows = [
        Signal(
            fingerprint=_fp(w, k, f"demo-{i}"),
            watch_name=w,
            kind=k,
            signal_date=today - timedelta(days=d),
            title=t,
            url=None,
            detail=det,
            source="demo",
        )
        for i, (w, k, d, t, det) in enumerate(sigs)
    ]
    jobs = []
    for days_ago, blue, orbit in [(90, 140, 60), (60, 121, 64), (30, 88, 71), (14, 70, 75), (0, 52, 79)]:
        day = today - timedelta(days=days_ago)
        jobs.append(
            JobSnapshot(
                watch_name="Bluepeak Software",
                board="greenhouse:bluepeak-demo",
                snapshot_date=day,
                open_jobs=blue,
                source="demo",
            )
        )
        jobs.append(
            JobSnapshot(
                watch_name="Orbitive Semiconductors",
                board="lever:orbitive-demo",
                snapshot_date=day,
                open_jobs=orbit,
                source="demo",
            )
        )
    return signal_rows, jobs


def clear_demo(session) -> int:
    """Delete all demo notices (and their matches), signals and job snapshots."""
    from sqlalchemy import delete, select

    from ..db import CompanySummary, JobSnapshot, Notice, Signal

    rows = list(session.scalars(select(Notice).where(Notice.source == "demo")))
    for row in rows:
        session.delete(row)
    session.execute(delete(Signal).where(Signal.source == "demo"))
    session.execute(delete(JobSnapshot).where(JobSnapshot.source == "demo"))
    session.execute(delete(CompanySummary))  # cached summaries may include demo data
    session.commit()
    return len(rows)


def load_demo(session) -> int:
    """Replace demo data (source='demo') with a fresh set dated relative to today."""
    clear_demo(session)
    n = len(store_notices(session, demo_notices()))
    sigs, jobs = demo_signals()
    session.add_all(sigs + jobs)
    session.commit()
    return n
