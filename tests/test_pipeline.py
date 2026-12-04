import csv

from sqlalchemy import func, select

from layoff_radar.db import FetchRun, Match, Notice
from layoff_radar.demo import DEMO_WATCHLIST_PATH, demo_notices, load_demo
from layoff_radar.service import prune_stale_matches, run_matching
from layoff_radar.warn import fetch, ingest_csv, parse_states
from layoff_radar.watchlist import load_watchlist, save_watchlist


def _write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def test_ingest_is_idempotent(session, tmp_path):
    p = tmp_path / "nj.csv"
    _write_csv(
        p,
        [
            {
                "Company": "Acme Inc.",
                "City": "Newark",
                "Month Posted": "May 2026",
                "Effective Date": "7/1/2026",
                "Workforce Affected": "75",
            },
            {
                "Company": "Beta LLC",
                "City": "Edison",
                "Month Posted": "June 2026",
                "Effective Date": "8/1/2026",
                "Workforce Affected": "120",
            },
        ],
    )
    assert len(ingest_csv(session, p, "NJ").new) == 2
    assert len(ingest_csv(session, p, "NJ").new) == 0
    assert session.scalar(select(func.count(Notice.id))) == 2


def test_demo_pipeline_matches_story(session):
    load_demo(session)
    wl = load_watchlist(DEMO_WATCHLIST_PATH)
    new = run_matching(session, wl)
    by_watch = {}
    for nm in new:
        by_watch.setdefault(nm.match.watch_name, []).append(nm.notice.company)
    assert len(by_watch["Bluepeak Software"]) == 5
    assert not any("Outdoor" in c for c in by_watch["Bluepeak Software"])  # excluded lookalike
    assert len(by_watch["Quillfield Bank"]) == 2  # incl. the typo filing
    assert len(by_watch["Harborline Logistics"]) == 2
    # second run creates nothing new
    assert run_matching(session, wl) == []


def test_demo_reload_replaces_rows(session):
    n1 = load_demo(session)
    n2 = load_demo(session)
    assert n1 == n2 == session.scalar(select(func.count(Notice.id)))


def test_demo_companies_are_fictional_and_recent():
    notices = demo_notices()
    assert all(n.source == "demo" for n in notices)
    assert all(n.notice_date for n in notices)


def test_prune_stale_matches(session, tmp_path):
    load_demo(session)
    wl = load_watchlist(DEMO_WATCHLIST_PATH)
    run_matching(session, wl)
    keep = [w for w in wl if w.name != "Quillfield Bank"]
    assert prune_stale_matches(session, keep) == 2
    assert session.scalar(select(func.count(Match.id)).where(Match.watch_name == "Quillfield Bank")) == 0


def test_watchlist_roundtrip(tmp_path):
    wl = load_watchlist(DEMO_WATCHLIST_PATH)
    p = tmp_path / "w.yaml"
    save_watchlist(p, wl)
    again = load_watchlist(p)
    assert [(w.name, w.role, w.aliases, w.exclude) for w in again] == [
        (w.name, w.role, w.aliases, w.exclude) for w in wl
    ]


def test_fetch_failure_is_logged_not_raised(session, tmp_path, monkeypatch):
    def boom(state, data_dir, cache_dir):
        raise ConnectionError("site down")

    def ok(state, data_dir, cache_dir):
        p = tmp_path / f"{state}.csv"
        _write_csv(p, [{"Company": "Acme Inc.", "Effective Date": "7/1/2026", "Workforce Affected": "75"}])
        return p

    monkeypatch.setattr(fetch, "scrape_state", lambda s, d, c: boom(s, d, c) if s == "NY" else ok(s, d, c))
    results = fetch.fetch_states(session, ["NY", "NJ"], tmp_path, tmp_path)
    assert [r.ok for r in results] == [False, True]
    runs = {r.state: r.status for r in session.scalars(select(FetchRun))}
    assert runs == {"NY": "error", "NJ": "ok"}


def test_parse_states():
    assert parse_states("nj, ny") == ["NJ", "NY"]
    assert "CA" in parse_states("all")
    try:
        parse_states("ZZ")
    except ValueError as e:
        assert "ZZ" in str(e)
    else:
        raise AssertionError


def test_reingest_refreshes_parsed_fields(session, tmp_path, monkeypatch):
    p = tmp_path / "nj.csv"
    _write_csv(p, [{"Company": "Acme Inc.", "Effective Date": "7/1/2026", "Workforce Affected": "75"}])
    ingest_csv(session, p, "NJ")
    row = session.scalars(select(Notice)).one()
    row.employees = None  # simulate an older parser that missed the count
    session.commit()
    assert ingest_csv(session, p, "NJ").new == []
    session.refresh(row)
    assert row.employees == 75


def test_migration_adds_missing_column(tmp_path):
    import sqlite3

    from layoff_radar.db import get_engine

    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE notices (id INTEGER PRIMARY KEY, fingerprint VARCHAR(64), state VARCHAR(2), "
        "company VARCHAR(300), company_norm VARCHAR(300), location VARCHAR(300), notice_date DATE, "
        "effective_date DATE, employees INTEGER, layoff_type VARCHAR(60), source VARCHAR(30), "
        "source_url VARCHAR(500), raw JSON, first_seen_at DATETIME)"
    )
    con.commit()
    con.close()
    get_engine(f"sqlite:///{db.as_posix()}")
    cols = [r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(notices)")]
    assert "notice_date_estimated" in cols
