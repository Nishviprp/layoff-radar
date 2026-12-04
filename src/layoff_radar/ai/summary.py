"""Company signal summary.

Facts (counts, dates) are always computed in code. The LLM only writes a short plain-English
summary of the SEC filing text and news headlines - and its answer is thrown away if it contains
any number that isn't in the source text (small local models like to invent numbers).
"""

from __future__ import annotations

import hashlib
import json
import re

from .llm import LLM

SYSTEM = (
    "You summarize public layoff signals about one company for a worried employee. "
    "Use ONLY the sources given. Never guess, predict, or give legal or immigration advice. "
    "Write 2-4 short sentences in plain English. Do not add numbers that are not in the sources. "
    "If the sources say little, say so."
)


def facts_text(company: str, history: dict, filings: list[dict], news: list[dict], hiring: dict) -> str:
    lines = [f"Company: {company}"]
    lines.append(
        f"WARN notices: {history.get('notices_90d', 0)} in 90 days, "
        f"{history.get('notices_365d', 0)} in 12 months"
        f" ({history.get('workers_365d', 0)} workers); last notice {history.get('last_notice') or 'none'}"
    )
    for f in filings[:3]:
        lines.append(f"SEC 8-K {f['date']}: {f['title']}")
        if f.get("excerpt"):
            lines.append(f"  Excerpt: {f['excerpt'][:1200]}")
    for n in news[:8]:
        lines.append(f"News {n['date'] or ''}: {n['title']} ({n.get('source', '')})")
    if hiring.get("change_pct") is not None:
        lines.append(f"Open jobs: {hiring['previous']} -> {hiring['current']} over {hiring['days']} days")
    return "\n".join(lines)


def input_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers_ok(answer: str, source: str) -> bool:
    """Every number in the answer must appear in the source."""
    src = {n.replace(",", "") for n in _NUM.findall(source)}
    return all(n.replace(",", "").rstrip(".") in src for n in _NUM.findall(answer))


def template_summary(company: str, history: dict, filings: list[dict], news: list[dict], hiring: dict) -> str:
    parts = []
    if history.get("notices_365d"):
        parts.append(
            f"{company} filed {history['notices_365d']} WARN notice(s) in the last 12 months "
            f"covering {history.get('workers_365d', 0)} workers (latest {history.get('last_notice')})."
        )
    else:
        parts.append(f"No WARN notices for {company} in the last 12 months in the states checked.")
    if filings:
        parts.append(
            f"It filed {len(filings)} SEC 8-K restructuring report(s), most recently on {filings[0]['date']}."
        )
    if news:
        parts.append(f"{len(news)} recent news headline(s) mention layoffs or restructuring.")
    if hiring.get("change_pct") is not None:
        parts.append(f"Open job postings changed {hiring['change_pct']:+.0f}% over {hiring['days']} days.")
    return " ".join(parts)


def summarize(
    llm: LLM | None, company: str, history: dict, filings: list[dict], news: list[dict], hiring: dict
) -> tuple[str, str]:
    """Returns (text, model_label). Falls back to a template if no LLM or the LLM output fails checks."""
    base = template_summary(company, history, filings, news, hiring)
    if llm is None or not (filings or news):
        return base, "template"
    source = facts_text(company, history, filings, news, hiring)
    try:
        answer = llm.complete(SYSTEM, f"Sources:\n{source}\n\nSummary:")
    except Exception:
        return base, "template (AI unavailable)"
    answer = re.sub(r"\s+", " ", answer).strip()
    if not answer or len(answer) > 1200 or not numbers_ok(answer, source):
        return base, "template (AI answer rejected)"
    return answer, llm.label


def summary_json(**kw) -> str:
    return json.dumps(kw, sort_keys=True, default=str)
