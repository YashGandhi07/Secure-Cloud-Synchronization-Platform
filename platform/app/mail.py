"""Email over SMTP. Bodies are never logged. With no server configured, features that need email say so."""
import smtplib
import ssl
from email.message import EmailMessage

from .config import settings


def configured() -> bool:
    return bool(settings().smtp_host and settings().mail_from)


def send(to: str, subject: str, body: str) -> None:
    s = settings()
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = s.mail_from, to, subject
    m.set_content(body)
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as server:
        if s.smtp_tls:
            server.starttls(context=ssl.create_default_context())
        if s.smtp_user:
            server.login(s.smtp_user, s.smtp_password)
        server.send_message(m)
