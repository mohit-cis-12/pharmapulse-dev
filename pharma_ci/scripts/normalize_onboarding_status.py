"""Normalize legacy ``onboarding_status`` values to the state-machine vocabulary (idempotent repair).

Indications created before the P5 onboarding state machine carry pre-machine values like ``'active'``
or ``'error'`` in ``therapy_areas.onboarding_status``. Those strings are NOT in
``app.onboarding.ONBOARDING_STATES`` (draft / activating / backfilling / live / failed / paused /
archived), so the state machine can't transition them (``current_status`` returns an out-of-vocabulary
string and every edge from it is ``InvalidTransition``) and onboarding-status-gated UI/endpoints (the
``/resync`` "live" gate, status badges) mis-read them.

This script maps an OPERATIONALLY-live indication — enabled + lifecycle ``status = 'active'`` — whose
``onboarding_status`` is out-of-vocabulary to the canonical ``'live'``. It is idempotent (a second run
changes nothing — already-valid states are excluded by the NOT IN guard) and touches ONLY the legacy
strings, never an in-progress onboarding (draft/activating/backfilling) or a deprecated feed. It does
NOT touch any membership plane, so the zero-diff gate is unaffected.

    docker compose -p pharmaci_staging run --rm --no-deps api python scripts/normalize_onboarding_status.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app.database import SessionLocal
from app.onboarding import ONBOARDING_STATES


def main() -> int:
    valid = sorted(ONBOARDING_STATES)
    with SessionLocal() as db:
        before = db.execute(text(
            "SELECT key, onboarding_status FROM therapy_areas "
            "WHERE enabled = true AND status = 'active' "
            "  AND onboarding_status <> ALL(:valid)"
        ), {"valid": valid}).all()
        if not before:
            print("RESULT: PASS — no legacy onboarding_status values to normalize (already canonical).")
            return 0
        for key, old in before:
            print(f"  normalizing {key}: onboarding_status {old!r} → 'live'")
        res = db.execute(text(
            "UPDATE therapy_areas SET onboarding_status = 'live' "
            "WHERE enabled = true AND status = 'active' "
            "  AND onboarding_status <> ALL(:valid)"
        ), {"valid": valid})
        db.commit()
        print(f"RESULT: PASS — normalized {res.rowcount} indication(s) to 'live'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
