"""Outbound mail: SMTP when SMTP_HOST is set, else append to an outbox file and print."""
import os
import smtplib
import time
from email.message import EmailMessage


class Mailer:
    def __init__(self, env=None, outbox=None):
        self.env = os.environ if env is None else env
        self.outbox = outbox or self.env.get("FLIGHTAGG_OUTBOX", "outbox.log")

    def send(self, to, subject, body):
        host = self.env.get("SMTP_HOST")
        if not host:
            with open(self.outbox, "a", encoding="utf-8") as f:
                f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} to={to} subject={subject}\n{body}\n")
            print(f"[mail] to={to} subject={subject}")
            return
        msg = EmailMessage()
        msg["From"] = self.env.get("SMTP_FROM", self.env.get("SMTP_USER", "flightagg@localhost"))
        msg["To"], msg["Subject"] = to, subject
        msg.set_content(body)
        port = int(self.env.get("SMTP_PORT", "587"))
        cls = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
        with cls(host, port, timeout=15) as s:
            if port != 465 and self.env.get("SMTP_USER"):
                s.starttls()
            if self.env.get("SMTP_USER"):
                s.login(self.env["SMTP_USER"], self.env.get("SMTP_PASS", ""))
            s.send_message(msg)
