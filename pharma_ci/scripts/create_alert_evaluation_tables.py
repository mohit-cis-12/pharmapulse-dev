"""Alert provenance columns + the alert_evaluations table.

Two things the post-landing alert pass cannot ship without:

* **Provenance on ``alerts``.** The feed's red chip was a bare
  ``EXISTS(alerts WHERE article_id = …)`` — no status, no type, no feed. So a rejected alert lit
  the chip forever, a daily digest anchored to an arbitrary article lit an unrelated card, and a
  workflow fan-out was indistinguishable from a checkbox match. "Show only the alerts my ticks
  produced" was not expressible as a WHERE clause. ``origin`` / ``feed_key`` make it one.

* **``alert_evaluations``.** The at-most-once guard used to be a read-then-write EXISTS with no
  unique index behind it; it worked only because it shared a transaction with the uniquely
  constrained ``article_ai_analysis`` INSERT. Moving the decision into its own Celery task
  destroys that accidental mutex, and the worker runs ``task_acks_late`` with retries, so
  redelivery is routine. UNIQUE (article_id, feed_key) is the real guard — and doubles as the
  "already evaluated" marker (there is no landed_at, and Article.updated_at is taken: the
  stranded sweep stamps it as a dispatch claim) and as the audit trail for a `no` verdict.

The constraint is deliberately NOT put on ``alerts`` directly: ``workflows_runtime`` writes N
alerts for one article on purpose, and a unique index there would break it.

ALTER-in-place with IF NOT EXISTS guards — idempotent, safe on every ``docker compose up``.

Run with:  python scripts/create_alert_evaluation_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    # ── provenance on alerts ────────────────────────────────────────────────
    "ALTER TABLE alerts ADD COLUMN IF NOT EXISTS origin VARCHAR(16)",
    "ALTER TABLE alerts ADD COLUMN IF NOT EXISTS feed_key VARCHAR(32)",
    "ALTER TABLE alerts ADD COLUMN IF NOT EXISTS matched_topics TEXT[]",
    "ALTER TABLE alerts ADD COLUMN IF NOT EXISTS match_reasoning TEXT",
    "ALTER TABLE alerts ADD COLUMN IF NOT EXISTS body_available BOOLEAN",
    "CREATE INDEX IF NOT EXISTS ix_alerts_origin ON alerts (origin)",
    "CREATE INDEX IF NOT EXISTS ix_alerts_feed_key ON alerts (feed_key)",
    # The chip predicate is (origin, feed_key, status) — index it as one.
    "CREATE INDEX IF NOT EXISTS ix_alerts_chip ON alerts (article_id, origin, feed_key)",
    # ── the evaluation ledger ───────────────────────────────────────────────
    """
    CREATE TABLE IF NOT EXISTS alert_evaluations (
        id              UUID PRIMARY KEY,
        article_id      UUID        NOT NULL,
        feed_key        VARCHAR(32) NOT NULL,
        fired           BOOLEAN     NOT NULL DEFAULT FALSE,
        matched_topics  TEXT[],
        reasoning       TEXT,
        band            VARCHAR(8),
        body_available  BOOLEAN,
        alert_id        UUID,
        evaluated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_alert_evaluation "
    "ON alert_evaluations (article_id, feed_key)",
    "CREATE INDEX IF NOT EXISTS ix_alert_evaluations_article "
    "ON alert_evaluations (article_id)",
    "CREATE INDEX IF NOT EXISTS ix_alert_evaluations_feed "
    "ON alert_evaluations (feed_key, evaluated_at DESC)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
        # Existing rows predate provenance. Leave origin NULL rather than guessing: the chip
        # predicate requires origin='criteria', so a NULL row simply stops lighting the feed —
        # which is the correct outcome for every alert raised under the old, unscoped rule.
        legacy = conn.execute(text(
            "SELECT count(*) FROM alerts WHERE origin IS NULL"
        )).scalar_one()
    print(f"create_alert_evaluation_tables: applied {len(_STATEMENTS)} statements.")
    if legacy:
        print(
            f"  NOTE: {legacy} pre-existing alert(s) have origin NULL and will no longer light "
            "the feed chip.\n  That is intended — they were raised by the old unscoped gate "
            "(and some by digests\n  anchored to an arbitrary article). They remain in the "
            "review queue, untouched."
        )


if __name__ == "__main__":
    apply()
