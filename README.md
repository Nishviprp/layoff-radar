# layoff-radar

**Free, open-source personal layoff early warning.** layoff-radar watches public **WARN Act notices**
for your employer and the companies you want to join, and tells you when one shows up.

Built for people who can't afford to be surprised — especially **H-1B / OPT / visa holders**, whose
status clock can start the day a job ends.

> 🚧 Work in progress — Phase 3 of 6. Dashboard, H-1B sponsor check and visa timeline are coming.

<!-- demo GIF: docs/demo.gif -->

## Why

Under the federal WARN Act, many employers with 100+ workers must give written notice about 60 days
before a mass layoff or plant closing, and states publish those notices. But they're spread across
dozens of state websites, each in its own format, and companies file under legal names you won't
recognize ("Bluepeak Cloud Services LLC", not "Bluepeak"). layoff-radar collects them, normalizes
them, and fuzzy-matches them against your watch list.

## Quickstart

```bash
git clone https://github.com/Nishviprp/layoff-radar
cd layoff-radar
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .

lr demo                 # fictional sample notices + demo watch list (works offline)
lr check --no-fetch     # see the matches
```

Real data:

```bash
lr demo --clear
lr init                               # creates watchlist.yaml - add your employer + targets
lr watch add "Your Employer Inc" --role employer --alias "Your Employer Services LLC"
lr check --states NJ,NY,CA            # download the latest notices and match
```

## Alerts + daily mode

Copy `.env.example` to `.env` and fill in any channel — **email**, **Telegram**, **Discord** or a
**desktop pop-up**. Then:

```bash
lr alerts status        # which channels are set up
lr alerts test          # sends a clearly-marked TEST alert
lr run --dry-run        # what would be sent right now
lr run                  # fetch + match + alert (each match is alerted once, ever)
```

Run it every day, pick one:

| Where | How |
|---|---|
| Your Windows PC | `lr install-task --at 08:00` (Task Scheduler; log in `data\run.log`) |
| Mac / Linux | `lr install-task --at 08:00` prints a cron line to paste into `crontab -e` |
| Always-on box / Docker | `lr daemon --at 08:00` |
| Free in the cloud | Fork this repo → enable the **Daily WARN check** workflow (see the comments at the top of `.github/workflows/daily-check.yml`). Put your watch list in the `LR_WATCHLIST_YAML` secret so your employer stays private. |

When you add a company, its old history (older than `LR_ALERT_MAX_AGE_DAYS`, default 120) is
recorded silently, so you're not flooded with 20-year-old notices. You can still see it with `lr check`.

## Extra signals + risk score

WARN notices are only one signal. `lr signals` adds, per watched company:

| Signal | Source (free, no key) | Watch list setting |
|---|---|---|
| WARN history | your stored notices | — |
| SEC 8-K **Item 2.05** (restructuring / exit costs) | SEC EDGAR | `ticker: ACME` (public companies) |
| Layoff news headlines | Google News RSS | optional `news_query:` |
| Hiring slowdown (open jobs trend) | Greenhouse / Lever / Ashby job boards | `jobs: greenhouse:acme` |
| Plain-English summary | Ollama (local) or your OpenAI / Claude key | `LR_LLM_PROVIDER` |

The **risk score** (0–100) is simple points you can read — e.g. `+35 3 WARN notices in 90 days`,
`+20 SEC 8-K restructuring filing` — not a black-box prediction. The AI only summarizes the filing
text and headlines; facts and numbers come from code, and an AI answer containing a number that
isn't in the sources is thrown away. New SEC restructuring filings are alerted like WARN notices.

```bash
lr signals                 # table for every watched company
lr report "Acme Corp"      # full report (add --json for scripts)
```

## Commands

| Command | What it does |
|---|---|
| `lr init` | Create `watchlist.yaml` and the database |
| `lr demo` / `lr demo --clear` | Load / remove fictional demo data |
| `lr run` | Daily job: fetch, match, send alerts (`--dry-run` to preview) |
| `lr check` | Fetch new notices, match the watch list, show new + recent matches (no alerts) |
| `lr signals` / `lr report NAME` | Risk overview / full report with SEC, news, hiring, AI summary |
| `lr alerts status/test` | Check alert channels / send a test alert |
| `lr install-task --at 08:00` | Schedule the daily job on this computer |
| `lr daemon --at 08:00` | Keep running and do the daily job (Docker) |
| `lr fetch -s NJ,NY` | Only download notices |
| `lr ingest file.csv -s NJ` | Load a WARN CSV you downloaded yourself |
| `lr search "acme"` | Fuzzy-search every stored notice |
| `lr watch add/list/remove` | Manage the watch list |
| `lr states` / `lr status` | Covered states / data freshness per state |

## How company matching works

Names are normalized (case, accents, `&`→`and`, punctuation, legal suffixes like Inc/LLC/Corp/N.A.),
`d/b/a` names are split out, then matched in order: **exact → prefix → multi-word contains → fuzzy**
(typos like "Microsft Corp"). Short names (IBM, GE) never fuzzy-match. Use `aliases` for subsidiaries
and `exclude` for lookalikes (e.g. watch "Target", exclude "Target Logistics").

## Limitations of WARN data (read this)

- WARN only covers **some** layoffs: generally employers with 100+ employees and layoffs above
  certain sizes. Many layoffs never produce a notice.
- Some states have their own stricter "mini-WARN" laws; others publish late or incompletely.
- Notices are filed under **legal entity names**, so add aliases for subsidiaries.
- State websites change; a state's fetch can fail. `lr status` shows which states are fresh.
- No notice ≠ no risk. This is an early-warning signal, not a guarantee.

## Data source & credits

WARN notices are downloaded with [warn-scraper](https://github.com/biglocalnews/warn-scraper)
by Big Local News at Stanford (Apache-2.0). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Roadmap

- [x] Phase 1 — WARN fetch + normalize, fuzzy watch list matching, CLI, demo, tests, CI
- [x] Phase 2 — Alerts (email, Telegram, Discord, desktop), daily mode, GitHub Actions cron
- [x] Phase 3 — Signals: WARN history, SEC 8-K restructuring, news, hiring slowdown, AI summary, risk score
- [ ] Phase 4 — H-1B sponsor check (DOL LCA data) + visa timeline (informational only)
- [ ] Phase 5 — Streamlit dashboard, FastAPI, MCP server + agent skill
- [ ] Phase 6 — Docker Compose, one-click launcher, v0.1.0 release

## Disclaimer

layoff-radar is informational only and is **not legal or immigration advice**.

## License

MIT
