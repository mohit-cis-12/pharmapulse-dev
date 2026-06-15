"""P4-F8 acceptance — per-tier freshness SLA in scheduling_health.

A tier breaches its freshness SLA (hot 2h / standard 12h / longtail 48h) when its oldest fetch is
older than the SLA, or any of its indications was never fetched. ``healthy`` is the overall AND.
Seeds throwaway tiered feeds with back-dated / missing last_fetch; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_freshness_sla.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.database import SessionLocal
from app.models.feed_filter import FeedFilterConfig
from app.models.therapy_area import TherapyArea
from app.scheduling import FRESHNESS_SLA_HOURS, scheduling_health

FAILURES: list[str] = []
_PREFIX = "ZZSLA"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    now = datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        # fresh hot (10 min ago) — within 2h SLA; stale longtail (60h ago) — past 48h SLA
        seed = {f"{_PREFIX}HOT": ("hot", now - timedelta(minutes=10)),
                f"{_PREFIX}LT": ("longtail", now - timedelta(hours=60))}
        pos = 890
        for key, (tier, last) in seed.items():
            db.add(TherapyArea(key=key, label=key, position=pos, enabled=True, activity_tier=tier))
            db.add(FeedFilterConfig(feed_key=key, last_fetch_at=last))
            pos += 1
        db.commit()

        h = scheduling_health(db, channel="publisher", now=now)
        tiers = h["tiers"]
        check("SLA thresholds present (hot 2h / standard 12h / longtail 48h)",
              FRESHNESS_SLA_HOURS == {"hot": 2, "standard": 12, "longtail": 48}, str(FRESHNESS_SLA_HOURS))
        check("fresh hot tier is within SLA (no breach)",
              tiers["hot"]["sla_breach"] is False and tiers["hot"]["sla_hours"] == 2, str(tiers.get("hot")))
        check("stale longtail tier breaches its 48h SLA",
              tiers["longtail"]["sla_breach"] is True, str(tiers.get("longtail")))
        check("overall healthy is False when any tier breaches", h["healthy"] is False, str(h["healthy"]))

        # a never-fetched indication breaches regardless of recency
        db.add(TherapyArea(key=f"{_PREFIX}NEW", label="new", position=895, enabled=True, activity_tier="hot"))
        db.add(FeedFilterConfig(feed_key=f"{_PREFIX}NEW", last_fetch_at=None))
        db.commit()
        h2 = scheduling_health(db, channel="publisher", now=now)
        check("a never-fetched indication breaches its tier's SLA",
              h2["tiers"]["hot"]["sla_breach"] is True, str(h2["tiers"].get("hot")))
    finally:
        db.execute(text("DELETE FROM feed_filter_configs WHERE feed_key LIKE :p"), {"p": f"{_PREFIX}%"})
        db.execute(text("DELETE FROM therapy_areas WHERE key LIKE :p"), {"p": f"{_PREFIX}%"})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — freshness SLA: per-tier breach on stale/never-fetched, overall healthy AND "
          "(P4-F8)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
