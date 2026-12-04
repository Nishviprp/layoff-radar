"""Alert channels: email (SMTP), Telegram, Discord, desktop notification."""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

import requests

from .message import AlertMessage

log = logging.getLogger(__name__)
TIMEOUT = 20


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _truthy(value: str) -> bool:
    return value.lower() in {"1", "true", "yes", "on"}


class Channel:
    name = "base"

    def configured(self) -> bool:
        raise NotImplementedError

    def send(self, msg: AlertMessage) -> None:
        raise NotImplementedError


@dataclass
class EmailChannel(Channel):
    host: str
    port: int
    user: str
    password: str
    sender: str
    to: list[str]
    security: str = "starttls"  # starttls | ssl | none
    name: str = "email"

    @classmethod
    def from_env(cls) -> EmailChannel:
        return cls(
            host=_env("LR_SMTP_HOST"),
            port=int(_env("LR_SMTP_PORT", "587") or 587),
            user=_env("LR_SMTP_USER"),
            password=_env("LR_SMTP_PASSWORD"),
            sender=_env("LR_EMAIL_FROM") or _env("LR_SMTP_USER"),
            to=[x.strip() for x in _env("LR_EMAIL_TO").split(",") if x.strip()],
            security=(_env("LR_SMTP_SECURITY", "starttls") or "starttls").lower(),
        )

    def configured(self) -> bool:
        return bool(self.host and self.sender and self.to)

    def build(self, msg: AlertMessage) -> EmailMessage:
        em = EmailMessage()
        em["Subject"] = msg.subject
        em["From"] = self.sender
        em["To"] = ", ".join(self.to)
        em.set_content(msg.text())
        em.add_alternative(msg.html(), subtype="html")
        return em

    def send(self, msg: AlertMessage) -> None:
        em = self.build(msg)
        ctx = ssl.create_default_context()
        if self.security == "ssl":
            server = smtplib.SMTP_SSL(self.host, self.port, timeout=TIMEOUT, context=ctx)
        else:
            server = smtplib.SMTP(self.host, self.port, timeout=TIMEOUT)
        with server:
            if self.security == "starttls":
                server.starttls(context=ctx)
            if self.user:
                server.login(self.user, self.password)
            server.send_message(em)


@dataclass
class TelegramChannel(Channel):
    token: str
    chat_id: str
    name: str = "telegram"

    @classmethod
    def from_env(cls) -> TelegramChannel:
        return cls(token=_env("LR_TELEGRAM_BOT_TOKEN"), chat_id=_env("LR_TELEGRAM_CHAT_ID"))

    def configured(self) -> bool:
        return bool(self.token and self.chat_id)

    def send(self, msg: AlertMessage) -> None:
        text = msg.text()
        # Telegram limit is 4096 chars per message
        for i in range(0, len(text), 4000):
            r = requests.post(
                f"https://api.telegram.org/bot{self.token}/sendMessage",
                json={"chat_id": self.chat_id, "text": text[i : i + 4000], "disable_web_page_preview": True},
                timeout=TIMEOUT,
            )
            if r.status_code != 200:
                raise RuntimeError(f"Telegram HTTP {r.status_code}: {r.text[:200]}")


@dataclass
class DiscordChannel(Channel):
    webhook_url: str
    name: str = "discord"

    @classmethod
    def from_env(cls) -> DiscordChannel:
        return cls(webhook_url=_env("LR_DISCORD_WEBHOOK_URL"))

    def configured(self) -> bool:
        return self.webhook_url.startswith("https://")

    def send(self, msg: AlertMessage) -> None:
        text = msg.markdown()
        # Discord limit is 2000 chars per message
        chunks, cur = [], ""
        for block in text.split("\n\n"):
            if len(cur) + len(block) + 2 > 1900 and cur:
                chunks.append(cur)
                cur = ""
            cur = f"{cur}\n\n{block}" if cur else block
        chunks.append(cur)
        for chunk in chunks:
            r = requests.post(
                self.webhook_url,
                json={"content": chunk[:2000], "username": "layoff-radar", "allowed_mentions": {"parse": []}},
                timeout=TIMEOUT,
            )
            if r.status_code not in (200, 204):
                raise RuntimeError(f"Discord HTTP {r.status_code}: {r.text[:200]}")


@dataclass
class DesktopChannel(Channel):
    enabled: bool
    name: str = "desktop"

    @classmethod
    def from_env(cls) -> DesktopChannel:
        return cls(enabled=_truthy(_env("LR_DESKTOP_NOTIFY", "false")))

    def configured(self) -> bool:
        return self.enabled

    def send(self, msg: AlertMessage) -> None:
        try:
            from plyer import notification  # type: ignore
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("Desktop notifications need: pip install plyer") from exc
        notification.notify(
            title=msg.subject[:63], message=msg.short()[:250], app_name="layoff-radar", timeout=15
        )


def all_channels() -> list[Channel]:
    return [
        EmailChannel.from_env(),
        TelegramChannel.from_env(),
        DiscordChannel.from_env(),
        DesktopChannel.from_env(),
    ]


def configured_channels() -> list[Channel]:
    return [c for c in all_channels() if c.configured()]
