"""Feature-flags table — runtime DB overrides for the scaling-plan feature flags (UI control).

Each scaling flag (USE_FEED_DISPATCHERS, TIER_*, CROSS_INDICATION_DEDUP, …) ships default-OFF in
``app/config.py`` and is normally flipped in ``.env`` (restart-required, @lru_cache'd). This table lets
an admin OVERRIDE a flag from the UI at runtime: ``app.feature_flags.flag(name)`` reads the override
here (short-TTL cached) and falls back to the env default when unset — so a toggle takes effect within
seconds, no restart, no backend edit. Idempotent; safe to re-run.

    python scripts/create_feature_flags_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

DDL = """
CREATE TABLE IF NOT EXISTS feature_flags (
    key        VARCHAR(64) PRIMARY KEY,
    enabled    BOOLEAN NOT NULL,
    updated_by VARCHAR(255),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def main() -> int:
    with engine.begin() as conn:
        conn.execute(text(DDL))
    print("create_feature_flags_table: feature_flags ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
