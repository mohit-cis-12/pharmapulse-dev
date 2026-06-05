"""Outbound Slack — posts approved alerts to an Incoming Webhook.

One ``send_slack()`` entry point, mirroring ``app.email_sender``. Transport is a
Slack Incoming Webhook (a single HTTPS POST), so there is no SDK dependency and
no OAuth — the user pastes a webhook URL into ``SLACK_WEBHOOK_URL``.

DEGRADES GRACEFULLY. When no webhook is configured (or the POST fails),
``send_slack`` returns ``(False, reason)`` instead of raising, so a Slack
problem can't break the approval that triggered it.
"""
from __future__ import annotations

import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

_TIMEOUT = 12.0


def slack_configured() -> bool:
    """True when a plausibly-real Slack Incoming Webhook URL is set."""
    url = (settings.slack_webhook_url or "").strip()
    return url.startswith("https://hooks.slack.com/")


def send_slack(
    subject: str,
    summary: str,
    *,
    url: str | None = None,
    priority: str | None = None,
) -> tuple[bool, str | None]:
    """Post one alert to Slack as a Block-Kit message. Returns ``(ok, error)``.

    Never raises. ``url`` (the source article link) and ``priority`` are shown
    when provided.
    """
    if not slack_configured():
        return False, "Slack not configured (set SLACK_WEBHOOK_URL)"

    header = subject or "CI Scientists Alert"
    context_bits = []
    if priority:
        context_bits.append(f"*Priority:* {priority.upper()}")
    if url:
        context_bits.append(f"<{url}|Open source>")

    blocks: list[dict] = [
        {"type": "header", "text": {"type": "plain_text", "text": header[:150]}},
    ]
    if summary:
        blocks.append(
            {"type": "section", "text": {"type": "mrkdwn", "text": summary[:2900]}}
        )
    if context_bits:
        blocks.append(
            {"type": "context", "elements": [
                {"type": "mrkdwn", "text": "  ·  ".join(context_bits)}
            ]}
        )

    payload = {"text": header[:200], "blocks": blocks}
    try:
        resp = httpx.post(
            settings.slack_webhook_url.strip(), json=payload, timeout=_TIMEOUT
        )
        if resp.status_code == 200 and resp.text.strip().lower() == "ok":
            logger.info("send_slack OK — subject=%r", subject)
            return True, None
        return False, f"Slack returned {resp.status_code}: {resp.text[:200]}"
    except Exception as exc:  # noqa: BLE001
        logger.warning("send_slack failed: %s", exc)
        return False, str(exc)
