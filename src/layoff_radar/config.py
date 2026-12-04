"""Settings, read from environment variables (and a .env file if present)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _split(value: str | None) -> list[str]:
    if not value:
        return []
    return [v.strip() for v in value.split(",") if v.strip()]


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("LR_DATA_DIR", "data")))
    db_url: str = field(default_factory=lambda: os.getenv("LR_DB_URL", ""))
    watchlist_path: Path = field(default_factory=lambda: Path(os.getenv("LR_WATCHLIST", "watchlist.yaml")))
    # Comma-separated postal codes, or "all". Empty = states used in the watch list, else all.
    states: list[str] = field(default_factory=lambda: _split(os.getenv("LR_STATES")))
    match_threshold: int = field(default_factory=lambda: int(os.getenv("LR_MATCH_THRESHOLD", "92")))
    # Only alert for notices whose notice/layoff date is within this many days; older history is
    # recorded silently (so adding a company doesn't send you 10 years of old notices).
    alert_max_age_days: int = field(default_factory=lambda: int(os.getenv("LR_ALERT_MAX_AGE_DAYS", "120")))

    def __post_init__(self) -> None:
        if not self.db_url:
            self.db_url = f"sqlite:///{(self.data_dir / 'layoff_radar.db').as_posix()}"

    @property
    def scraper_dir(self) -> Path:
        return self.data_dir / "warn"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"


def get_settings() -> Settings:
    return Settings()
