"""Outgoing email. Development prints the message; a real sender (SMTP or a provider) comes later."""

import logging

log = logging.getLogger("hoccung.mail")


async def send_magic_link(email: str, link: str) -> None:
    log.warning("Magic link for %s: %s", email, link)
