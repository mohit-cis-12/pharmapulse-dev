"""ALTER keyword_rules: ``discovery_eligible`` — separate DISCOVERY from QUALIFICATION.

A keyword rule does two different jobs today and cannot tell them apart:

1. **Discovery** — it compiles into a Google News query that goes out and FETCHES articles
   (``query_builder.feed_queries``). Every rule in the feed becomes a URL in a paced sweep.
2. **Qualification** — it decides whether an article that arrived by ANY route belongs in the
   feed, and at what band (``keyword_rules.rules_for_text``).

For a workbook-scale feed those jobs diverge hard. A client roster of 1,611 rules is a perfectly
reasonable QUALIFICATION vocabulary and a catastrophic DISCOVERY plan: the sweep is paced and
aborts on repeated rate-limiting, so it is 1,611 outbound queries per locale per run against a
source that rate-limits — the sweep never finishes, and the rules at the end of the list are
never even attempted. Silently. The feed then looks configured and under-collects, which is this
architecture's signature failure.

The fix is one flag, not a second engine. **All** rules still qualify — there is exactly one
matching authority and this column is not consulted on the qualification path at all. Only
flagged rules compile to queries.

DEFAULT TRUE is deliberate: every existing rule keeps compiling to a query, so this migration is
behaviour-neutral on every live feed. Narrowing is then an explicit per-rule act by an analyst or
an indication pack, never a side effect of the ALTER.

NOT NULL because the read path treats the column as a boolean and a NULL would be neither — the
same three-valued trap that makes ``WHERE discovery_eligible = TRUE`` quietly drop rows.

Idempotent ADD COLUMN IF NOT EXISTS via ``engine.begin()``. Must run BEFORE the app serves, or a
``select(KeywordRule)`` names a column the database does not have — which is why it belongs in
the docker-compose init chain beside ``add_keyword_alert_slug_columns.py``, not in a runbook.

Run with:  python scripts/add_keyword_rule_discovery_eligible.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

# CREATING the column and CONSTRAINING it are separate statements ON PURPOSE, and the constraints
# must be applied unconditionally rather than as part of the ADD COLUMN.
#
# `scripts/reconcile_schema.py` runs at docker-compose line 58 — near the TOP of the init chain,
# long before this script — and adds any column a model declares but the table lacks. It does so
# deliberately conservatively: type only, "nullable, additive — never drops, alters, retypes, or
# touches data" (its own docstring), emitting `ADD COLUMN IF NOT EXISTS "col" BOOLEAN`.
#
# So on the first deploy that carries a new model column, reconcile_schema wins the race and
# creates it BARE. A later `ADD COLUMN IF NOT EXISTS ... NOT NULL DEFAULT TRUE` then finds the
# column already present and does NOTHING — while still printing that it applied. The constraints
# are silently discarded and the script reports success. Measured on staging 2026-08-16: the
# column landed `is_nullable=YES, column_default=NULL` against a migration that asked for neither.
#
# That matters here specifically because `query_builder.feed_queries` filters with
# `discovery_eligible.is_(True)`. A NULL is not TRUE, so any row inserted by a writer that does
# not set the column — raw SQL, a COPY, a restore from an older dump — would silently stop being
# discovered. NOT NULL DEFAULT TRUE exists precisely to make that unrepresentable.
#
# SET DEFAULT / backfill / SET NOT NULL are each idempotent and each REPAIR a bare column, so this
# is correct whether reconcile_schema got there first or not. Any future `add_*` script in this
# repo needs the same shape for the same reason.
_STATEMENTS = [
    "ALTER TABLE keyword_rules ADD COLUMN IF NOT EXISTS discovery_eligible BOOLEAN",
    "ALTER TABLE keyword_rules ALTER COLUMN discovery_eligible SET DEFAULT TRUE",
    # Backfill BEFORE the NOT NULL, or the constraint is rejected by any surviving NULL. Also
    # covers rows written between reconcile_schema's bare ADD and this repair.
    "UPDATE keyword_rules SET discovery_eligible = TRUE WHERE discovery_eligible IS NULL",
    "ALTER TABLE keyword_rules ALTER COLUMN discovery_eligible SET NOT NULL",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_keyword_rule_discovery_eligible: applied {len(_STATEMENTS)} statement(s).")


if __name__ == "__main__":
    apply()
