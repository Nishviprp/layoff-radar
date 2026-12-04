from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from layoff_radar.alerts import (
    AlertItem,
    AlertMessage,
    DiscordChannel,
    EmailChannel,
    TelegramChannel,
    dispatch_pending,
)
from layoff_radar.alerts import channels as ch_mod
from layoff_radar.alerts.dispatch import sample_message
from layoff_radar.db import Match, Notice
from layoff_radar.demo import DEMO_WATCHLIST_PATH, load_demo
from layoff_radar.scheduler import next_run, parse_hhmm
from layoff_radar.service import run_matching
from layoff_radar.watchlist import load_watchlist


class FakeChannel:
    def __init__(self, name="fake", fail=False):
        self.name, self.fail, self.sent = name, fail, []

    def configured(self):
        return True

    def send(self, msg):
        if self.fail:
            raise ConnectionError("down")
        self.sent.append(msg)


def _item(**kw):
    base = dict(
        watch_name="Acme",
        role="employer",
        company="Acme Inc.",
        state="NJ",
        location="Newark",
        employees=75,
        notice_date=date(2026, 12, 1),
        notice_date_estimated=False,
        effective_date=date(2027, 1, 30),
        layoff_type="Layoff",
        match_method="exact",
        match_score=100,
        source_url="https://www.nj.gov/labor/",
    )
    base.update(kw)
    return AlertItem(**base)


def test_message_text_and_html():
    msg = AlertMessage([_item(role="target", watch_name="Zeta"), _item()])
    text = msg.text(today=date(2026, 12, 3))
    assert text.index("Acme (your employer)") < text.index("Zeta")  # employer first
    assert "in 58 days" in text
    assert "not legal or immigration advice" in text
    assert msg.subject.startswith("🚨 Your employer: 2 new")
    html = msg.html(today=date(2026, 12, 3))
    assert "<a href='https://www.nj.gov/labor/'>" in html
    assert "<script" not in AlertMessage([_item(company="<script>x</script>")]).html()


def test_estimated_and_fuzzy_are_flagged():
    lines = _item(notice_date_estimated=True, match_method="fuzzy", match_score=93).lines()
    assert any("estimated" in ln for ln in lines)
    assert any("fuzzy 93/100" in ln for ln in lines)


def _demo_db(session):
    load_demo(session)
    run_matching(session, load_watchlist(DEMO_WATCHLIST_PATH))


def test_dispatch_sends_once_and_baselines_old(session):
    _demo_db(session)
    fake = FakeChannel()
    res = dispatch_pending(session, [fake], max_age_days=120)
    assert len(fake.sent) == 1  # one digest message
    assert res.channels == {"fake": "ok"}
    assert res.baselined > 0  # e.g. the 300-day-old Bluepeak notice
    statuses = {m.alert_status for m in session.scalars(select(Match))}
    assert statuses == {"sent", "baseline"}
    # Second run: nothing left to send
    res2 = dispatch_pending(session, [fake], max_age_days=120)
    assert res2.sent == [] and len(fake.sent) == 1


def test_dispatch_retries_when_all_channels_fail(session):
    _demo_db(session)
    res = dispatch_pending(session, [FakeChannel(fail=True)])
    assert res.pending > 0 and not res.sent
    assert "ConnectionError" in res.channels["fake"]
    good = FakeChannel("good")
    res2 = dispatch_pending(session, [FakeChannel(fail=True), good])
    assert len(good.sent) == 1 and res2.sent


def test_dispatch_no_channels_keeps_pending(session):
    _demo_db(session)
    res = dispatch_pending(session, [])
    assert res.pending > 0
    assert session.scalars(select(Match).where(Match.alert_status == "sent")).first() is None


def test_dry_run_changes_nothing(session):
    _demo_db(session)
    res = dispatch_pending(session, [FakeChannel()], dry_run=True)
    assert res.sent
    assert all(m.alerted_at is None for m in session.scalars(select(Match)))


def test_unknown_dates_use_first_seen(session):
    _demo_db(session)
    n = session.scalars(select(Notice).where(Notice.company.like("Bluepeak Software, Inc.%"))).first()
    n.notice_date = n.effective_date = None
    n.first_seen_at = datetime.now() - timedelta(days=1)
    session.commit()
    res = dispatch_pending(session, [FakeChannel()], dry_run=True)
    assert any(i.company == n.company for i in res.sent)


class _Resp:
    def __init__(self, code=200, text="ok"):
        self.status_code, self.text = code, text


def test_discord_chunks_and_blocks_mentions(monkeypatch):
    calls = []
    monkeypatch.setattr(ch_mod.requests, "post", lambda url, json, timeout: calls.append(json) or _Resp(204))
    msg = AlertMessage([_item(watch_name=f"Co{i}") for i in range(40)])
    DiscordChannel("https://discord.com/api/webhooks/x").send(msg)
    assert len(calls) > 1
    assert all(len(c["content"]) <= 2000 for c in calls)
    assert all(c["allowed_mentions"] == {"parse": []} for c in calls)


def test_discord_error_raises(monkeypatch):
    monkeypatch.setattr(ch_mod.requests, "post", lambda *a, **k: _Resp(401, "bad"))
    with pytest.raises(RuntimeError):
        DiscordChannel("https://discord.com/api/webhooks/x").send(sample_message())


def test_telegram_payload(monkeypatch):
    calls = []
    monkeypatch.setattr(
        ch_mod.requests, "post", lambda url, json, timeout: calls.append((url, json)) or _Resp()
    )
    TelegramChannel("TOKEN", "42").send(sample_message())
    url, payload = calls[0]
    assert url.endswith("/botTOKEN/sendMessage") and payload["chat_id"] == "42"
    assert "TEST" in payload["text"]


def test_email_send_uses_starttls_and_login(monkeypatch):
    log = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            log.append(("connect", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context):
            log.append("starttls")

        def login(self, u, p):
            log.append(("login", u))

        def send_message(self, em):
            log.append(("send", em["To"], em["Subject"]))

    monkeypatch.setattr(ch_mod.smtplib, "SMTP", FakeSMTP)
    ch = EmailChannel(
        "smtp.example.com", 587, "me@example.com", "pw", "me@example.com", ["a@x.com", "b@x.com"]
    )
    ch.send(sample_message())
    assert log[0] == ("connect", "smtp.example.com", 587)
    assert "starttls" in log and ("login", "me@example.com") in log
    assert log[-1][1] == "a@x.com, b@x.com"


def test_channels_from_env(monkeypatch):
    for k in [
        "LR_SMTP_HOST",
        "LR_EMAIL_TO",
        "LR_TELEGRAM_BOT_TOKEN",
        "LR_TELEGRAM_CHAT_ID",
        "LR_DISCORD_WEBHOOK_URL",
        "LR_DESKTOP_NOTIFY",
        "LR_SMTP_USER",
        "LR_EMAIL_FROM",
    ]:
        monkeypatch.delenv(k, raising=False)
    assert ch_mod.configured_channels() == []
    monkeypatch.setenv("LR_DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/1/abc")
    monkeypatch.setenv("LR_DESKTOP_NOTIFY", "true")
    assert [c.name for c in ch_mod.configured_channels()] == ["discord", "desktop"]


def test_scheduler_next_run():
    now = datetime(2026, 12, 3, 9, 0)
    assert next_run("08:00", now) == datetime(2026, 12, 4, 8, 0)
    assert next_run("21:30", now) == datetime(2026, 12, 3, 21, 30)
    assert parse_hhmm("7:05") == (7, 5)
    with pytest.raises(ValueError):
        parse_hhmm("25:00")
