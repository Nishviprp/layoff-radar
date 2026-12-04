"""Recent layoff / restructuring news for a company, from Google News RSS (free, no key)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

from ..matching import normalize_name
from .http import session, throttle

RSS_URL = "https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
LAYOFF_WORDS = re.compile(
    r"\b(lay\s?offs?|laid off|layoff|job cuts?|cuts? jobs|cutting jobs|cuts? \d[\d,]* jobs|"
    r"workforce reduction|"
    r"reduction in force|rif|restructur\w*|downsiz\w*|furlough\w*|plant closure|closing (?:its|the) \w+|"
    r"eliminat\w+ \d[\d,]* (?:jobs|positions|roles)|warn notice)\b",
    re.IGNORECASE,
)


@dataclass
class Article:
    title: str
    url: str
    published: date | None
    source: str


def build_query(company: str, custom: str = "") -> str:
    if custom:
        return custom
    return f'"{company}" (layoffs OR "job cuts" OR restructuring OR "workforce reduction")'


def parse_rss(xml_text: str) -> list[Article]:
    out: list[Article] = []
    root = ET.fromstring(xml_text)
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        src = (item.findtext("source") or "").strip()
        pub = item.findtext("pubDate")
        try:
            published = parsedate_to_datetime(pub).date() if pub else None
        except (TypeError, ValueError):
            published = None
        # Google appends " - Source" to titles
        if src and title.endswith(f" - {src}"):
            title = title[: -len(src) - 3]
        if title and link:
            out.append(Article(title=title, url=link, published=published, source=src))
    return out


def relevant(article: Article, names: list[str]) -> bool:
    """Headline must mention the company AND a layoff word."""
    t = normalize_name(article.title)
    mentions = any(n and re.search(rf"\b{re.escape(n)}\b", t) for n in names)
    return mentions and bool(LAYOFF_WORDS.search(article.title))


def fetch_news(watch, since: date, sess=None) -> list[Article]:
    sess = sess or session()
    throttle("gnews", 1.0)
    r = sess.get(RSS_URL.format(q=quote_plus(build_query(watch.name, watch.news_query))), timeout=20)
    r.raise_for_status()
    names = [normalize_name(n) for n in [watch.name, *watch.aliases]]
    arts = [a for a in parse_rss(r.text) if (a.published is None or a.published >= since)]
    if not watch.news_query:  # custom queries: trust the user's query
        arts = [a for a in arts if relevant(a, names)]
    seen, unique = set(), []
    for a in sorted(arts, key=lambda a: a.published or date.min, reverse=True):
        key = normalize_name(a.title)
        if key not in seen:
            seen.add(key)
            unique.append(a)
    return unique[:20]
