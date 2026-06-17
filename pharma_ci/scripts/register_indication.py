"""Register a new indication (therapy area) from the CLI — the scriptable twin of
``POST /therapy-areas`` (and the Onboarding Wizard's "Name it" step).

Creates one editable row in the ``therapy_areas`` registry. Everything about the
indication (label, CT.gov query, tier, enable/disable, lifecycle) stays editable
afterwards in **Admin settings → Indications** or via the API — this script only
bootstraps the row so sources / keyword rules / trials can be scoped to its key.

Mirrors ``app/api/therapy_areas.py:create_therapy_area`` exactly:
  * ``validate_key`` (charset/length/reserved-word gate: ``^[A-Z][A-Z0-9_]{0,31}$``),
  * ``position`` = current row count,
  * ``bump_registry_version`` so every api/worker process drops stale registry caches.

Create-only and idempotent: if the key already exists it is left untouched (the
"never clobber an operator's edits" discipline of ``seed_therapy_areas.py``).

Examples:
    python scripts/register_indication.py BC_HRP "Breast Cancer- HR+/HER2-"
    python scripts/register_indication.py PBC "Primary Biliary Cholangitis" --tier standard
    python scripts/register_indication.py FOO "Foo" --ct-gov-query '"foo" OR "bar"' --disabled
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.indications import bump_registry_version, validate_key  # noqa: E402
from app.models.therapy_area import TherapyArea  # noqa: E402


def register(
    key: str,
    label: str | None,
    *,
    ct_gov_query: str | None = None,
    activity_tier: str = "standard",
    onboarding_status: str = "live",
    enabled: bool = True,
    parent_key: str | None = None,
) -> int:
    try:
        key = validate_key(key)
    except ValueError as exc:
        print(f"register_indication: {exc}")
        return 2

    with SessionLocal() as db:
        if db.execute(
            select(TherapyArea.id).where(TherapyArea.key == key)
        ).scalar_one_or_none() is not None:
            print(f"register_indication: {key} already exists — left untouched.")
            return 0

        position = len(db.execute(select(TherapyArea.id)).scalars().all())
        db.add(
            TherapyArea(
                key=key,
                label=(label or key).strip(),
                ct_gov_query=(ct_gov_query or None),
                enabled=enabled,
                is_default=False,
                position=position,
                onboarding_status=onboarding_status,
                activity_tier=activity_tier,
                status="active",
                parent_key=(parent_key or None),
            )
        )
        db.commit()

    bump_registry_version()   # drop stale registry caches fleet-wide
    print(
        f"register_indication: created {key} "
        f"(label={label or key!r}, enabled={enabled}, tier={activity_tier}, "
        f"onboarding_status={onboarding_status})."
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Register a new indication (therapy area).")
    ap.add_argument("key", help="short key, e.g. BC_HRP (uppercase, [A-Z][A-Z0-9_]{0,31})")
    ap.add_argument("label", nargs="?", default=None, help="display label; defaults to the key")
    ap.add_argument("--ct-gov-query", default=None, help="CT.gov v2 condition query (optional)")
    ap.add_argument("--tier", default="standard", help="activity_tier: hot|standard|longtail|paused")
    ap.add_argument("--status", default="live", help="onboarding_status (default: live)")
    ap.add_argument("--parent", default=None, help="parent_key for a subtype rollup (optional)")
    ap.add_argument("--disabled", action="store_true", help="create disabled (default: enabled)")
    args = ap.parse_args()
    return register(
        args.key,
        args.label,
        ct_gov_query=args.ct_gov_query,
        activity_tier=args.tier,
        onboarding_status=args.status,
        enabled=not args.disabled,
        parent_key=args.parent,
    )


if __name__ == "__main__":
    raise SystemExit(main())
