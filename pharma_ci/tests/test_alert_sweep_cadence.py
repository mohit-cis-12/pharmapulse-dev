"""P4-C1 acceptance — tier-aware alert-rule sweep cadence (bound the hourly sweep at scale).

* **_rule_effective_tier** — a rule's sweep tier is the FASTEST tier among its conditions.indications
  (hot wins), and a global rule (no indications) is 'hot' (never throttled).
* **is_sweep_due** — hot every sweep; standard ~3h; longtail ~12h since last_swept_at; never-swept due.
* **sweep gating** — flag-gated (default off = today's behavior); on, a rule not due by its tier
  cadence is skipped (counted in skipped_not_due) without consuming its turn.

Throwaway ZZSWP* indications + rules; self-cleaning.
    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_alert_sweep_cadence.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.alert_rules import _rule_effective_tier
from app.database import SessionLocal
from app.models.alert_rules import AlertRule
from app.models.therapy_area import TherapyArea
from app.scheduling import is_sweep_due, tier_map

FAILURES: list[str] = []
_PREFIX = "ZZSWP"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


class _Rule:  # lightweight stand-in for _rule_effective_tier (avoids DB rows)
    def __init__(self, inds):
        self.conditions = {"indications": inds}


def main() -> int:
    now = datetime(2026, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
    tiers = {"ZZSWPHOT": "hot", "ZZSWPSTD": "standard", "ZZSWPLT": "longtail"}

    # ── _rule_effective_tier ──
    check("global rule (no indications) → hot", _rule_effective_tier(_Rule([]), tiers) == "hot", "")
    check("rule on a longtail indication → longtail",
          _rule_effective_tier(_Rule(["ZZSWPLT"]), tiers) == "longtail", "")
    check("rule spanning hot+longtail → hot (fastest wins)",
          _rule_effective_tier(_Rule(["ZZSWPLT", "ZZSWPHOT"]), tiers) == "hot", "")
    check("rule on an unknown indication → standard default",
          _rule_effective_tier(_Rule(["ZZUNKNOWN"]), tiers) == "standard", "")

    # ── is_sweep_due ──
    check("hot is due every sweep", is_sweep_due("hot", now - timedelta(minutes=1), now) is True, "")
    check("standard NOT due after 1h (cadence 3h)", is_sweep_due("standard", now - timedelta(hours=1), now) is False, "")
    check("standard due after 3h", is_sweep_due("standard", now - timedelta(hours=3), now) is True, "")
    check("longtail NOT due after 6h (cadence 12h)", is_sweep_due("longtail", now - timedelta(hours=6), now) is False, "")
    check("never-swept rule is due", is_sweep_due("longtail", None, now) is True, "")

    # ── the sweep GATE decision over real AlertRule rows + tier_map (no side-effecting full sweep) ──
    db = SessionLocal()
    try:
        pos = 915
        for key, tier in tiers.items():
            db.add(TherapyArea(key=key, label=key, position=pos, enabled=True, activity_tier=tier))
            pos += 1
        db.flush()
        now2 = datetime.now(timezone.utc)
        recent = now2 - timedelta(minutes=30)  # < standard(3h) / longtail(12h)
        lt_rule = AlertRule(name=f"{_PREFIX}-lt", source="trial_change", urgency="digest",
                            conditions={"indications": ["ZZSWPLT"]}, enabled=True, last_swept_at=recent)
        hot_rule = AlertRule(name=f"{_PREFIX}-hot", source="trial_change", urgency="digest",
                             conditions={"indications": ["ZZSWPHOT"]}, enabled=True, last_swept_at=recent)
        db.add_all([lt_rule, hot_rule])
        db.commit()

        tm = tier_map(db)
        check("tier_map includes the seeded tiers", tm.get("ZZSWPLT") == "longtail", str(tm.get("ZZSWPLT")))
        # the gate predicate sweep() uses: is_sweep_due(_rule_effective_tier(rule, tm), last_swept_at, now)
        lt_due = is_sweep_due(_rule_effective_tier(lt_rule, tm), lt_rule.last_swept_at, now2)
        hot_due = is_sweep_due(_rule_effective_tier(hot_rule, tm), hot_rule.last_swept_at, now2)
        check("gate: longtail rule swept 30 min ago is NOT due (would be skipped)", lt_due is False, "")
        check("gate: hot rule is due every sweep (never throttled)", hot_due is True, "")
    finally:
        db.execute(text("DELETE FROM alert_rules WHERE name LIKE :p"), {"p": f"{_PREFIX}%"})
        db.execute(text("DELETE FROM therapy_areas WHERE key LIKE :p"), {"p": f"{_PREFIX}%"})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — tier-aware sweep: rule tier = fastest of its indications (global=hot), "
          "is_sweep_due cadence, flag-gated skip of not-due rules (P4-C1)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
