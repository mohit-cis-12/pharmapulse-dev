"""Seed the Key-Intelligence-Topics catalogue used by the Alert-criteria screen.

Idempotent: replaces the non-custom topics so the catalogue always mirrors this
file; user-added ("custom") topics are left untouched.

Run with:  python scripts/seed_alert_topics.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal  # noqa: E402
from app.models.feed_config import AlertTopic  # noqa: E402


def _slugify(label: str) -> str:
    """A stable, readable slug from a topic label (lowercase, non-alnum → hyphen, ≤64)."""
    s = re.sub(r"[^a-z0-9]+", "-", (label or "").lower()).strip("-")
    return (s[:64].rstrip("-")) or "topic"


def _unique(slug: str, taken: set[str]) -> str:
    """``slug`` unless already taken, then ``slug-2`` / ``slug-3`` … Records the winner in ``taken``."""
    out, n = slug, 2
    while out in taken:
        out, n = f"{slug[:60]}-{n}", n + 1
    taken.add(out)
    return out

# section -> ordered list of topic labels
TOPICS: dict[str, list[str]] = {
    "Commercial": [
        "Reimbursement or patient access in the US",
        "Reimbursement or patient access in Europe (EU)",
        "Reimbursement or patient access in other markets",
        "Sales performance update",
        "New KOL / analyst opinion reports",
        "Change in drug positioning and messaging from key competitors",
        "Marketing and disease-awareness campaigns from key competitors",
        "Marketing and disease-awareness campaigns from any company",
        "New co-marketing activities",
        "Field force changes",
        "Update on corporate structure",
        "Deals and collaborations",
    ],
    "Clinical Development": [
        "Trial update for high-priority trials",
        "Phase 4, observational and real-world evidence trial updates",
        "Phase 3 trial major update",
        "Trial management and other updates for Phase 3 trials",
        "Phase 2 trial major update",
        "Phase 1 trial major update",
        "Trial update - biosimilars / generic",
        "Phase 4 trial initiation",
        "Phase 3 trial initiation",
        "Phase 2 trial initiation",
        "Phase 1 trial initiation",
        "Phase 3 trial initiation - in any indication",
        "Phase 2 trial initiation - in any indication",
        "Head-to-head study update for scoped indication",
        "Trial with new formulation / device",
    ],
    "Clinical Results": [
        "Trial results for high-priority trials",
        "Phase 3 trial results",
        "Phase 2 trial results",
        "Phase 1 trial results",
        "Safety and tolerability results",
        "Real-world evidence results",
    ],
    "Regulatory": [
        "Regulatory approval in the US",
        "Regulatory approval in Europe (EU)",
        "Regulatory designation (Breakthrough / Fast Track / Orphan)",
        "Complete Response Letter or rejection",
        "Label change or safety communication",
        "Advisory committee outcome",
    ],
    "Manufacturing": [
        "Manufacturing compliance",
        "Supply chain updates",
        "Manufacturing updates",
    ],
    "Devices, Diagnostics and Biomarkers": [
        "Medical devices for key products in scoped indication",
        "Companion diagnostics and testing guidelines in scoped indication",
        "Policy and guidelines in scoped indication",
        "Biomarkers for key products in scoped indication",
        "Diagnostics for key products in scoped indication",
    ],
}


def seed() -> None:
    """Replace the non-custom topic catalogue (pinning a stable slug per topic) and backfill any
    slug-NULL topic (e.g. user-added customs)."""
    with SessionLocal() as db:
        deleted = (
            db.query(AlertTopic)
            .filter(AlertTopic.is_custom.is_(False))
            .delete(synchronize_session=False)
        )
        # slug is the stable merge key for alert_criteria cells (topic_slug, group_no); it must be
        # unique across the whole catalogue, so the taken-set spans every existing custom slug too.
        taken: set[str] = {
            s for (s,) in db.query(AlertTopic.slug).filter(AlertTopic.slug.isnot(None)).all()
        }
        pos = 0
        for section, labels in TOPICS.items():
            for label in labels:
                db.add(AlertTopic(section=section, label=label, position=pos,
                                  slug=_unique(_slugify(label), taken)))
                pos += 1
        db.commit()
        pinned = _backfill_topic_slugs(db)
    print(f"seed_alert_topics: removed {deleted} old, inserted {pos} topics, "
          f"pinned {pinned} residual slug(s).")


def _backfill_topic_slugs(db) -> int:
    """Give any slug-NULL topic (e.g. a user-added custom topic) a unique slug. Idempotent — a slug
    is frozen once assigned."""
    taken = {s for (s,) in db.query(AlertTopic.slug).filter(AlertTopic.slug.isnot(None)).all()}
    updated = 0
    for topic in db.query(AlertTopic).filter(AlertTopic.slug.is_(None)).order_by(
            AlertTopic.position.asc(), AlertTopic.id.asc()).all():
        topic.slug = _unique(_slugify(topic.label), taken)
        updated += 1
    db.commit()
    return updated


if __name__ == "__main__":
    seed()
