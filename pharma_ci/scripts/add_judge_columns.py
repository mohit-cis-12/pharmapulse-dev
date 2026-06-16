"""Phase 0 (scaling plan) — ALTER feed_judge_label: sampling/materiality cols (r3-judge).

Adds the stratified-sampling + materiality provenance to each judge label so the
judge's precision can be measured on the MATERIAL slice (not diluted by trivia):
``sample_stratum`` (the sampling band), ``materiality_at_sample`` (the materiality
score when sampled), ``mt_artifact_suspected`` (machine-translation artifact flag).

Idempotent ADD COLUMN IF NOT EXISTS via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_judge_columns.py) /
r3-judge-quality.md:91-92,568.

Run with:  python scripts/add_judge_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE feed_judge_label ADD COLUMN IF NOT EXISTS sample_stratum        VARCHAR(8)",
    "ALTER TABLE feed_judge_label ADD COLUMN IF NOT EXISTS materiality_at_sample INT",
    "ALTER TABLE feed_judge_label ADD COLUMN IF NOT EXISTS mt_artifact_suspected BOOLEAN",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_judge_columns: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()
