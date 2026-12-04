"""Database models and helpers (SQLite by default, Postgres optional)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    create_engine,
    inspect,
    select,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Notice(Base):
    """One WARN notice, normalized to a single schema across states."""

    __tablename__ = "notices"

    id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    state: Mapped[str] = mapped_column(String(2), index=True)
    company: Mapped[str] = mapped_column(String(300))
    company_norm: Mapped[str] = mapped_column(String(300), index=True)
    location: Mapped[str | None] = mapped_column(String(300), nullable=True)
    notice_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    # True when the state gave only a month (e.g. NJ "Month Posted") and we inferred the date
    notice_date_estimated: Mapped[bool] = mapped_column(Boolean, default=False)
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    employees: Mapped[int | None] = mapped_column(Integer, nullable=True)
    layoff_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    source: Mapped[str] = mapped_column(String(30), default="warn-scraper", index=True)
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    matches: Mapped[list[Match]] = relationship(back_populates="notice", cascade="all, delete-orphan")

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "state": self.state,
            "company": self.company,
            "location": self.location,
            "notice_date": self.notice_date.isoformat() if self.notice_date else None,
            "notice_date_estimated": bool(self.notice_date_estimated),
            "effective_date": self.effective_date.isoformat() if self.effective_date else None,
            "employees": self.employees,
            "layoff_type": self.layoff_type,
            "source": self.source,
            "source_url": self.source_url,
            "first_seen_at": self.first_seen_at.isoformat() if self.first_seen_at else None,
        }


class Match(Base):
    """A notice that matched a company on the watch list."""

    __tablename__ = "matches"
    __table_args__ = (UniqueConstraint("notice_id", "watch_name", name="uq_match_notice_watch"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    notice_id: Mapped[int] = mapped_column(ForeignKey("notices.id", ondelete="CASCADE"), index=True)
    watch_name: Mapped[str] = mapped_column(String(200), index=True)
    role: Mapped[str] = mapped_column(String(20), default="target")
    matched_term: Mapped[str] = mapped_column(String(300))
    score: Mapped[int] = mapped_column(Integer)
    method: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    alert_status: Mapped[str | None] = mapped_column(String(20), nullable=True)  # sent | baseline

    notice: Mapped[Notice] = relationship(back_populates="matches")


class FetchRun(Base):
    """Log of one state fetch, so the dashboard can show data freshness and failures."""

    __tablename__ = "fetch_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    state: Mapped[str] = mapped_column(String(2), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="running")  # ok | error | running
    rows: Mapped[int] = mapped_column(Integer, default=0)
    new_rows: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(2000), nullable=True)


class Signal(Base):
    """An extra layoff signal for a watched company: SEC 8-K, news article, etc."""

    __tablename__ = "signals"

    id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    watch_name: Mapped[str] = mapped_column(String(200), index=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)  # sec_8k | news
    signal_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(500))
    url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    source: Mapped[str] = mapped_column(String(30), default="live")  # live | demo
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class JobSnapshot(Base):
    """Open-job count on a company's careers board on one day (for hiring-slowdown trends)."""

    __tablename__ = "job_snapshots"
    __table_args__ = (UniqueConstraint("watch_name", "snapshot_date", name="uq_jobs_watch_day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    watch_name: Mapped[str] = mapped_column(String(200), index=True)
    board: Mapped[str] = mapped_column(String(200))
    snapshot_date: Mapped[date] = mapped_column(Date, index=True)
    open_jobs: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(30), default="live")


class CompanySummary(Base):
    """Cached AI summary for a company (regenerated when its signals change)."""

    __tablename__ = "company_summaries"

    id: Mapped[int] = mapped_column(primary_key=True)
    watch_name: Mapped[str] = mapped_column(String(200), unique=True)
    input_hash: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(String(4000))
    model: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


_engines: dict[str, Engine] = {}


def _add_missing_columns(engine: Engine) -> None:
    """Tiny forward-only migration: add new nullable/defaulted columns to existing tables."""
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                ddl_type = col.type.compile(dialect=engine.dialect)
                default = ""
                if col.default is not None and getattr(col.default, "is_scalar", False):
                    val = col.default.arg
                    default = f" DEFAULT {int(val) if isinstance(val, bool) else repr(val)}"
                conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {col.name} {ddl_type}{default}"))


def get_engine(db_url: str) -> Engine:
    if db_url not in _engines:
        if db_url.startswith("sqlite:///") and db_url != "sqlite:///:memory:":
            Path(db_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(db_url, future=True)
        Base.metadata.create_all(engine)
        _add_missing_columns(engine)
        _engines[db_url] = engine
    return _engines[db_url]


def get_session(db_url: str) -> Session:
    return sessionmaker(bind=get_engine(db_url), expire_on_commit=False)()


def existing_fingerprints(session: Session, fingerprints: Iterable[str]) -> set[str]:
    fps = list(set(fingerprints))
    found: set[str] = set()
    for i in range(0, len(fps), 500):
        chunk = fps[i : i + 500]
        found.update(session.scalars(select(Notice.fingerprint).where(Notice.fingerprint.in_(chunk))))
    return found
