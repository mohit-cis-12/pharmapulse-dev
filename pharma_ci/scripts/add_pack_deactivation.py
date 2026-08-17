"""ALTER for the indication-pack deactivation mode: a flag, PROVENANCE, and a ledger.

The client specification requires it in as many words: *"Make missing records inactive only
through an explicit approved deactivation mode."* Applying a new pack generation additively
instead takes AML from 346 rules to 537 with two config generations both live and both matching,
so the retired terms keep pulling noise into a client feed forever.

**A flag alone would be actively dangerous, and the reason is provenance.** `keyword_rules` records
who created a row nowhere — the full column list is id/feed_key/tab/terms/priority/group_no/
position/slug/discovery_eligible/created_at. So "this row is missing from the new pack" and "an
analyst typed this row by hand last week" are *the same observation*. A naive set-difference
deactivation would therefore switch off 100% of analyst-authored rules on its first run, silently,
and there would be no record of what it had done.

Three columns and two tables make that unrepresentable:

``active``
    The flag. Deactivation NEVER deletes — the client spec says inactive, and a deleted row takes
    its `article_feeds.matched_rule_id` provenance with it.

``owned_by_pack``
    Which pack lineage created the row. **NULL means no pack ever claimed it, and a NULL row is
    never eligible for deactivation.** That single rule is what protects analyst work, and it is
    why a bare `active` column would not have been enough. Rows predating this migration are all
    NULL, so a feed must be `--adopt`ed by its current pack before deactivation can touch anything
    — deliberately: the safe failure is deactivating nothing.

``deactivated_by_run``
    Which run switched it off. `active = FALSE AND deactivated_by_run IS NULL` means a *human*
    disabled the rule, and a later pack apply must never quietly re-enable it. Reactivation
    without this distinction would override an operator, which is the same class of mistake as
    `heal_internal_failures` reactivating a `paused` source.

``pack_applications`` / ``pack_row_actions``
    The ledger. `apply_indication_pack.py`'s own docstring already promises this — *"Each apply
    writes an audit row naming the pack version and the slugs it owns per table, so a rollback is
    a set-difference"* — and it is not true today: `apply_pack` writes no audit of any kind. The
    existing `admin_audit_log` cannot substitute (`app/audit.py` truncates detail to 2000 chars,
    commits in its own transaction, and swallows every failure). Reversal reads these tables, not
    a file: the nearest house precedent writes its undo journal to `/tmp` *inside a container*,
    which `deploy.sh` recycles.

Rows are keyed by `(feed_key, slug)`, never by row UUID — `app/api/feed_config.py` rebuilds a whole
tab with DELETE-then-INSERT on every analyst save, so UUIDs churn and a UUID-keyed ledger would
dangle within a day.

Run with:  python scripts/add_pack_deactivation.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

# CREATING a column and CONSTRAINING it are separate, unconditional statements ON PURPOSE.
# `scripts/reconcile_schema.py` runs at docker-compose line 58, long before this script, and adds
# any column a model declares but the table lacks — type only, bare. It therefore WINS the race on
# the first deploy carrying a new model column, and a later
# `ADD COLUMN IF NOT EXISTS ... NOT NULL DEFAULT TRUE` finds the column present and does nothing,
# while still printing success. Measured on staging 2026-08-16 for `discovery_eligible`: it landed
# `is_nullable=YES, column_default=NULL` against a migration that asked for neither.
#
# It matters more here than it did there. `active` is read as a boolean by the MATCHING path, and
# a NULL is not TRUE — so a bare column would make `WHERE active` drop every row whose value the
# ORM default never filled, i.e. silently empty the feed. SET DEFAULT / backfill / SET NOT NULL
# are each idempotent and each REPAIR a bare column, so this is correct either way.
_STATEMENTS = [
    # --- the flag -------------------------------------------------------------------------
    "ALTER TABLE keyword_rules ADD COLUMN IF NOT EXISTS active BOOLEAN",
    "ALTER TABLE keyword_rules ALTER COLUMN active SET DEFAULT TRUE",
    # Backfill BEFORE the NOT NULL, or any surviving NULL rejects the constraint.
    "UPDATE keyword_rules SET active = TRUE WHERE active IS NULL",
    "ALTER TABLE keyword_rules ALTER COLUMN active SET NOT NULL",

    # --- provenance: deliberately NULLable, and NULL is the protected state ------------------
    # No default and no backfill. Every pre-existing row stays NULL, i.e. unowned, i.e. never
    # deactivatable until an explicit `--adopt` claims it. That is the conservative direction.
    "ALTER TABLE keyword_rules ADD COLUMN IF NOT EXISTS owned_by_pack VARCHAR(64)",
    "ALTER TABLE keyword_rules ADD COLUMN IF NOT EXISTS deactivated_by_run UUID",
    "CREATE INDEX IF NOT EXISTS ix_keyword_rules_owned_by_pack "
    "ON keyword_rules (feed_key, owned_by_pack)",
    # The matching path filters on this constantly; make it cheap.
    "CREATE INDEX IF NOT EXISTS ix_keyword_rules_feed_active "
    "ON keyword_rules (feed_key, active)",

    # --- the ledger ---------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS pack_applications (
        run_id          UUID PRIMARY KEY,
        feed_key        VARCHAR(32)  NOT NULL,
        pack_name       VARCHAR(64)  NOT NULL,
        pack_version    VARCHAR(32),
        mode            VARCHAR(16)  NOT NULL,
        approved_by     VARCHAR(128),
        diff_sha256     VARCHAR(64),
        state           VARCHAR(16)  NOT NULL DEFAULT 'running',
        note            TEXT,
        started_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
        finished_at     TIMESTAMPTZ
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_pack_applications_feed "
    "ON pack_applications (feed_key, started_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS pack_row_actions (
        id          BIGSERIAL PRIMARY KEY,
        run_id      UUID         NOT NULL REFERENCES pack_applications(run_id) ON DELETE CASCADE,
        entity      VARCHAR(32)  NOT NULL,
        feed_key    VARCHAR(32)  NOT NULL,
        identity    VARCHAR(128) NOT NULL,
        action      VARCHAR(16)  NOT NULL,
        prior_value JSONB,
        applied_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_pack_row_actions_run ON pack_row_actions (run_id)",
    "CREATE INDEX IF NOT EXISTS ix_pack_row_actions_identity "
    "ON pack_row_actions (feed_key, entity, identity)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_pack_deactivation: applied {len(_STATEMENTS)} statement(s).")


if __name__ == "__main__":
    apply()
