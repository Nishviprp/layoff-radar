from datetime import date, timedelta

import pytest

from layoff_radar.ai.summary import numbers_ok, summarize
from layoff_radar.demo import DEMO_WATCHLIST_PATH, load_demo
from layoff_radar.matching import WatchCompany
from layoff_radar.service import run_matching
from layoff_radar.signals import build_report, refresh_company, risk_score
from layoff_radar.signals import jobs as jobs_mod
from layoff_radar.signals import news as news_mod
from layoff_radar.signals import sec as sec_mod
from layoff_radar.watchlist import load_watchlist

SUBMISSIONS = {
    "cik": "0001234567",
    "name": "Acme Widgets Inc",
    "filings": {
        "recent": {
            "accessionNumber": ["0001-26-000003", "0001-26-000002", "0001-26-000001", "0001-20-000009"],
            "filingDate": ["2026-11-20", "2026-09-01", "2026-06-15", "2020-01-10"],
            "form": ["8-K", "10-Q", "8-K", "8-K"],
            "items": ["2.05,7.01,9.01", "", "5.02,9.01", "2.05"],
            "primaryDocument": ["acme-8k.htm", "q.htm", "x.htm", "old.htm"],
        }
    },
}


def test_parse_submissions_keeps_only_recent_restructuring_8ks():
    out = sec_mod.parse_submissions(SUBMISSIONS, since=date(2025, 12, 1))
    assert len(out) == 1
    f = out[0]
    assert f.flagged_items == ["2.05"] and f.filing_date == date(2026, 11, 20)
    assert f.url == "https://www.sec.gov/Archives/edgar/data/1234567/000126000003/acme-8k.htm"
    assert "Item 2.05" in f.title


def test_extract_item_takes_body_not_cover_page():
    html = (
        "<p>Item 2.05 Costs Associated with Exit</p><p>Item 9.01 Exhibits</p>"
        "<p>Item 2.05. Costs Associated with Exit or Disposal Activities.</p>"
        "<p>On November 18, the Board approved a plan to reduce the workforce by approximately 12%.</p>"
        "<p>Item 9.01 Financial Statements and Exhibits.</p>"
    )
    body = sec_mod.extract_item(sec_mod.html_to_text(html), "2.05")
    assert "approximately 12%" in body and "Financial Statements" not in body


def test_resolve_cik():
    tickers = [
        {"cik": 1, "ticker": "ACME", "title": "Acme Widgets Inc"},
        {"cik": 2, "ticker": "BETA", "title": "Beta Corp"},
        {"cik": 3, "ticker": "DUPA", "title": "Dup Co"},
        {"cik": 4, "ticker": "DUPB", "title": "Dup Co"},
    ]
    assert sec_mod.resolve_cik(WatchCompany("Anything", ticker="beta"), tickers) == 2
    assert sec_mod.resolve_cik(WatchCompany("Acme Widgets, Inc."), tickers) == 1
    assert sec_mod.resolve_cik(WatchCompany("X", cik="0000999"), tickers) == 999
    assert sec_mod.resolve_cik(WatchCompany("Dup Co"), tickers) is None  # ambiguous
    assert sec_mod.resolve_cik(WatchCompany("Nobody"), tickers) is None


RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Acme Widgets to cut 500 jobs in restructuring - Reuters</title>
<link>https://news.example/1</link>
<pubDate>Mon, 30 Nov 2026 10:00:00 GMT</pubDate><source>Reuters</source></item>
<item><title>Acme Widgets launches new widget - Verge</title>
<link>https://news.example/2</link>
<pubDate>Mon, 30 Nov 2026 10:00:00 GMT</pubDate><source>Verge</source></item>
<item><title>Acme Bakery layoffs announced - Local</title>
<link>https://news.example/3</link>
<pubDate>Sun, 29 Nov 2026 10:00:00 GMT</pubDate><source>Local</source></item>
</channel></rss>"""


def test_parse_rss_and_relevance():
    arts = news_mod.parse_rss(RSS)
    assert arts[0].title == "Acme Widgets to cut 500 jobs in restructuring" and arts[0].source == "Reuters"
    assert arts[0].published == date(2026, 11, 30)
    names = ["acme widgets"]
    assert [news_mod.relevant(a, names) for a in arts] == [True, False, False]


def test_jobs_board_parsing_and_trend():
    assert jobs_mod.parse_board("greenhouse:acme") == ("greenhouse", "acme")
    with pytest.raises(ValueError):
        jobs_mod.parse_board("workday:acme")
    assert jobs_mod.count_jobs("greenhouse", {"jobs": [1, 2, 3]}) == 3
    assert jobs_mod.count_jobs("lever", [1, 2]) == 2
    assert jobs_mod.count_jobs("ashby", {"jobs": [1]}) == 1
    t = date(2026, 12, 3)
    snaps = [(t - timedelta(days=60), 200), (t - timedelta(days=31), 100), (t, 50)]
    tr = jobs_mod.hiring_trend(snaps, t)
    assert (tr["previous"], tr["current"], tr["change_pct"], tr["days"]) == (100, 50, -50.0, 31)
    assert jobs_mod.hiring_trend([(t, 50)], t)["change_pct"] is None


def test_risk_score_levels():
    none = risk_score({"notices_90d": 0, "notices_365d": 0, "states_365d": []}, 0, 0, 0, {})
    assert none.score == 0 and none.level == "low"
    hist = {
        "notices_90d": 2,
        "notices_365d": 3,
        "states_365d": ["NJ", "NY"],
        "next_layoff_date": "2027-01-01",
    }
    high = risk_score(hist, 1, 2, 2, {"change_pct": -60, "days": 30})
    assert high.level == "high" and high.score <= 100
    assert any("SEC" in f for f in high.factors)


def test_numbers_guard():
    src = "Plan to reduce workforce by approximately 9% ... 120 workers"
    assert numbers_ok("They plan to cut about 9% of staff.", src)
    assert not numbers_ok("They will cut 2,000 jobs.", src)


class FakeLLM:
    label = "fake:model"

    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    def complete(self, system, prompt, max_tokens=400):
        self.calls += 1
        return self.answer


def test_summarize_uses_llm_but_rejects_invented_numbers():
    hist = {"notices_365d": 1, "workers_365d": 80, "last_notice": "2026-11-01"}
    news = [{"date": "2026-11-30", "title": "Acme to cut 9% of staff", "source": "X"}]
    text, model = summarize(FakeLLM("Acme said it will cut 9% of staff."), "Acme", hist, [], news, {})
    assert model == "fake:model" and "9%" in text
    text, model = summarize(FakeLLM("Acme will fire 5000 people."), "Acme", hist, [], news, {})
    assert model.startswith("template") and "5000" not in text
    text, model = summarize(FakeLLM("x"), "Acme", hist, [], [], {})  # nothing to summarize -> no LLM call
    assert model == "template"


def _demo(session):
    load_demo(session)
    wl = load_watchlist(DEMO_WATCHLIST_PATH)
    run_matching(session, wl)
    return {w.name: w for w in wl}


def test_build_report_from_demo(session):
    wl = _demo(session)
    r = build_report(session, wl["Bluepeak Software"])
    assert r.risk.level == "high"
    assert len(r.filings) == 1 and "9%" in r.filings[0]["excerpt"]
    assert len(r.news) == 3 and r.hiring["change_pct"] < 0
    assert r.history["notices_365d"] == 5
    assert build_report(session, wl["Orbitive Semiconductors"]).risk.level == "low"
    d = r.as_dict()
    assert d["risk"]["score"] == r.risk.score and d["summary"]


def test_summary_is_cached(session):
    wl = _demo(session)
    llm = FakeLLM("Bluepeak plans to cut about 9% of staff.")
    build_report(session, wl["Bluepeak Software"], llm=llm)
    build_report(session, wl["Bluepeak Software"], llm=llm)
    assert llm.calls == 1


def test_refresh_company_isolates_failures(session, tmp_path, monkeypatch):
    from layoff_radar.signals import refresh as ref

    monkeypatch.setattr(ref, "fetch_sec", lambda *a: (_ for _ in ()).throw(LookupError("no SEC company")))
    monkeypatch.setattr(
        ref.news_mod,
        "fetch_news",
        lambda w, since: [news_mod.Article("Acme to cut jobs", "https://n/1", date.today(), "Wire")],
    )
    monkeypatch.setattr(ref.jobs_mod, "fetch_open_jobs", lambda spec: 42)
    w = WatchCompany("Acme", jobs="greenhouse:acme")
    errors = refresh_company(session, w, tmp_path)
    assert list(errors) == ["sec"]
    r = build_report(session, w)
    assert len(r.news) == 1 and r.hiring["current"] == 42
    refresh_company(session, w, tmp_path)  # same article + same day snapshot -> no duplicates
    assert len(build_report(session, w).news) == 1


def test_sec_signal_alerts(session):
    from layoff_radar.alerts import dispatch_pending

    wl = _demo(session)

    class Fake:
        name, sent = "fake", []

        def send(self, msg):
            self.sent.append(msg)

    ch = Fake()
    roles = {n: w.role for n, w in wl.items()}
    dispatch_pending(session, [ch], roles=roles)
    msg = ch.sent[0]
    assert len(msg.signals) == 1  # the recent Bluepeak 8-K; the 130-day-old one is baselined
    assert "SEC" in msg.subject and "📄" in msg.text()
