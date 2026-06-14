"""Phase 0 (scaling plan) — ALTER feed_quality_scorecard: judge/calibration cols (r3-judge, r4-compose).

Adds the LLM-judge precision + class-calibration anchor columns to the per-feed
scorecard:
  - judge_precision_material / n_judged_material / judge_budget_exceeded  (N3.01 material-only judging)
  - judge_calibration / calibration_source                               (M3.02 class calibration)
  - calibration_anchor_class / multi_parent_disagree                     (r4-compose multi-parent anchor)

Idempotent ADD COLUMN IF NOT EXISTS via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_quality_judge_columns.py) /
r3-judge-quality.md:84-86,201-202 / r4-compose-multiplicity.md:301-302.

Run with:  python scripts/add_quality_judge_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE feed_quality_scorecard ADD COLUMN IF NOT EXISTS judge_precision_material FLOAT",
    "ALTER TABLE feed_quality_scorecard ADD COLUMN IF NOT EXISTS n_judged_material        INT",
    "ALTER TABLE feed_quality_scorecard ADD COLUMN IF NOT EXISTS judge_budget_exceeded    BOOLEAN",
    "ALTER TABLE feed_quality_scorecard ADD COLUMN IF NOT EXISTS judge_calibration        FLOAT",
    "ALTER TABLE feed_quality_scorecard ADD COLUMN IF NOT EXISTS calibration_source       VARCHAR(16)",
    "ALTER TABLE feed_quality_scorecard ADD COLUMN IF NOT EXISTS calibration_anchor_class VARCHAR(64)",
    "ALTER TABLE feed_quality_scorecard ADD COLUMN IF NOT EXISTS multi_parent_disagree    BOOLEAN DEFAULT FALSE",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_quality_judge_columns: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()
