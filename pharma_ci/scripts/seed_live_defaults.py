"""CI Scientists Live — seed default reference rows (idempotent).

Runs in the docker-compose init chain right after ``create_live_event_tables.py``.
Idempotent (safe to re-run on every ``docker compose up``).

Seeds:
* (Phase 2 / ship) the internal "CI Scientists Live" ``sources`` row that shipped
  event-capture articles are attributed to (09 §2) — added when SHIP lands.

NOT seeded here (by design):
* ``transcription_configs`` — LAZY seed: the resolver falls back to env defaults
  (``config.live_asr_engine`` etc.); the first PUT from the Settings UI creates the
  row (mirrors ``ai_settings.py`` lazy row-create, 17 §4.1).
* ``ai_model_configs`` ``event_structuring`` / ``event_exec_summary`` — also lazy;
  ``_profile_defaults`` supplies the seeded defaults until the UI writes a row.

Run with:  python scripts/seed_live_defaults.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402


def seed() -> None:
    # Verify connectivity (fails loudly in the init chain if the DB is wrong)
    # and hold the seam for the ship-phase sources row.
    with SessionLocal() as db:
        db.execute(text("SELECT 1"))  # write-free connectivity probe
        # TODO(ship phase): upsert the internal "CI Scientists Live" sources row
        # (09 §2) here so ship-time attach_article_to_feeds has a stable source.
    print("seed_live_defaults: ok (transcription/model defaults are lazy-seeded).")


if __name__ == "__main__":
    seed()
