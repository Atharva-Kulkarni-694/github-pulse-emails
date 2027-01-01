"""Sends mail by SMTP. Without SMTP settings, mail is saved as .eml files instead."""
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from pathlib import Path
from uuid import uuid4


class MailError(Exception):
    pass


def is_live(config) -> bool:
    return bool(config["SMTP_HOST"])


def compose(config, to: str, subject: str, text: str, html: str, unsubscribe: str) -> EmailMessage:
    m = EmailMessage()
    m["From"] = config["MAIL_FROM"]
    m["To"] = to
    m["Subject"] = subject
    m["Date"] = formatdate(localtime=False)
    m["Message-ID"] = make_msgid(domain=parseaddr(config["MAIL_FROM"])[1].rpartition("@")[2] or "localhost")
    m["Auto-Submitted"] = "auto-generated"
    m["List-Unsubscribe"] = f"<{unsubscribe}>"
    if unsubscribe.startswith("https://"):
        m["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"  # RFC 8058: the button in Gmail
    m.set_content(text)
    m.add_alternative(html, subtype="html")
    return m


def send(config, message: EmailMessage) -> None:
    if not is_live(config):
        box = Path(config["OUTBOX"])
        box.mkdir(parents=True, exist_ok=True)
        (box / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:6]}.eml").write_bytes(message.as_bytes())
        return
    host, port = config["SMTP_HOST"], config["SMTP_PORT"]
    try:
        safe = ssl.create_default_context()
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=20, context=safe)
        else:
            server = smtplib.SMTP(host, port, timeout=20)
        with server:
            if port != 465:
                server.ehlo()
                if server.has_extn("starttls"):
                    server.starttls(context=safe)
                elif config["SMTP_USER"]:
                    raise MailError("The mail server does not offer a secure connection, so the password was not sent")
            if config["SMTP_USER"]:
                server.login(config["SMTP_USER"], config["SMTP_PASSWORD"])
            server.send_message(message)
    except (smtplib.SMTPException, OSError) as e:
        raise MailError(f"The mail server did not accept the message ({type(e).__name__})") from e
