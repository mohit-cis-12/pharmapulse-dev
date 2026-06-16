"""Slice 3.2 (P039-S001/S012 + P043) — create the alert-rule tables (idempotent).

Creates ``alert_rules`` + ``alert_digest_items`` with checkfirst, relaxes
``alerts.article_id`` to nullable (rule-fired alerts — monitor hits, catalyst
slips, trial changes without a rendered feed article — have no article; the
review/delivery code already guards the None case), and seeds the two SYSTEM
default rules (owner NULL) that encode the platform's locked posture:

* "Material trial changes" — trial_change, materiality >= 50, daily digest.
* "Terminal trial events"  — trial_change, terminal halts only, immediate.

Safe to re-run in the init chain or by hand.

Run with:  python scripts/create_alert_rule_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, text  # noqa: E402

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.models.alert_rules import AlertDigestItem, AlertRule  # noqa: E402

_SYSTEM_RULES = [
    {
        "name": "Material trial changes",
        "source": "trial_change",
        "conditions": {"min_materiality": 50},
        "urgency": "digest",
    },
    {
        "name": "Terminal trial events",
        "source": "trial_change",
        "conditions": {"terminal_only": True},
        "urgency": "immediate",
    },
]


def create() -> None:
    Base.metadata.create_all(
        bind=engine,
        tables=[AlertRule.__table__, AlertDigestItem.__table__],
        checkfirst=True,
    )

    # Rule-fired alerts (and review actions on them) have no source article —
    # DROP NOT NULL is idempotent.
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE alerts ALTER COLUMN article_id DROP NOT NULL"))
        conn.execute(
            text("ALTER TABLE review_actions ALTER COLUMN article_id DROP NOT NULL")
        )

    seeded = 0
    with SessionLocal() as db:
        for spec in _SYSTEM_RULES:
            exists = db.execute(
                select(AlertRule.id).where(
                    AlertRule.name == spec["name"],
                    AlertRule.owner_user_id.is_(None),
                )
            ).first()
            if exists is not None:
                continue
            db.add(AlertRule(owner_user_id=None, enabled=True, **spec))
            seeded += 1
        db.commit()

    print(
        "create_alert_rule_tables: alert_rules, alert_digest_items ready; "
        f"alerts.article_id nullable; seeded {seeded} system rule(s)."
    )


if __name__ == "__main__":
    create()
