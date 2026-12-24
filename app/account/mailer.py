"""Outgoing email over SMTP (any provider: Brevo, Gmail with an app password, the home server's own).
Without HOCCUNG_SMTP_HOST (development, tests) the message is only logged; `sent` keeps the last
messages in tests."""

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from app.config import get_settings

log = logging.getLogger("hoccung.mail")
sent: list[EmailMessage] = []


def _send(msg: EmailMessage) -> None:
    s = get_settings()
    if s.smtp_port == 465:
        with smtplib.SMTP_SSL(
            s.smtp_host, s.smtp_port, context=ssl.create_default_context(), timeout=30
        ) as c:
            if s.smtp_user:
                c.login(s.smtp_user, s.smtp_password or "")
            c.send_message(msg)
        return
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30) as c:
        c.starttls(context=ssl.create_default_context())
        if s.smtp_user:
            c.login(s.smtp_user, s.smtp_password or "")
        c.send_message(msg)


async def send(
    to: str, subject: str, text: str, html: str | None = None, headers: dict | None = None
) -> bool:
    """True when handed to the SMTP server (or logged without one)."""
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = formataddr((s.mail_from_name, s.mail_from))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=s.mail_from.split("@")[-1])
    for k, v in (headers or {}).items():
        msg[k] = v
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    if not s.smtp_host:
        sent.append(msg)
        del sent[:-20]
        log.warning("Mail to %s (no SMTP set): %s", to, subject)
        return True
    try:
        await asyncio.to_thread(_send, msg)
    except (OSError, smtplib.SMTPException):
        log.exception("Mail to %s failed", to)
        return False
    return True


async def send_magic_link(email: str, link: str) -> None:
    s = get_settings()
    if not s.smtp_host:
        log.warning("Magic link for %s: %s", email, link)
        return
    await send(
        email,
        "Đăng nhập Học cùng",
        f"Bấm vào liên kết này để đăng nhập (dùng được {s.magic_link_minutes} phút):\n{link}\n\n"
        "Nếu bạn không yêu cầu đăng nhập, hãy bỏ qua email này.",
    )
