"""P5-D lifecycle — a deprecated indication is excluded from the scheduling/sync engine.

The merge endpoint disables (enabled=False) AND deprecates (status='deprecated'); a standalone
PATCH can set status='deprecated' while leaving enabled=True. The engine's due-selection must treat
deprecation as a reliable off-switch regardless of the enabled flag, or a deprecated indication would
keep getting fetched/synced. This proves select_due_indications / select_due_sync / select_overdue_sync
exclude an enabled-but-deprecated indication while still selecting an active peer. Throwaway ZZDEP*
indications, never-synced/never-fetched so both would otherwise be due; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_deprecate_excluded.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

from sqlalchemy import text

from app.database import SessionLocal
from app.indications import bump_registry_version, default_key, get_enabled_keys, is_valid_feed
from app.models.therapy_area import TherapyArea
from app.scheduling import select_due_indications, select_due_sync, select_overdue_sync

FAILURES: list[str] = []
_ACTIVE, _DEPR, _DEFDEPR = "ZZDEPACTIVE", "ZZDEPDEAD", "ZZDEPDEFAULT"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    now = datetime.now(timezone.utc)
    try:
        # both enabled, standard tier, never synced/fetched → both would otherwise be "due".
        # the deprecated one keeps enabled=True (the standalone-PATCH case) to prove status alone gates.
        db.add(TherapyArea(key=_ACTIVE, label="zz active", position=861, enabled=True,
                           activity_tier="standard", status="active", last_synced_at=None))
        db.add(TherapyArea(key=_DEPR, label="zz deprecated", position=862, enabled=True,
                           activity_tier="standard", status="deprecated", last_synced_at=None))
        # an is_default row that was deprecated-but-not-disabled: is_default DESC + low position would
        # otherwise let default_key() surface it, then the caller's is_valid_feed check 404s.
        db.add(TherapyArea(key=_DEFDEPR, label="zz default-but-deprecated", position=1, enabled=True,
                           is_default=True, status="deprecated", last_synced_at=None))
        db.commit()
        bump_registry_version()   # clear the enabled-keys cache so the new rows are seen

        # ── canonical live-keys reader: deprecated drops out (engine fan-out + is_valid_feed) ──
        enabled = get_enabled_keys(db)
        check("active indication is in the canonical live-keys reader", _ACTIVE in enabled, "")
        check("deprecated indication EXCLUDED from the canonical live-keys reader", _DEPR not in enabled, "")
        check("is_valid_feed True for the active indication", is_valid_feed(db, _ACTIVE), "")
        check("is_valid_feed False for the deprecated indication", not is_valid_feed(db, _DEPR), "")
        # default_key must skip a deprecated is_default row (else export() 404s on its own default).
        dk = default_key(db)
        check("default_key() never returns a deprecated is_default indication", dk != _DEFDEPR, str(dk))
        check("default_key() returns a live (non-deprecated) key", dk is not None and is_valid_feed(db, dk),
              str(dk))

        due_fetch = select_due_indications(db, "publisher", now)
        due_sync = select_due_sync(db, now)
        overdue = select_overdue_sync(db, now)

        check("active indication IS due for fetch", _ACTIVE in due_fetch, str(due_fetch[:5]))
        check("active indication IS due for sync", _ACTIVE in due_sync, "")
        check("active indication IS overdue-sync (never synced)", _ACTIVE in overdue, "")

        check("deprecated indication EXCLUDED from fetch dispatch", _DEPR not in due_fetch, "")
        check("deprecated indication EXCLUDED from sync due-set", _DEPR not in due_sync, "")
        check("deprecated indication EXCLUDED from overdue-sync backfill", _DEPR not in overdue, "")
    finally:
        db.execute(text("DELETE FROM therapy_areas WHERE key LIKE 'ZZDEP%'"))
        db.commit()
        bump_registry_version()   # don't leave the throwaway keys in the cache for later suite modules
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    # Note: the alert-rule sweep (app/alert_rules.sweep) and monitor sweep (workers/monitor_tasks)
    # also gate on get_enabled_keys (this same reader, proven here to exclude deprecated) before
    # firing/evaluating — so a retired indication's signal stops there too. Those run-the-full-sweep
    # paths mutate shared staging alert/monitor state, so they're verified by that shared primitive +
    # code review rather than a side-effecting integration run here.
    print("RESULT: PASS — deprecation is a reliable engine off-switch: an enabled-but-deprecated "
          "indication drops out of the canonical live-keys reader (get_enabled_keys / is_valid_feed / "
          "default_key → the worker fan-out + alert/monitor sweeps) AND fetch dispatch + sync + "
          "overdue-backfill, while an active peer is still selected (P5-D lifecycle)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
