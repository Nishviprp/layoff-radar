"""SEC EDGAR: find 8-K filings that report restructuring / layoffs.

Item 2.05 of Form 8-K = "Costs Associated with Exit or Disposal Activities" - companies file it
when they commit to a restructuring such as a layoff or closure. We also flag Item 2.06
(material impairments). Data: https://data.sec.gov/submissions/CIK##########.json (free, no key).
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from ..matching import normalize_name
from .http import session, throttle

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"
FILING_INDEX_URL = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=8-K"

RESTRUCTURING_ITEMS = {
    "2.05": "Costs associated with exit or disposal activities (restructuring / layoffs)",
    "2.06": "Material impairments",
}
SEC_INTERVAL = 0.15  # SEC asks for at most 10 requests/second


@dataclass
class Filing:
    cik: int
    company: str
    form: str
    filing_date: date
    accession: str
    items: list[str]
    primary_doc: str
    excerpt: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def url(self) -> str:
        return ARCHIVE_URL.format(cik=self.cik, acc=self.accession.replace("-", ""), doc=self.primary_doc)

    @property
    def flagged_items(self) -> list[str]:
        return [i for i in self.items if i in RESTRUCTURING_ITEMS]

    @property
    def title(self) -> str:
        names = "; ".join(f"Item {i}: {RESTRUCTURING_ITEMS[i]}" for i in self.flagged_items)
        return f"{self.company} 8-K - {names}"


def _get_json(url: str, sess=None) -> dict:
    sess = sess or session()
    throttle("sec", SEC_INTERVAL)
    r = sess.get(url, timeout=20)
    if r.status_code == 403:
        raise PermissionError(
            "SEC refused the request - set LR_SEC_USER_AGENT in .env to 'Your Name your@email.com'"
        )
    r.raise_for_status()
    return r.json()


def load_tickers(cache: Path, max_age_days: int = 7, sess=None) -> list[dict]:
    """SEC's ticker -> CIK list, cached on disk."""
    if cache.exists() and datetime.fromtimestamp(cache.stat().st_mtime) > datetime.now() - timedelta(
        days=max_age_days
    ):
        return json.loads(cache.read_text(encoding="utf-8"))
    data = _get_json(TICKERS_URL, sess)
    rows = [{"cik": int(v["cik_str"]), "ticker": v["ticker"], "title": v["title"]} for v in data.values()]
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(rows), encoding="utf-8")
    return rows


def resolve_cik(watch, tickers: list[dict]) -> int | None:
    """CIK from the watch list (cik > ticker > exact normalized company-name match)."""
    if watch.cik and str(watch.cik).isdigit():
        return int(watch.cik)
    if watch.ticker:
        for t in tickers:
            if t["ticker"].upper() == watch.ticker.upper():
                return t["cik"]
    wanted = {normalize_name(n) for n in [watch.name, *watch.aliases]}
    hits = {t["cik"] for t in tickers if normalize_name(t["title"]) in wanted}
    return hits.pop() if len(hits) == 1 else None  # ambiguous -> ask user for a ticker


def parse_submissions(data: dict, since: date) -> list[Filing]:
    """8-K / 8-K/A filings with restructuring items, newest first."""
    recent = data.get("filings", {}).get("recent", {})
    cik = int(data.get("cik", 0))
    name = data.get("name", "")
    out: list[Filing] = []
    for i, form in enumerate(recent.get("form", [])):
        if form not in ("8-K", "8-K/A"):
            continue
        try:
            filed = date.fromisoformat(recent["filingDate"][i])
        except (KeyError, ValueError, IndexError):
            continue
        if filed < since:
            continue
        items = [x.strip() for x in (recent.get("items", [""] * (i + 1))[i] or "").split(",") if x.strip()]
        if not any(x in RESTRUCTURING_ITEMS for x in items):
            continue
        out.append(
            Filing(
                cik=cik,
                company=name,
                form=form,
                filing_date=filed,
                accession=recent["accessionNumber"][i],
                items=items,
                primary_doc=recent.get("primaryDocument", [""] * (i + 1))[i],
            )
        )
    return sorted(out, key=lambda f: f.filing_date, reverse=True)


def html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", raw)
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw)).replace("\xa0", " ")
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()


def extract_item(text: str, item: str = "2.05", max_chars: int = 2500) -> str:
    """The body of one 8-K item, up to the next 'Item N.NN' heading."""
    pat = re.compile(rf"Item\s*{re.escape(item)}\.?", re.IGNORECASE)
    starts = [m.end() for m in pat.finditer(text)]
    if not starts:
        return ""
    # the first mention is often the cover page list; take the longest section
    best = ""
    for s in starts:
        nxt = re.search(r"Item\s*\d\.\d\d", text[s:], re.IGNORECASE)
        body = text[s : s + (nxt.start() if nxt else max_chars)].strip(" .:\n")
        if len(body) > len(best):
            best = body
    return best[:max_chars].strip()


def fetch_filings(cik: int, since: date, with_text: bool = True, sess=None) -> list[Filing]:
    sess = sess or session()
    filings = parse_submissions(_get_json(SUBMISSIONS_URL.format(cik=cik), sess), since)
    if with_text:
        for f in filings[:5]:  # newest 5 is plenty for a summary
            try:
                throttle("sec", SEC_INTERVAL)
                r = sess.get(f.url, timeout=20)
                r.raise_for_status()
                text = html_to_text(r.text)
                f.excerpt = next(
                    (extract_item(text, i) for i in f.flagged_items if extract_item(text, i)), ""
                )
            except Exception:  # excerpt is a bonus; the filing itself still counts
                f.excerpt = ""
    return filings
