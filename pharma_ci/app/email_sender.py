"""Outbound email — SMTP transport for alerts and newsletters.

One ``send_email()`` entry point. Transport is SMTP (Gmail by default); the
function is provider-agnostic so SES / SendGrid can replace it later without
touching callers.

DEGRADES GRACEFULLY. When SMTP is not configured, ``send_email`` returns
``(False, reason)`` instead of raising — callers (e.g. the review-approve
endpoint) treat that as "approved but not emailed" rather than a hard error.
"""
from __future__ import annotations

import html as _html
import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.config import settings

logger = logging.getLogger(__name__)


def smtp_configured() -> bool:
    """True only when enough SMTP settings are present to attempt a send."""
    return bool(
        settings.smtp_host
        and settings.smtp_user
        and settings.smtp_password
    )


def _from_address() -> str:
    """The From header — explicit SMTP_FROM, else the SMTP login user."""
    return (settings.smtp_from or settings.smtp_user or "").strip()


def _load_suppressed() -> set[str]:
    """Lower-cased set of suppressed emails (bounces/unsubscribes). Never raises."""
    try:
        from sqlalchemy import select

        from app.database import SessionLocal
        from app.models.email_suppression import EmailSuppression

        with SessionLocal() as db:
            return {
                e.lower()
                for (e,) in db.execute(select(EmailSuppression.email)).all()
                if e
            }
    except Exception as exc:  # noqa: BLE001
        logger.warning("could not load suppression list: %s", exc)
        return set()


# One email attachment: (filename, raw bytes, MIME type e.g.
# "application/vnd.openxmlformats-officedocument.wordprocessingml.document").
Attachment = tuple[str, bytes, str]


def send_email(
    subject: str,
    html_body: str,
    text_body: str,
    to_addrs: list[str],
    bcc_addrs: list[str] | None = None,
    attachments: list[Attachment] | None = None,
) -> tuple[bool, str | None]:
    """Send one multipart (text + HTML) email over SMTP.

    Returns ``(ok, error)``. ``bcc_addrs`` are added to the SMTP envelope only
    — never to a header — so hidden recipients stay hidden. ``attachments``
    (e.g. a branded ``.docx``) are added as file parts. Returns
    ``(False, reason)`` (never raises) so a delivery failure can't break the
    request that triggered it.
    """
    if not smtp_configured():
        return False, "SMTP not configured (set SMTP_* in .env)"

    to_addrs = [a.strip() for a in (to_addrs or []) if a and a.strip()]
    bcc_addrs = [a.strip() for a in (bcc_addrs or []) if a and a.strip()]

    # Deliverability: never send to a suppressed (bounced/unsubscribed) address.
    suppressed = _load_suppressed()
    if suppressed:
        to_addrs = [a for a in to_addrs if a.lower() not in suppressed]
        bcc_addrs = [a for a in bcc_addrs if a.lower() not in suppressed]
    if not to_addrs and not bcc_addrs:
        return False, "no recipients (all suppressed?)"

    sender = _from_address()
    msg = EmailMessage()
    msg["Subject"] = subject or "(no subject)"
    msg["From"] = sender
    # One-click unsubscribe (RFC 8058) for single-recipient sends — modern
    # clients render an Unsubscribe button straight from these headers.
    if len(to_addrs) == 1 and not bcc_addrs:
        try:
            from app.security import create_unsubscribe_token

            base = (settings.web_origins.split(",")[0].strip()
                    if settings.web_origins else "").rstrip("/")
            token = create_unsubscribe_token(to_addrs[0])
            msg["List-Unsubscribe"] = f"<{base}/unsubscribe?token={token}>"
            msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        except Exception:  # noqa: BLE001
            pass
    # If every recipient is hidden (BCC), there is no visible To — fall back
    # to the sender so the message still has a To header.
    msg["To"] = ", ".join(to_addrs) if to_addrs else sender
    msg.set_content(text_body or " ")
    msg.add_alternative(html_body or text_body or " ", subtype="html")

    for filename, data, content_type in (attachments or []):
        maintype, _, subtype = (content_type or "application/octet-stream").partition("/")
        msg.add_attachment(
            data, maintype=maintype or "application",
            subtype=subtype or "octet-stream", filename=filename,
        )

    envelope = to_addrs + bcc_addrs
    try:
        ctx = ssl.create_default_context()
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
            server.starttls(context=ctx)
            server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg, from_addr=sender, to_addrs=envelope)
        logger.info(
            "send_email OK — subject=%r to=%d bcc=%d", subject, len(to_addrs), len(bcc_addrs)
        )
        return True, None
    except Exception as exc:  # noqa: BLE001
        logger.warning("send_email failed: %s", exc)
        return False, str(exc)


# --------------------------------------------------------------------------
# HTML rendering — plain Python, no template engine (MVP volume; MJML/Jinja2
# would be over-engineering here).
# --------------------------------------------------------------------------
def text_to_html(text: str) -> str:
    """Turn plain text into simple HTML — escape, blank lines → paragraphs.

    Lines that start with a bullet marker become list-like rows.
    """
    if not text:
        return ""
    blocks = []
    for para in text.replace("\r\n", "\n").split("\n\n"):
        para = para.strip()
        if not para:
            continue
        lines = [_html.escape(ln.strip()) for ln in para.split("\n") if ln.strip()]
        blocks.append(
            '<p style="margin:0 0 14px;line-height:1.55;color:#334155">'
            + "<br>".join(lines)
            + "</p>"
        )
    return "".join(blocks)


def wrap_html(heading: str, inner_html: str) -> str:
    """Wrap rendered content in a minimal, email-client-safe HTML shell."""
    safe_heading = _html.escape(heading or "CI Scientists")
    return f"""\
<!DOCTYPE html>
<html>
<body style="margin:0;padding:0;background:#f1f5f9;">
  <div style="max-width:640px;margin:0 auto;padding:24px;font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;">
    <div style="background:#0f766e;color:#ffffff;padding:14px 20px;border-radius:10px 10px 0 0;font-weight:700;font-size:13px;letter-spacing:.04em;text-transform:uppercase;">
      CI Scientists
    </div>
    <div style="background:#ffffff;padding:22px 20px;border:1px solid #e2e8f0;border-top:none;border-radius:0 0 10px 10px;">
      <h1 style="margin:0 0 16px;font-size:18px;color:#0f172a;line-height:1.35;">{safe_heading}</h1>
      {inner_html}
    </div>
    <p style="margin:14px 4px 0;font-size:11px;color:#94a3b8;">
      Sent by CI Scientists — competitive intelligence monitoring.
    </p>
  </div>
</body>
</html>"""
