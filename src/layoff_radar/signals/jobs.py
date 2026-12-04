"""Hiring slowdown: count open jobs on a company's public careers board, keep daily snapshots.

Supported boards (public JSON, no key): Greenhouse, Lever, Ashby.
Watch list: jobs: "greenhouse:<board>" | "lever:<company>" | "ashby:<board>"
"""

from __future__ import annotations

from datetime import date, timedelta

from .http import session, throttle

BOARDS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{id}/jobs",
    "lever": "https://api.lever.co/v0/postings/{id}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{id}",
}


def parse_board(spec: str) -> tuple[str, str]:
    kind, _, ident = spec.partition(":")
    kind, ident = kind.strip().lower(), ident.strip()
    if kind not in BOARDS or not ident:
        raise ValueError(
            f"jobs must look like greenhouse:<board>, lever:<company> or ashby:<board>, got {spec!r}"
        )
    return kind, ident


def count_jobs(kind: str, payload) -> int:
    if kind == "greenhouse":
        return len(payload.get("jobs", []))
    if kind == "lever":
        return len(payload) if isinstance(payload, list) else 0
    if kind == "ashby":
        return len(payload.get("jobs", []))
    raise ValueError(kind)


def fetch_open_jobs(spec: str, sess=None) -> int:
    kind, ident = parse_board(spec)
    sess = sess or session()
    throttle(kind, 0.5)
    r = sess.get(BOARDS[kind].format(id=ident), timeout=30)
    r.raise_for_status()
    return count_jobs(kind, r.json())


def hiring_trend(snapshots: list[tuple[date, int]], today: date | None = None, days: int = 30) -> dict:
    """Compare today's count with the snapshot closest to `days` ago (needs some history)."""
    today = today or date.today()
    if not snapshots:
        return {"current": None, "previous": None, "change_pct": None, "days": days}
    snaps = sorted(snapshots)
    current = snaps[-1]
    target = today - timedelta(days=days)
    older = [s for s in snaps if s[0] <= target + timedelta(days=days // 3) and s[0] < current[0]]
    if not older:
        return {"current": current[1], "previous": None, "change_pct": None, "days": days}
    prev = min(older, key=lambda s: abs((s[0] - target).days))
    change = None if prev[1] == 0 else round(100 * (current[1] - prev[1]) / prev[1], 1)
    return {
        "current": current[1],
        "previous": prev[1],
        "previous_date": prev[0].isoformat(),
        "change_pct": change,
        "days": (current[0] - prev[0]).days,
    }
