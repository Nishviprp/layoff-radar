"""Build the alert text once, render it for each channel."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from html import escape

from ..warn.states import STATE_NAMES

DISCLAIMER = (
    "WARN notices are public filings and can be incomplete or late. This is not legal or immigration advice."
)


@dataclass
class AlertItem:
    watch_name: str
    role: str
    company: str
    state: str
    location: str | None
    employees: int | None
    notice_date: date | None
    notice_date_estimated: bool
    effective_date: date | None
    layoff_type: str | None
    match_method: str
    match_score: int
    source_url: str | None

    @classmethod
    def from_match(cls, match, notice) -> AlertItem:
        return cls(
            watch_name=match.watch_name,
            role=match.role,
            company=notice.company,
            state=notice.state,
            location=notice.location,
            employees=notice.employees,
            notice_date=notice.notice_date,
            notice_date_estimated=bool(notice.notice_date_estimated),
            effective_date=notice.effective_date,
            layoff_type=notice.layoff_type,
            match_method=match.method,
            match_score=match.score,
            source_url=notice.source_url,
        )

    @property
    def is_employer(self) -> bool:
        return self.role == "employer"

    def days_until_layoff(self, today: date | None = None) -> int | None:
        if not self.effective_date:
            return None
        return (self.effective_date - (today or date.today())).days

    def headline(self) -> str:
        who = f"{self.watch_name} (your employer)" if self.is_employer else self.watch_name
        icon = "🚨" if self.is_employer else "⚠️"
        return f"{icon} WARN notice: {who}"

    def lines(self, today: date | None = None) -> list[str]:
        place = ", ".join(x for x in [self.location, STATE_NAMES.get(self.state, self.state)] if x)
        out = [f"Filed as: {self.company}", f"Where: {place}"]
        if self.employees:
            out.append(f"Workers affected: {self.employees}")
        if self.layoff_type:
            out.append(f"Type: {self.layoff_type}")
        if self.notice_date:
            est = " (month only, estimated)" if self.notice_date_estimated else ""
            out.append(f"Notice date: {self.notice_date:%b %d, %Y}{est}")
        if self.effective_date:
            days = self.days_until_layoff(today)
            when = f"in {days} days" if days and days > 0 else "today" if days == 0 else f"{-days} days ago"
            out.append(f"Layoff date: {self.effective_date:%b %d, %Y} ({when})")
        if self.match_method != "exact":
            out.append(f"Match: {self.match_method} {self.match_score}/100 - check the company name")
        if self.source_url:
            out.append(f"Source: {self.source_url}")
        return out


@dataclass
class SignalItem:
    """A new SEC 8-K restructuring filing for a watched company."""

    watch_name: str
    role: str
    title: str
    signal_date: date | None
    url: str | None
    excerpt: str = ""

    @property
    def is_employer(self) -> bool:
        return self.role == "employer"

    def headline(self) -> str:
        who = f"{self.watch_name} (your employer)" if self.is_employer else self.watch_name
        return f"📄 SEC restructuring filing: {who}"

    def lines(self, today: date | None = None) -> list[str]:
        out = [self.title]
        if self.signal_date:
            out.append(f"Filed: {self.signal_date:%b %d, %Y}")
        if self.excerpt:
            out.append(f"Excerpt: {self.excerpt[:300]}{'...' if len(self.excerpt) > 300 else ''}")
        if self.url:
            out.append(f"Source: {self.url}")
        return out


@dataclass
class AlertMessage:
    items: list[AlertItem]
    signals: list[SignalItem] = field(default_factory=list)

    @property
    def subject(self) -> str:
        allx = [*self.items, *self.signals]
        employer = any(i.is_employer for i in allx)
        names = sorted({i.watch_name for i in allx})
        lead = "🚨 Your employer" if employer else "⚠️ Watch list"
        parts = []
        if self.items:
            parts.append(f"{len(self.items)} new WARN notice(s)")
        if self.signals:
            parts.append(f"{len(self.signals)} SEC filing(s)")
        return f"{lead}: {' + '.join(parts)} - {', '.join(names)[:120]}"

    def ordered(self) -> list:
        warn = sorted(
            self.items,
            key=lambda i: (not i.is_employer, i.watch_name, -(i.notice_date or date.min).toordinal()),
        )
        sec = sorted(self.signals, key=lambda i: (not i.is_employer, i.watch_name))
        return warn + sec

    def text(self, today: date | None = None) -> str:
        blocks = []
        for item in self.ordered():
            blocks.append("\n".join([item.headline(), *[f"  {ln}" for ln in item.lines(today)]]))
        return "\n\n".join([*blocks, f"layoff-radar - {DISCLAIMER}"])

    def markdown(self, today: date | None = None) -> str:
        """Discord / Telegram-friendly (no special characters needing escape)."""
        blocks = []
        for item in self.ordered():
            blocks.append("\n".join([f"**{item.headline()}**", *[f"• {ln}" for ln in item.lines(today)]]))
        return "\n\n".join([*blocks, f"_layoff-radar - {DISCLAIMER}_"])

    def html(self, today: date | None = None) -> str:
        parts = ["<div style='font-family:Arial,sans-serif;font-size:14px'>"]
        for item in self.ordered():
            color = "#b42318" if item.is_employer else "#b54708"
            parts.append(f"<h3 style='color:{color};margin:16px 0 4px'>{escape(item.headline())}</h3><ul>")
            for ln in item.lines(today):
                if ln.startswith("Source: "):
                    url = escape(ln.removeprefix("Source: "))
                    parts.append(f"<li>Source: <a href='{url}'>{url}</a></li>")
                else:
                    parts.append(f"<li>{escape(ln)}</li>")
            parts.append("</ul>")
        parts.append(f"<p style='color:#667085;font-size:12px'>layoff-radar - {escape(DISCLAIMER)}</p></div>")
        return "".join(parts)

    def short(self) -> str:
        """One-liner for desktop notifications."""
        allx = self.ordered()
        first = allx[0]
        more = f" (+{len(allx) - 1} more)" if len(allx) > 1 else ""
        if isinstance(first, SignalItem):
            return f"{first.watch_name}: new SEC restructuring filing{more}"
        return f"{first.company} - {first.employees or '?'} workers, {first.state}{more}"
