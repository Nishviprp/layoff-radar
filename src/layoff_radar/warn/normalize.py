"""Turn each state's raw WARN CSV (all with different columns) into one schema.

warn-scraper writes one CSV per state with that state's own column names.
We map columns with ordered keyword rules, then parse dates and employee counts.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from dateutil import parser as dateparser

from ..matching import normalize_name

# Ordered rules: the first rule that finds an unused column wins. Each rule is
# (must contain all of these words, must contain none of these words).
COLUMN_RULES: dict[str, list[tuple[tuple[str, ...], tuple[str, ...]]]] = {
    "company": [
        (("company", "name"), ()),
        (("employer", "name"), ()),
        (("business", "name"), ()),
        (("company",), ("address", "contact", "phone", "type", "action")),
        (("employer",), ("address", "contact", "phone", "type")),
        (("business",), ("address", "type")),
        (("organization",), ()),
        (("name",), ("contact", "county", "city", "file", "union")),
    ],
    "notice_date": [
        (("notice", "date"), ()),
        (("date", "received"), ()),
        (("received", "date"), ()),
        (("warn", "date"), ()),
        (("notification", "date"), ()),
        (("date", "notice"), ()),
        (("received",), ()),
        (("date", "posted"), ()),
        (("month", "posted"), ()),
        (("posted",), ()),
        (("date", "filed"), ()),
        (("initial", "report"), ()),
    ],
    "effective_date": [
        (("effective", "date"), ()),
        (("layoff", "date"), ()),
        (("closure", "date"), ()),
        (("closing", "date"), ()),
        (("separation", "date"), ()),
        (("date", "layoff"), ()),
        (("date", "closure"), ()),
        (("planned", "date"), ()),
        (("projected", "date"), ()),
        (("start", "date"), ()),
        (("effective",), ()),
        (("layoff", "begin"), ()),
    ],
    "employees": [
        (("employees", "affected"), ("at the location", "type")),
        (("workers", "affected"), ()),
        (("jobs", "affected"), ()),
        (("jobs", "impacted"), ()),
        (("workforce", "affected"), ()),
        (("affected",), ("type", "union", "county", "city")),
        (("total", "layoffs"), ()),
        (("number", "employees"), ("at the location", "total number of employees")),
        (("number", "affected"), ()),
        (("number", "workers"), ()),
        (("total", "notified"), ()),
        (("dislocated",), ()),
        (("layoffs",), ("temp", "date", "type")),
        (("employees",), ("at the location", "type")),
        (("headcount",), ()),
    ],
    "location": [
        (("city",), ("company",)),
        (("location",), ("employees",)),
        (("address",), ()),
        (("county",), ()),
        (("region",), ()),
    ],
    "layoff_type": [
        (("type", "action"), ()),
        (("notice", "type"), ()),
        (("layoff", "type"), ()),
        (("closure", "layoff"), ()),
        (("warn", "type"), ()),
        (("type",), ("employees", "company", "business")),
        (("closure",), ("date",)),
    ],
}

# Hand-written overrides for states whose headers trip the generic rules.
STATE_OVERRIDES: dict[str, dict[str, str]] = {}


def _norm_header(h: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9#]+", " ", str(h).lower())).strip()


def map_columns(headers: list[str], state: str | None = None) -> dict[str, str]:
    """Return {field: original header} for the fields we could find."""
    normed = {h: _norm_header(h) for h in headers if h is not None}
    mapping: dict[str, str] = {}
    used: set[str] = set()
    overrides = STATE_OVERRIDES.get((state or "").upper(), {})
    for fld, header in overrides.items():
        if header in normed:
            mapping[fld] = header
            used.add(header)
    for fld, rules in COLUMN_RULES.items():
        if fld in mapping:
            continue
        for must, must_not in rules:
            hit = next(
                (
                    h
                    for h, n in normed.items()
                    if h not in used
                    and all(re.search(rf"\b{re.escape(w)}", n) for w in must)
                    and not any(x in n for x in must_not)
                ),
                None,
            )
            if hit:
                mapping[fld] = hit
                used.add(hit)
                break
    return mapping


_EXCEL_EPOCH = datetime(1899, 12, 30)
_DATE_TOKEN = re.compile(r"\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b")
_MONTHS = {
    m: i
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ],
        start=1,
    )
    for m in names
}


def month_only(value) -> int | None:
    """'January' -> 1. Some states (e.g. NJ) give only the month a notice was posted."""
    if value is None:
        return None
    return _MONTHS.get(str(value).strip().lower().rstrip("."))


def infer_notice_date(month: int, effective: date | None) -> date | None:
    """Notice is filed before the layoff: pick the latest such month on or before the effective date."""
    if not effective:
        return None
    year = effective.year if month <= effective.month else effective.year - 1
    return date(year, month, 1)


_MIN_DATE = date(1988, 1, 1)  # WARN Act passed in 1988


def parse_date(value, today: date | None = None) -> date | None:
    """Parse the many date styles states use. Ranges return the first date."""
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value.date()
    elif isinstance(value, date):
        result = value
    else:
        text = str(value).strip()
        if not text or text.lower() in {"n/a", "na", "none", "unknown", "tbd", "-", "nan"}:
            return None
        token = _DATE_TOKEN.search(text)
        if re.fullmatch(r"\d{5}(\.0+)?", text):  # Excel serial date
            result = (_EXCEL_EPOCH + timedelta(days=int(float(text)))).date()
        elif token:  # first numeric date, handles "8/10/26  9/10/26", "10/1/26-10/13/26"
            try:
                result = dateparser.parse(token.group(), default=datetime(2000, 1, 1)).date()
            except (ValueError, OverflowError, TypeError):
                return None
        else:
            # Take the first date in ranges/lists: "1/2/2024 - 3/4/2024", "1/2/2024; 2/5/2024"
            first = re.split(r"\s+(?:-|–|to|through|thru|&|and)\s+|;|,(?=\s*\d{1,2}/)|\n", text)[0]
            first = re.sub(r"(?i)\b(?:starting|beginning|on or about|approx\.?|est\.?)\b", "", first).strip()
            try:
                result = dateparser.parse(first, fuzzy=True, default=datetime(2000, 1, 1)).date()
            except (ValueError, OverflowError, TypeError):
                return None
            if not re.search(r"\d{4}|\d{1,2}/\d{1,2}/\d{2}\b", first):
                return None  # no year in the text -> don't guess
    today = today or date.today()
    if result < _MIN_DATE or result > today + timedelta(days=3 * 365):
        return None
    return result


def parse_int(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value) if value >= 0 else None
    text = str(value).replace(",", "")
    m = re.search(r"\d+", text)
    if not m:
        return None
    n = int(m.group())
    return n if n < 1_000_000 else None


@dataclass
class NormalizedNotice:
    state: str
    company: str
    company_norm: str
    location: str | None = None
    notice_date: date | None = None
    effective_date: date | None = None
    employees: int | None = None
    layoff_type: str | None = None
    source: str = "warn-scraper"
    source_url: str | None = None
    raw: dict = field(default_factory=dict)

    notice_date_estimated: bool = False

    @property
    def fingerprint(self) -> str:
        """Identity of the source row (not our parsed values), so parser fixes update rows in place."""
        if self.raw:
            body = json.dumps(
                {k.strip().lower(): (v or "").strip() for k, v in self.raw.items() if k}, sort_keys=True
            )
        else:
            body = "|".join(
                [
                    self.company_norm,
                    self.notice_date.isoformat() if self.notice_date else "",
                    self.effective_date.isoformat() if self.effective_date else "",
                    str(self.employees or ""),
                    (self.location or "").strip().lower(),
                ]
            )
        return hashlib.sha256(f"{self.state}|{body}".encode()).hexdigest()


def normalize_rows(
    rows: list[dict], state: str, source: str = "warn-scraper", source_url: str | None = None
) -> list[NormalizedNotice]:
    """Normalize raw dict rows from one state's CSV."""
    if not rows:
        return []
    headers = list(rows[0].keys())
    cols = map_columns(headers, state)
    if "company" not in cols:
        raise ValueError(f"{state}: could not find a company column in {headers}")
    out: list[NormalizedNotice] = []
    for row in rows:
        company = str(row.get(cols["company"]) or "").strip()
        company = re.sub(r"\s+", " ", company)
        norm = normalize_name(company)
        if not norm:
            continue

        def get(f: str, row: dict = row):
            return row.get(cols[f]) if f in cols else None

        effective = parse_date(get("effective_date"))
        notice_date = parse_date(get("notice_date"))
        estimated = False
        month = month_only(get("notice_date")) if notice_date is None else None
        if month:
            notice_date, estimated = infer_notice_date(month, effective), True
        location = str(get("location") or "").strip() or None
        ltype = str(get("layoff_type") or "").strip() or None
        out.append(
            NormalizedNotice(
                state=state.upper(),
                company=company[:300],
                company_norm=norm[:300],
                location=location[:300] if location else None,
                notice_date=notice_date,
                notice_date_estimated=estimated and notice_date is not None,
                effective_date=effective,
                employees=parse_int(get("employees")),
                layoff_type=ltype[:60] if ltype else None,
                source=source,
                source_url=source_url,
                raw={k: (str(v) if v is not None else None) for k, v in row.items() if k},
            )
        )
    return out
