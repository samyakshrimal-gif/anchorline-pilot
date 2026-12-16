"""Gmail over SMTP (send) and IMAP (read), using an app password."""
import email
import imaplib
import re
import smtplib
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import parseaddr, make_msgid, formatdate

from .config import GMAIL_ADDRESS, GMAIL_APP_PASSWORD


def configured():
    return bool(GMAIL_ADDRESS and GMAIL_APP_PASSWORD)


def send(to, subject, text, html=None, in_reply_to=None, references=None):
    msg = EmailMessage()
    msg["From"] = f"Anchorline Pilot <{GMAIL_ADDRESS}>"
    msg["To"] = ", ".join(to) if isinstance(to, (list, tuple)) else to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=GMAIL_ADDRESS.split("@")[-1] or "anchorline")
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = references or in_reply_to
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
        s.send_message(msg)
    return msg["Message-ID"]


def _dec(v):
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:
        return v or ""


def _body(msg):
    if msg.is_multipart():
        plain, html = None, None
        for part in msg.walk():
            if part.get_content_maintype() == "multipart" or part.get("Content-Disposition", "").startswith("attachment"):
                continue
            ct = part.get_content_type()
            try:
                payload = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
            except Exception:
                continue
            if ct == "text/plain" and plain is None:
                plain = payload
            elif ct == "text/html" and html is None:
                html = payload
        text = plain or re.sub(r"<[^>]+>", " ", html or "")
    else:
        try:
            text = msg.get_payload(decode=True).decode(msg.get_content_charset() or "utf-8", "replace")
        except Exception:
            text = str(msg.get_payload())
        if msg.get_content_type() == "text/html":
            text = re.sub(r"<[^>]+>", " ", text)
    # drop quoted replies so we act on what is new in this message
    lines = []
    for line in text.splitlines():
        if re.match(r"^On .+wrote:$", line.strip()) or line.strip().startswith("-----Original Message"):
            break
        if not line.startswith(">"):
            lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()[:6000]


def auth_verdict(msg, sender_domain):
    """Did Gmail verify the sender? Uses Gmail's own Authentication-Results header.

    Mail between two users of the same Google Workspace domain never passes
    through the public MX, so Google adds no Authentication-Results header to it.
    Mail from outside always gets one. So a same-domain message with no such
    header is internal and treated as verified; a spoof from outside cannot
    arrive without the header."""
    headers = msg.get_all("Authentication-Results") or []
    own = GMAIL_ADDRESS.split("@")[-1].lower()
    if not headers and sender_domain == own and own != "gmail.com":
        return {"spf": "internal", "dkim": "internal", "dmarc": "internal", "verified": True}
    ar = " ".join(headers).lower()
    res = {k: (re.search(rf"{k}=(\w+)", ar).group(1) if re.search(rf"{k}=(\w+)", ar) else "none")
           for k in ("spf", "dkim", "dmarc")}
    res["verified"] = any(res[k] == "pass" for k in ("dmarc", "dkim", "spf")) and \
        (sender_domain in ar or res["dmarc"] == "pass")
    return res


def fetch_since(since_date_imap, known_ids):
    """since_date_imap like '14-Dec-2026'. Returns new messages not in known_ids."""
    out = []
    with imaplib.IMAP4_SSL("imap.gmail.com", 993) as M:
        M.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
        M.select("INBOX")
        typ, data = M.search(None, f'(SINCE "{since_date_imap}")')
        for num in (data[0].split() if data and data[0] else []):
            typ, msg_data = M.fetch(num, "(BODY.PEEK[])")
            if typ != "OK" or not msg_data or not msg_data[0]:
                continue
            msg = email.message_from_bytes(msg_data[0][1])
            mid = (msg.get("Message-ID") or f"no-id-{num.decode()}").strip()
            if mid in known_ids:
                continue
            name, addr = parseaddr(msg.get("From", ""))
            addr = addr.lower()
            if addr == GMAIL_ADDRESS.lower():
                continue   # our own sent copies
            out.append({
                "message_id": mid,
                "from": addr, "from_name": _dec(name),
                "subject": _dec(msg.get("Subject")),
                "date": msg.get("Date"),
                "references": msg.get("References"),
                "body": _body(msg),
                "auth": auth_verdict(msg, addr.split("@")[-1]),
                "bulk": bool(msg.get("List-Unsubscribe") or msg.get("List-Id")
                             or (msg.get("Precedence") or "").lower() in ("bulk", "list", "junk")),
            })
    return out
