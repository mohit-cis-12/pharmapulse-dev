"""Seed a conservative STARTING SET of ticked [topic x band] cells, per enabled feed.

Without at least one ticked cell a feed raises no alerts at all — that is the deliberate rule
("no tick, no alert"), and it means a freshly migrated platform is silent until somebody opens the
Alert-criteria screen. This script exists so the feature is usable on day one rather than looking
broken.

Two constraints it holds to, because this is an analyst's judgement and not ours:

* **It never overwrites.** A feed that already has ANY band-keyed cell is skipped entirely. The
  defaults are a starting point for an empty matrix, not an opinion that outranks the analyst.
  (Re-running after an analyst has un-ticked something must not put it back.)
* **It only ticks HIGH.** The high-signal end of the catalogue — approvals, rejections, Phase 3
  results, safety, deals — at the band an analyst reserves for assets they actually watchlisted.
  Medium and Low are left empty on purpose: those columns are where alert volume explodes, and
  choosing to widen is a decision the analyst should make while looking at their own feed.

NOT in the init chain, deliberately. The client ticks their own workbook and
``import_alert_criteria_from_xlsx.py`` reads it back, so seeding our guesses would both
pre-empt that decision and — because this script SKIPS any feed that already has ticks —
silently win over the imported file if it ran first. Run it by hand only when you want a
starting point on a feed nobody has configured.

Run with:  python scripts/seed_alert_criteria_defaults.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.indications import get_enabled_keys  # noqa: E402
from app.models.feed_config import AlertTopic, FeedAlertCriterion  # noqa: E402

#: Ticked at HIGH for every feed. Chosen as the developments a CI function would want to be told
#: about the same day, for an asset it is already tracking.
DEFAULT_HIGH_TOPICS = [
    # Regulatory — the loudest, and the least ambiguous to recognise.
    "Regulatory approval in the US",
    "Regulatory approval in Europe (EU)",
    "Complete Response Letter or rejection",
    "Label change or safety communication",
    "Advisory committee outcome",
    "Regulatory designation (Breakthrough / Fast Track / Orphan)",
    # Clinical results that move a competitive picture.
    "Trial results for high-priority trials",
    "Phase 3 trial results",
    "Safety and tolerability results",
    # Corporate moves against a tracked asset.
    "Deals and collaborations",
]


def run() -> None:
    seeded_feeds: list[str] = []
    skipped: list[str] = []
    with SessionLocal() as db:
        label_to_id = dict(db.execute(select(AlertTopic.label, AlertTopic.id)).all())
        missing = [t for t in DEFAULT_HIGH_TOPICS if t not in label_to_id]
        if missing:
            # Loud, not silent: a renamed topic must not quietly seed fewer cells than intended.
            print("seed_alert_criteria_defaults: WARNING — these topic labels are not in the "
                  "catalogue and will be skipped:")
            for m in missing:
                print(f"    - {m!r}")

        for feed_key in get_enabled_keys(db):
            existing = db.execute(
                select(FeedAlertCriterion.id).where(
                    FeedAlertCriterion.feed_key == feed_key,
                    FeedAlertCriterion.band.isnot(None),
                ).limit(1)
            ).first()
            if existing is not None:
                skipped.append(feed_key)
                continue
            for label in DEFAULT_HIGH_TOPICS:
                topic_id = label_to_id.get(label)
                if topic_id is None:
                    continue
                db.add(FeedAlertCriterion(feed_key=feed_key, topic_id=topic_id, band="high"))
            seeded_feeds.append(feed_key)
        db.commit()

    n = len([t for t in DEFAULT_HIGH_TOPICS if t])
    print(
        f"seed_alert_criteria_defaults: seeded {len(seeded_feeds)} feed(s) "
        f"with up to {n} HIGH cells each"
        + (f" ({', '.join(seeded_feeds)})" if seeded_feeds else "")
    )
    if skipped:
        print(f"  skipped {len(skipped)} feed(s) that already have ticked cells: "
              f"{', '.join(skipped)} — analyst choices are never overwritten.")


if __name__ == "__main__":
    run()
