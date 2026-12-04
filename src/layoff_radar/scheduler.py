"""Daily scheduling helpers: next run time, Windows Task Scheduler, cron line."""

from __future__ import annotations

import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

TASK_NAME = "layoff-radar daily check"


def parse_hhmm(at: str) -> tuple[int, int]:
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", at.strip())
    if not m:
        raise ValueError(f"Time must be HH:MM (24h), got {at!r}")
    return int(m.group(1)), int(m.group(2))


def next_run(at: str, now: datetime | None = None) -> datetime:
    h, mnt = parse_hhmm(at)
    now = now or datetime.now()
    candidate = now.replace(hour=h, minute=mnt, second=0, microsecond=0)
    return candidate if candidate > now else candidate + timedelta(days=1)


def _lr_command() -> str:
    """Path to the `lr` launcher inside the current environment."""
    scripts = Path(sys.executable).parent
    for name in ("lr.exe", "lr"):
        if (scripts / name).exists():
            return str(scripts / name)
    return f'"{sys.executable}" -m layoff_radar.cli'


def write_run_script(folder: Path | None = None) -> Path:
    """A .bat that runs the daily job from this folder (so .env + watchlist.yaml are found)."""
    folder = (folder or Path.cwd()).resolve()
    data = folder / "data"
    data.mkdir(exist_ok=True)
    bat = data / "run-daily.bat"
    bat.write_text(
        f'@echo off\r\ncd /d "{folder}"\r\n"{_lr_command()}" run >> "data\\run.log" 2>&1\r\n',
        encoding="utf-8",
    )
    return bat


def install_windows_task(at: str) -> str:
    parse_hhmm(at)
    bat = write_run_script()
    cmd = ["schtasks", "/Create", "/F", "/SC", "DAILY", "/ST", at, "/TN", TASK_NAME, "/TR", f'"{bat}"']
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        return f"Could not create task: {res.stderr.strip() or res.stdout.strip()}"
    return (
        f"Scheduled '{TASK_NAME}' every day at {at}. Log: data\\run.log\n"
        "Your PC must be on at that time (Task Scheduler runs a missed task only if you enable that)."
    )


def remove_windows_task() -> str:
    res = subprocess.run(["schtasks", "/Delete", "/F", "/TN", TASK_NAME], capture_output=True, text=True)
    return "Removed." if res.returncode == 0 else f"Could not remove: {res.stderr.strip()}"


def unix_cron_line(at: str) -> str:
    h, m = parse_hhmm(at)
    folder = Path.cwd().resolve()
    return f'{m} {h} * * * cd "{folder}" && "{_lr_command()}" run >> data/run.log 2>&1'
