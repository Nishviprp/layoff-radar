"""Command line: `lr` (short) or `layoff-radar`."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import func, select

from . import __version__
from .config import get_settings
from .db import FetchRun, Match, Notice, get_session
from .matching import WatchCompany, match_company, normalize_name
from .service import prune_stale_matches, recent_matches, run_matching
from .warn import fetch_states, ingest_csv, parse_states, supported_states
from .watchlist import load_watchlist, save_watchlist, write_example

app = typer.Typer(
    help="layoff-radar: personal layoff early warning from public WARN notices.",
    no_args_is_help=True,
    add_completion=False,
)
watch_app = typer.Typer(help="Manage the watch list.", no_args_is_help=True)
app.add_typer(watch_app, name="watch")
console = Console()


def _session():
    return get_session(get_settings().db_url)


def _watchlist() -> list[WatchCompany]:
    return load_watchlist(get_settings().watchlist_path)


def _states_for(watchlist: list[WatchCompany], override: str | None) -> list[str]:
    s = get_settings()
    if override:
        return parse_states(override)
    if s.states:
        return parse_states(s.states)
    wanted = sorted({st for w in watchlist for st in w.states})
    if wanted and all(w.states for w in watchlist):
        return parse_states(wanted)
    return supported_states()


def _print_matches(rows: list[tuple[Match, Notice]], title: str) -> None:
    if not rows:
        console.print(f"[green]{title}: none[/green]")
        return
    t = Table(title=title, show_lines=False)
    for col in ["Watch", "Role", "Filed as", "State", "Notice", "Layoff", "Workers", "Match"]:
        t.add_column(col)
    for m, n in rows:
        t.add_row(
            m.watch_name,
            "[bold red]employer[/]" if m.role == "employer" else "target",
            n.company,
            n.state,
            str(n.notice_date or "?"),
            str(n.effective_date or "?"),
            str(n.employees or "?"),
            f"{m.method} {m.score}",
        )
    console.print(t)


@app.callback()
def main(verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug logs.")) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )


@app.command()
def version() -> None:
    """Print the version."""
    console.print(f"layoff-radar {__version__}")


@app.command()
def init() -> None:
    """Create watchlist.yaml (if missing) and the database."""
    s = get_settings()
    created = write_example(s.watchlist_path)
    _session().close()
    console.print(
        f"Watch list: {s.watchlist_path} ({'created - edit it now' if created else 'already exists'})"
    )
    console.print(f"Database:   {s.db_url}")


@app.command()
def demo(clear: bool = typer.Option(False, "--clear", help="Remove demo data instead.")) -> None:
    """Load fictional sample notices + a demo watch list (works offline)."""
    from .demo import DEMO_WATCHLIST_PATH, clear_demo, load_demo

    s = get_settings()
    session = _session()
    if clear:
        console.print(f"Removed {clear_demo(session)} demo notices.")
        return
    n = load_demo(session)
    if not s.watchlist_path.exists():
        shutil.copy(DEMO_WATCHLIST_PATH, s.watchlist_path)
        console.print(f"Copied demo watch list to {s.watchlist_path}")
    wl = _watchlist()
    prune_stale_matches(session, wl)
    new = run_matching(session, wl, threshold=s.match_threshold)
    console.print(f"Loaded {n} fictional demo notices; {len(new)} watch-list matches.")
    console.print("Next: [bold]lr check --no-fetch[/bold]")


@app.command()
def states() -> None:
    """List states covered by warn-scraper."""
    from .warn import STATE_NAMES

    codes = supported_states()
    console.print(
        f"{len(codes)} states/territories: " + ", ".join(f"{c} ({STATE_NAMES.get(c, c)})" for c in codes)
    )


@app.command()
def fetch(states: str = typer.Option(None, "--states", "-s", help="e.g. NJ,NY,CA or all")) -> None:
    """Download the latest WARN notices (no matching)."""
    s = get_settings()
    codes = _states_for(_watchlist(), states)
    _do_fetch(codes)
    console.print(f"Data in {s.db_url}")


def _do_fetch(codes: list[str]) -> list:
    s = get_settings()
    session = _session()
    results = []
    with console.status("Fetching WARN notices...") as status:
        for code in codes:
            status.update(f"Fetching {code} ...")
            results.extend(fetch_states(session, [code], s.scraper_dir, s.cache_dir))
    ok = [r for r in results if r.ok]
    bad = [r for r in results if not r.ok]
    console.print(f"Fetched {len(ok)}/{len(results)} states, {sum(len(r.new) for r in ok)} new notices.")
    for r in bad:
        console.print(f"[yellow]  {r.state} failed: {r.error[:160]}[/yellow]")
    return results


@app.command()
def ingest(
    path: Path = typer.Argument(..., exists=True, readable=True),
    state: str = typer.Option(..., "--state", "-s", help="Two-letter state code for this CSV."),
) -> None:
    """Load a WARN CSV you downloaded yourself (any state's format)."""
    res = ingest_csv(_session(), path, state)
    console.print(f"{res.state}: {res.rows} notices read, {len(res.new)} new.")


@app.command()
def check(
    no_fetch: bool = typer.Option(False, "--no-fetch", help="Only match data already in the database."),
    states: str = typer.Option(None, "--states", "-s", help="e.g. NJ,NY,CA or all"),
    days: int = typer.Option(365, help="Show matches with notices from the last N days."),
) -> None:
    """Fetch new notices and show matches for your watch list."""
    s = get_settings()
    wl = _watchlist()
    if not wl:
        console.print(
            f"[yellow]Watch list is empty: {s.watchlist_path}. Run `lr init` or `lr watch add`.[/yellow]"
        )
        raise typer.Exit(1)
    if not no_fetch:
        _do_fetch(_states_for(wl, states))
    session = _session()
    prune_stale_matches(session, wl)
    new = run_matching(session, wl, threshold=s.match_threshold)
    _print_matches([(m.match, m.notice) for m in new], f"NEW matches ({len(new)})")
    recent = recent_matches(session, days)
    _print_matches([(m, m.notice) for m in recent], f"All matches, last {days} days ({len(recent)})")


@app.command()
def search(query: str, limit: int = 20) -> None:
    """Fuzzy-search all stored notices for a company name."""
    probe = WatchCompany(name=query)
    session = _session()
    hits = []
    q = normalize_name(query)
    first = q.split()[0][:3] if q else ""
    rows = session.scalars(select(Notice).where(Notice.company_norm.like(f"%{first}%")))
    for n in rows:
        res = match_company(n.company, n.state, [probe], threshold=85)
        if res:
            hits.append((res[0].score, n))
    hits.sort(key=lambda x: (x[0], x[1].notice_date or 0), reverse=True)
    t = Table(title=f"Notices matching '{query}'")
    for col in ["Score", "Company", "State", "Notice", "Workers", "Source"]:
        t.add_column(col)
    for score, n in hits[:limit]:
        t.add_row(
            str(score), n.company, n.state, str(n.notice_date or "?"), str(n.employees or "?"), n.source
        )
    console.print(t if hits else f"No notices found for '{query}'.")


@app.command()
def status() -> None:
    """Database totals and last fetch per state."""
    session = _session()
    total = session.scalar(select(func.count(Notice.id)))
    matches = session.scalar(select(func.count(Match.id)))
    console.print(f"Notices: {total}  |  Matches: {matches}  |  Watch list: {len(_watchlist())} companies")
    runs = session.scalars(select(FetchRun).order_by(FetchRun.started_at.desc()).limit(60))
    seen, t = set(), Table(title="Last fetch per state")
    for col in ["State", "When (UTC)", "Status", "Rows", "New", "Error"]:
        t.add_column(col)
    for r in runs:
        if r.state in seen:
            continue
        seen.add(r.state)
        t.add_row(
            r.state,
            f"{r.started_at:%Y-%m-%d %H:%M}",
            r.status,
            str(r.rows),
            str(r.new_rows),
            (r.error or "")[:60],
        )
    if seen:
        console.print(t)


@watch_app.command("list")
def watch_list() -> None:
    """Show the watch list."""
    wl = _watchlist()
    t = Table(title=f"Watch list ({get_settings().watchlist_path})")
    for col in ["Name", "Role", "Aliases", "Exclude", "States"]:
        t.add_column(col)
    for w in wl:
        t.add_row(w.name, w.role, ", ".join(w.aliases), ", ".join(w.exclude), ", ".join(w.states) or "all")
    console.print(t)


@watch_app.command("add")
def watch_add(
    name: str,
    role: str = typer.Option("target", help="employer or target"),
    alias: list[str] = typer.Option(None, "--alias", "-a", help="Other legal names (repeatable)."),
    state: list[str] = typer.Option(None, "--state", "-s", help="Limit to states (repeatable)."),
) -> None:
    """Add a company to the watch list."""
    s = get_settings()
    wl = _watchlist()
    if any(normalize_name(w.name) == normalize_name(name) for w in wl):
        console.print(f"[yellow]{name} is already on the watch list.[/yellow]")
        raise typer.Exit(1)
    if role not in {"employer", "target"}:
        raise typer.BadParameter("role must be employer or target")
    wl.append(
        WatchCompany(name=name, role=role, aliases=list(alias or []), states=[x.upper() for x in state or []])
    )
    save_watchlist(s.watchlist_path, wl)
    console.print(f"Added {name} ({role}).")


@watch_app.command("remove")
def watch_remove(name: str) -> None:
    """Remove a company from the watch list."""
    s = get_settings()
    wl = _watchlist()
    keep = [w for w in wl if normalize_name(w.name) != normalize_name(name)]
    if len(keep) == len(wl):
        console.print(f"[yellow]{name} not found.[/yellow]")
        raise typer.Exit(1)
    save_watchlist(s.watchlist_path, keep)
    console.print(f"Removed {name}.")


if __name__ == "__main__":
    app()
