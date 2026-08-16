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

_STATEMENTS = [
    "ALTER TABLE keyword_rules ADD COLUMN IF NOT EXISTS "
    "discovery_eligible BOOLEAN NOT NULL DEFAULT TRUE",
    # A rule added by an older writer between the ALTER and its deploy would land NULL if the
    # default were ever dropped. Backfilling here costs one scan on a table of thousands of rows
    # and makes the NOT NULL true in fact as well as in schema.
    "UPDATE keyword_rules SET discovery_eligible = TRUE WHERE discovery_eligible IS NULL",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_keyword_rule_discovery_eligible: applied {len(_STATEMENTS)} statement(s).")


if __name__ == "__main__":
    apply()
