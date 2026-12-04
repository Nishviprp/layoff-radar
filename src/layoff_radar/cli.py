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
alerts_app = typer.Typer(help="Alert channels: email, Telegram, Discord, desktop.", no_args_is_help=True)
app.add_typer(alerts_app, name="alerts")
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


@app.command()
def run(
    no_fetch: bool = typer.Option(False, "--no-fetch", help="Skip downloading; match + alert only."),
    states: str = typer.Option(None, "--states", "-s", help="e.g. NJ,NY,CA or all"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show what would be sent; send nothing."),
    signals: bool = typer.Option(True, "--signals/--no-signals", help="Also refresh SEC/news/jobs signals."),
) -> None:
    """The daily job: fetch new notices, match the watch list, send alerts once per new match."""
    from datetime import datetime

    from .alerts import configured_channels, dispatch_pending

    s = get_settings()
    wl = _watchlist()
    console.print(f"[bold]layoff-radar run[/bold] {datetime.now():%Y-%m-%d %H:%M}")
    if not wl:
        console.print(f"[yellow]Watch list is empty: {s.watchlist_path}[/yellow]")
        raise typer.Exit(1)
    if not no_fetch:
        _do_fetch(_states_for(wl, states))
    session = _session()
    prune_stale_matches(session, wl)
    new = run_matching(session, wl, threshold=s.match_threshold)
    if signals and not no_fetch:
        from .signals import refresh_company

        with console.status("Checking SEC filings, news and job boards..."):
            for w in wl:
                errs = refresh_company(session, w, s.data_dir)
                for src, err in errs.items():
                    console.print(f"[dim]  {w.name} {src}: {err[:100]}[/dim]")
    channels = configured_channels()
    res = dispatch_pending(
        session,
        channels,
        max_age_days=s.alert_max_age_days,
        dry_run=dry_run,
        roles={w.name: w.role for w in wl},
    )
    console.print(f"New matches: {len(new)}  |  history recorded silently: {res.baselined}")
    if dry_run:
        console.print(f"[cyan]Dry run - would alert {len(res.sent)} match(es):[/cyan]")
        for item in res.sent:
            where = f"{item.company}, {item.state}" if hasattr(item, "company") else item.title
            console.print(f"  {item.headline()} - {where}")
        return
    for name, status in res.channels.items():
        console.print(f"  {name}: " + ("[green]sent[/green]" if status == "ok" else f"[red]{status}[/red]"))
    if res.sent:
        console.print(f"[bold]Alerted {len(res.sent)} match(es).[/bold]")
    if res.pending:
        why = "no alert channel configured (see .env.example)" if not channels else "all channels failed"
        console.print(f"[yellow]{res.pending} match(es) not sent: {why}. Will retry next run.[/yellow]")


_LEVEL_STYLE = {"high": "bold red", "elevated": "yellow", "low": "green"}


def _reports(company: str | None, fetch: bool, ai: bool):
    from .ai.llm import get_llm
    from .signals import build_report, refresh_company

    s = get_settings()
    wl = _watchlist()
    if company:
        wl = [w for w in wl if normalize_name(w.name) == normalize_name(company)]
        if not wl:
            console.print(f"[yellow]{company} is not on the watch list.[/yellow]")
            raise typer.Exit(1)
    session = _session()
    run_matching(session, wl, threshold=s.match_threshold)
    llm = get_llm() if ai else None
    reports = []
    with console.status("Checking signals...") as status:
        for w in wl:
            status.update(f"{w.name}: SEC, news, jobs...")
            errors = refresh_company(session, w, s.data_dir, fetch=fetch)
            status.update(f"{w.name}: summary{' (' + llm.label + ')' if llm else ''}...")
            reports.append(build_report(session, w, llm=llm, errors=errors))
    return reports


@app.command()
def signals(
    company: str = typer.Option(None, "--company", "-c", help="Only this watch-list company."),
    no_fetch: bool = typer.Option(False, "--no-fetch", help="Use stored signals only (offline)."),
    no_ai: bool = typer.Option(False, "--no-ai", help="Skip the AI summary."),
) -> None:
    """Risk overview for every watched company: WARN history, SEC 8-K, news, hiring."""
    reports = sorted(_reports(company, not no_fetch, not no_ai), key=lambda r: -r.risk.score)
    t = Table(title="Layoff signals (higher = more warning signs; not a prediction)")
    for col in ["Company", "Role", "Risk", "WARN 12m", "SEC 8-K", "News 90d", "Open jobs", "Why"]:
        t.add_column(col)
    for r in reports:
        h = r.hiring
        jobs = (
            "-"
            if h.get("current") is None
            else (
                f"{h['current']} ({h['change_pct']:+.0f}%)"
                if h.get("change_pct") is not None
                else str(h["current"])
            )
        )
        t.add_row(
            r.watch.name,
            r.watch.role,
            f"[{_LEVEL_STYLE[r.risk.level]}]{r.risk.score} {r.risk.level}[/]",
            f"{r.history['notices_365d']} ({r.history['workers_365d']} workers)",
            str(len(r.filings)),
            str(len(r.news)),
            jobs,
            "; ".join(r.risk.factors[:3]),
        )
    console.print(t)
    console.print('[dim]Details: lr report "Company"[/dim]')


@app.command()
def report(
    company: str,
    no_fetch: bool = typer.Option(False, "--no-fetch", help="Use stored signals only (offline)."),
    no_ai: bool = typer.Option(False, "--no-ai", help="Skip the AI summary."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
) -> None:
    """Full signal report for one watched company."""
    import json

    r = _reports(company, not no_fetch, not no_ai)[0]
    if as_json:
        print(json.dumps(r.as_dict(), indent=2, default=str))
        return
    style = _LEVEL_STYLE[r.risk.level]
    console.print(
        f"\n[bold]{r.watch.name}[/bold] ({r.watch.role})  risk [{style}]{r.risk.score}/100 {r.risk.level}[/]"
    )
    for f in r.risk.factors:
        console.print(f"  {f}")
    console.print(f"\n[bold]Summary[/bold] [dim]({r.summary_model})[/dim]\n  {r.summary}")
    h = r.history
    console.print(
        f"\n[bold]WARN history[/bold]  total {h['notices_total']} | 90d {h['notices_90d']} | "
        f"12m {h['notices_365d']} ({h['workers_365d']} workers) | last {h['last_notice'] or '-'}"
        f" | next layoff date {h['next_layoff_date'] or '-'}"
    )
    if r.filings:
        console.print("\n[bold]SEC 8-K restructuring filings (12 months)[/bold]")
        for f in r.filings:
            console.print(f"  {f['date']}  {f['title']}  {f['url'] or ''}")
    if r.news:
        console.print("\n[bold]News (90 days)[/bold]")
        for n in r.news[:10]:
            console.print(f"  {n['date'] or '?'}  {n['title']}  [dim]{n['source']}[/dim]")
    if r.hiring.get("current") is not None:
        hh = r.hiring
        trend = (
            f" vs {hh['previous']} {hh['days']} days ago ({hh['change_pct']:+.0f}%)"
            if hh.get("change_pct") is not None
            else " (trend needs a few weeks of daily runs)"
        )
        console.print(f"\n[bold]Hiring[/bold]  open jobs {hh['current']}{trend}")
    for src, err in r.errors.items():
        console.print(f"[dim]  {src} unavailable: {err[:120]}[/dim]")
    console.print(
        "\n[dim]Signals are public information, not a prediction, and not legal or immigration advice.[/dim]"
    )


@alerts_app.command("status")
def alerts_status() -> None:
    """Show which alert channels are configured."""
    from .alerts import all_channels

    for ch in all_channels():
        mark = "[green]configured[/green]" if ch.configured() else "[dim]not set[/dim]"
        console.print(f"  {ch.name:<9} {mark}")


@alerts_app.command("test")
def alerts_test() -> None:
    """Send a clearly-marked TEST alert to every configured channel."""
    from .alerts import configured_channels, send_test

    channels = configured_channels()
    if not channels:
        console.print("[yellow]No channels configured. Copy .env.example to .env and fill one in.[/yellow]")
        raise typer.Exit(1)
    failed = False
    for name, status in send_test(channels).items():
        ok = status == "ok"
        failed |= not ok
        console.print(f"  {name}: " + ("[green]sent[/green]" if ok else f"[red]{status}[/red]"))
    if failed:
        raise typer.Exit(1)


@app.command()
def daemon(
    at: str = typer.Option("08:00", help="Local time to run every day (HH:MM)."),
    now: bool = typer.Option(False, "--now", help="Also run once immediately."),
) -> None:
    """Keep running and do the daily job at a fixed time (used by Docker)."""
    import time

    from .scheduler import next_run

    if now:
        _safe_run()
    while True:
        nxt = next_run(at)
        console.print(f"Next run: {nxt:%Y-%m-%d %H:%M}")
        while (wait := (nxt - nxt.now()).total_seconds()) > 0:
            time.sleep(min(wait, 300))
        _safe_run()


def _safe_run() -> None:
    try:
        run(no_fetch=False, states=None, dry_run=False, signals=True)
    except typer.Exit:
        pass
    except Exception as exc:  # keep the daemon alive
        console.print(f"[red]Run failed: {exc}[/red]")


@app.command("install-task")
def install_task(
    at: str = typer.Option("08:00", help="Local time to run every day (HH:MM)."),
    remove: bool = typer.Option(False, "--remove", help="Remove the scheduled task."),
) -> None:
    """Schedule the daily job on this computer (Windows Task Scheduler, or prints a cron line)."""
    import platform

    from .scheduler import install_windows_task, remove_windows_task, unix_cron_line

    if platform.system() != "Windows":
        console.print("Add this line with [bold]crontab -e[/bold]:")
        console.print(unix_cron_line(at))
        return
    msg = remove_windows_task() if remove else install_windows_task(at)
    console.print(msg)


if __name__ == "__main__":
    app()
