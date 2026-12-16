"""Gmail over IMAP (read) and SMTP (send) using an app password."""
import email
import imaplib
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr

from . import clock, config


def enabled() -> bool:
    """Email is off until a real address and app password are set ('none' or blank = off)."""
    addr = (config.PILOT_EMAIL or "").strip().lower()
    pwd = (config.PILOT_EMAIL_APP_PASSWORD or "").strip().lower()
    return "@" in addr and pwd not in ("", "none", "na", "skip")


def _body_text(msg: email.message.Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition")):
                return part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                import re
                raw = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
                return re.sub(r"<[^>]+>", " ", raw)
        return ""
    return msg.get_payload(decode=True).decode(msg.get_content_charset() or "utf-8", "replace")


def _strip_quoted(text: str) -> str:
    """Drop the quoted history below a reply so old instructions are not re-applied."""
    out = []
    for line in text.splitlines():
        if line.startswith(">") or (line.startswith("On ") and line.rstrip().endswith("wrote:")):
            break
        out.append(line)
    return "\n".join(out).strip()


def fetch_new(processed: set[str], since_date: str, key=lambda mid: mid) -> list[dict]:
    """New messages in INBOX since since_date (YYYY-MM-DD) whose Message-ID we have not handled."""
    since = clock.parse_ts(since_date + "T00:00:00Z").strftime("%d-%b-%Y")
    out = []
    with imaplib.IMAP4_SSL("imap.gmail.com", 993) as im:
        im.login(config.PILOT_EMAIL, config.PILOT_EMAIL_APP_PASSWORD)
        im.select("INBOX", readonly=True)
        # Only messages from Karthik are ever downloaded; the rest of the inbox is never read.
        typ, data = im.search(None, "SINCE", since, "FROM", f'"{config.KARTHIK_EMAIL}"')
        for num in (data[0].split() if data and data[0] else [])[-100:]:
            typ, msg_data = im.fetch(num, "(BODY.PEEK[])")
            msg = email.message_from_bytes(msg_data[0][1])
            mid = (msg.get("Message-ID") or f"no-id-{num.decode()}").strip()
            if key(mid) in processed:
                continue
            sender = parseaddr(msg.get("From", ""))[1].lower()
            if sender == (config.PILOT_EMAIL or "").lower():
                continue  # our own sent copies
            auth = " ".join(msg.get_all("Authentication-Results", []) or []).lower()
            out.append({
                "message_id": mid,
                "from": sender,
                "subject": str(email.header.make_header(email.header.decode_header(msg.get("Subject", "")))),
                "date": msg.get("Date", ""),
                "body": _strip_quoted(_body_text(msg))[:8000],
                "auth_ok": ("dkim=pass" in auth) or ("spf=pass" in auth),
                "references": msg.get("References", ""),
            })
    return out


def send(to: str, subject: str, text: str, html: str | None = None, reply_to_msg: dict | None = None) -> str:
    msg = EmailMessage()
    msg["From"] = f"Anchorline Pilot <{config.PILOT_EMAIL}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=(config.PILOT_EMAIL or "x@anchorline").split("@")[-1])
    if reply_to_msg:
        msg["In-Reply-To"] = reply_to_msg["message_id"]
        msg["References"] = (reply_to_msg.get("references", "") + " " + reply_to_msg["message_id"]).strip()
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context()) as s:
        s.login(config.PILOT_EMAIL, config.PILOT_EMAIL_APP_PASSWORD)
        s.send_message(msg)
    return msg["Message-ID"]
