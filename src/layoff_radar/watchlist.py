"""Load and save the watch list (a small YAML file you can edit by hand)."""

from __future__ import annotations

from pathlib import Path

import yaml

from .matching import WatchCompany

EXAMPLE = """\
# layoff-radar watch list
# role: employer (where you work now) or target (companies you want to join / watch)
# aliases: other legal names, subsidiaries, brands the company files WARN notices under
# exclude: names that look similar but are NOT this company
# states: limit to these states (optional; empty = all states)
# Optional extra signals:
#   ticker: stock ticker -> SEC 8-K restructuring filings (e.g. ticker: ACME)
#   jobs:   careers board -> hiring slowdown (greenhouse:<board>, lever:<company>, ashby:<board>)
#           the <board> is in the company's job-page URL, e.g. boards.greenhouse.io/<board>
#   news_query: custom news search (default: the company name)

companies:
  - name: Your Employer Inc
    role: employer
    aliases: []
    states: []

  - name: Example Target Corp
    role: target
    aliases: [Example Target Services LLC]
    exclude: []
"""


def load_watchlist(path: Path | str) -> list[WatchCompany]:
    path = Path(path)
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    items = data.get("companies", data if isinstance(data, list) else [])
    out: list[WatchCompany] = []
    for item in items:
        if isinstance(item, str):
            item = {"name": item}
        if not item or not item.get("name"):
            continue
        role = str(item.get("role", "target")).lower()
        out.append(
            WatchCompany(
                name=str(item["name"]).strip(),
                role=role if role in {"employer", "target"} else "target",
                aliases=[str(a) for a in item.get("aliases") or []],
                exclude=[str(a) for a in item.get("exclude") or []],
                states=[str(s).upper() for s in item.get("states") or []],
                notes=str(item.get("notes") or ""),
                ticker=str(item.get("ticker") or "").strip().upper(),
                cik=str(item.get("cik") or "").strip(),
                jobs=str(item.get("jobs") or "").strip(),
                news_query=str(item.get("news_query") or "").strip(),
            )
        )
    return out


def save_watchlist(path: Path | str, companies: list[WatchCompany]) -> None:
    data = {
        "companies": [
            {
                k: v
                for k, v in {
                    "name": c.name,
                    "role": c.role,
                    "aliases": c.aliases,
                    "exclude": c.exclude,
                    "states": c.states,
                    "notes": c.notes,
                }.items()
                if v or k in {"name", "role"}
            }
            for c in companies
        ]
    }
    Path(path).write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def write_example(path: Path | str) -> bool:
    path = Path(path)
    if path.exists():
        return False
    path.write_text(EXAMPLE, encoding="utf-8")
    return True
