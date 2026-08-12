"""Alert-criteria matrix: PRIORITY BAND columns, plus the per-topic trigger definition.

The matrix used to be `topic x Competition Group 1-4`, and an article picked its column by
company membership. It is now `topic x High/Medium/Low`, and an article picks its column by the
band it inherited from the keyword row that matched. An alert fires when the cell at
[topic the AI read, the article's band] is ticked — two conditions, one lookup.

Migration shape, and why:

* Adds a nullable `band` VARCHAR(8). Existing rows keep `group_no` and get `band = NULL`.
* **Legacy `group_no` cells are NOT mapped onto bands.** There is no honest mapping — a
  Competition Group is "which rival is this about", a band is "how much do we care". Inventing
  one would silently turn an analyst's ticks into claims they never made. Instead the old rows
  are left in place, ignored by `load_criteria` (which skips NULL-band rows), and COUNTED here so
  the migration output says plainly how much re-ticking is owed.
* Replaces the UNIQUE on (feed_key, topic_id, group_no) with one on (feed_key, topic_id, band).
  Postgres NULLs never collide, so the untouched legacy rows sit under it harmlessly.

ALTER-in-place with IF NOT EXISTS guards — idempotent, safe on every ``docker compose up``.

Run with:  python scripts/add_alert_criteria_band_column.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    # The agreed "what triggers an alert" definition, carried alongside the label. It is what
    # the criteria matcher is given at decision time, so it is data, not documentation.
    "ALTER TABLE alert_topics ADD COLUMN IF NOT EXISTS trigger TEXT",
    "ALTER TABLE feed_alert_criteria ADD COLUMN IF NOT EXISTS band VARCHAR(8)",
    # group_no was NOT NULL under the old model; a band-keyed row has no group.
    "ALTER TABLE feed_alert_criteria ALTER COLUMN group_no DROP NOT NULL",
    "ALTER TABLE feed_alert_criteria DROP CONSTRAINT IF EXISTS uq_feed_alert_criterion",
    "DROP INDEX IF EXISTS uq_feed_alert_criterion_band",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_feed_alert_criterion_band "
    "ON feed_alert_criteria (feed_key, topic_id, band)",
    "CREATE INDEX IF NOT EXISTS ix_feed_alert_criteria_band "
    "ON feed_alert_criteria (feed_key, band)",
]


def apply() -> None:
    with engine.begin() as conn:
        legacy = conn.execute(text(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_name = 'feed_alert_criteria'"
        )).scalar_one()
        if not legacy:
            print("add_alert_criteria_band_column: table not created yet — nothing to do.")
            return

        for stmt in _STATEMENTS:
            conn.execute(text(stmt))

        stranded = conn.execute(text(
            "SELECT feed_key, count(*) FROM feed_alert_criteria "
            "WHERE band IS NULL GROUP BY feed_key ORDER BY feed_key"
        )).all()

    print(f"add_alert_criteria_band_column: applied {len(_STATEMENTS)} statements.")
    if stranded:
        total = sum(c for _f, c in stranded)
        print(
            f"  NOTE: {total} legacy Competition-Group cell(s) are now inactive "
            f"({', '.join(f'{f}={c}' for f, c in stranded)}).\n"
            "  They were NOT converted — a group column and a band column mean different things,\n"
            "  and guessing would fabricate an analyst decision. Re-tick these feeds on the\n"
            "  Alert-criteria screen; the old rows are kept, ignored, and can be deleted later."
        )
    else:
        print("  no legacy group-keyed cells found — nothing to re-tick.")


if __name__ == "__main__":
    apply()
