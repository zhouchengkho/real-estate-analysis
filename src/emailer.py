import base64
import os
import smtplib
from email.message import EmailMessage

import requests


class EmailConfigError(Exception):
    pass


def send_email(subject, text, html_body, env=None, to=None, attachments=()):
    """Send via Resend if RESEND_API_KEY is set, else via SMTP if SMTP_HOST is set. Recipient: `to` or EMAIL_TO.

    `attachments` is a sequence of (filename, bytes, mime_subtype), e.g. ("table.html", b"...", "html"). A "png" one is an inline image instead:
    the HTML shows it with <img src="cid:FILENAME">.
    """
    env = os.environ if env is None else env
    recipient = to or env.get("EMAIL_TO")
    if not recipient:
        raise EmailConfigError("Set EMAIL_TO in .env (or pass --to)")
    if env.get("RESEND_API_KEY"):
        sender = env.get("EMAIL_FROM", "Deal Screen <onboarding@resend.dev>")
        resp = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {env['RESEND_API_KEY']}"},
            json={"from": sender, "to": [recipient], "subject": subject, "text": text, "html": html_body,
                  "attachments": [{"filename": n, "content": base64.b64encode(b).decode(), **({"content_id": n} if t == "png" else {})}
                                  for n, b, t in attachments]},
            timeout=30,
        )
        if resp.status_code >= 300:
            raise RuntimeError(f"Resend rejected the email (HTTP {resp.status_code}): {resp.text[:300]}")
        return "resend"
    if env.get("SMTP_HOST"):
        user = env.get("SMTP_USER", "")
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = subject, env.get("EMAIL_FROM", user), recipient
        msg.set_content(text)
        msg.add_alternative(html_body, subtype="html")
        for name, data, subtype in attachments:
            if subtype == "png":
                msg.get_body(("html",)).add_related(data, maintype="image", subtype="png", cid=f"<{name}>", filename=name)
        for name, data, subtype in attachments:
            if subtype != "png":
                msg.add_attachment(data, maintype="text", subtype=subtype, filename=name)
        port = int(env.get("SMTP_PORT", 587))
        if port == 465:
            server = smtplib.SMTP_SSL(env["SMTP_HOST"], port, timeout=30)
        else:
            server = smtplib.SMTP(env["SMTP_HOST"], port, timeout=30)
            server.starttls()
        with server:
            if user:
                server.login(user, env.get("SMTP_PASSWORD", ""))
            server.send_message(msg)
        return "smtp"
    raise EmailConfigError("No email provider configured: set RESEND_API_KEY, or SMTP_HOST/SMTP_USER/SMTP_PASSWORD, in .env")
