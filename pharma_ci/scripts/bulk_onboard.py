"""P5-D bulk onboarding — onboard a batch of indications through the onboarding engine.

Makes onboarding 1,000-3,000 indications routine: for each spec it creates the registry row (draft),
runs ``onboarding.activate`` (publish + enable + draft→backfilling) and enqueues the immediate
landscape backfill (P5-C5). FAILURE-ISOLATED per indication — one bad spec is recorded as an error and
never breaks the batch (the P4 isolation principle). ``dry_run`` (default) reports what WOULD happen
without writing. Idempotent-ish: an already-live indication is skipped (reported), not re-activated.

Each spec: ``{"key": "NASH", "label": "MASH / NASH", "ct_gov_query": "..."}`` (label/query optional).
The AI/data draft-generation (B1/B2) + review/approve is the per-indication Wizard flow; bulk onboard
is the registry+activate+backfill fan-out for when the config is already decided (or template-inherited).

Run with:  python scripts/bulk_onboard.py specs.json            # dry-run
           python scripts/bulk_onboard.py specs.json --apply    # actually onboard
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app import onboarding  # noqa: E402
from app.models.therapy_area import TherapyArea  # noqa: E402


def bulk_onboard(db, specs: list[dict], *, dry_run: bool = True, enqueue_backfill: bool = True) -> dict:
    """Onboard each spec through the engine; returns a per-indication summary. Failure-isolated."""
    results: list[dict] = []
    for spec in specs:
        key = str(spec.get("key", "")).strip().upper()
        if not key:
            results.append({"key": None, "error": "missing key"})
            continue
        try:
            existing = db.execute(
                select(TherapyArea).where(TherapyArea.key == key)
            ).scalar_one_or_none()
            status = existing.onboarding_status if existing else None
            if existing and status in ("live", "backfilling", "activating"):
                results.append({"key": key, "action": "skipped", "onboarding_status": status})
                continue
            if dry_run:
                results.append({"key": key, "action": "would_onboard", "exists": existing is not None})
                continue
            if existing is None:
                db.add(TherapyArea(key=key, label=str(spec.get("label") or key),
                                   enabled=False, onboarding_status="draft"))
                db.flush()
            elif status != "draft":
                onboarding.rollback(db, key)  # bring a failed/archived one back to draft to retry
            state = onboarding.activate(db, key, ct_gov_query=spec.get("ct_gov_query"))
            db.commit()
            if enqueue_backfill:
                try:
                    from workers.onboarding_tasks import onboarding_backfill
                    onboarding_backfill.apply_async(args=(key,))
                except Exception:  # noqa: BLE001 — broker may be down; the daily sync still catches it
                    pass
            results.append({"key": key, "onboarding_status": state})
        except Exception as exc:  # noqa: BLE001 — one bad indication never breaks the batch
            db.rollback()
            results.append({"key": key, "error": str(exc)})
    ok = sum(1 for r in results if r.get("onboarding_status") == "backfilling")
    return {"total": len(specs), "onboarded": ok,
            "errors": sum(1 for r in results if "error" in r), "dry_run": dry_run, "results": results}


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: python scripts/bulk_onboard.py specs.json [--apply]")
        return 2
    specs = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    apply = "--apply" in argv
    from app.database import SessionLocal
    with SessionLocal() as db:
        summary = bulk_onboard(db, specs, dry_run=not apply)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
