"""Seed the Key-Intelligence-Topics catalogue used by the Alert-criteria screen.

Idempotent: replaces the non-custom topics so the catalogue always mirrors this
file; user-added ("custom") topics are left untouched.

Run with:  python scripts/seed_alert_topics.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal  # noqa: E402
from app.models.feed_config import AlertTopic  # noqa: E402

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
    """Replace the non-custom topic catalogue."""
    with SessionLocal() as db:
        deleted = (
            db.query(AlertTopic)
            .filter(AlertTopic.is_custom.is_(False))
            .delete(synchronize_session=False)
        )
        pos = 0
        for section, labels in TOPICS.items():
            for label in labels:
                db.add(AlertTopic(section=section, label=label, position=pos))
                pos += 1
        db.commit()
    print(f"seed_alert_topics: removed {deleted} old, inserted {pos} topics.")


if __name__ == "__main__":
    seed()
