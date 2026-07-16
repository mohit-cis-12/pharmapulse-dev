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

from sqlalchemy import select, text  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.source import (  # noqa: E402
    ScrapingMethod,
    Source,
    SourceStatus,
    SourceType,
)

# Stable identity of the internal first-party source that shipped event-capture
# articles are attributed to (09 §2). The URL is a unique registry key, distinct
# from the per-event article URLs (``https://live.ci-scientists/e/{id}``).
LIVE_SOURCE_NAME = "CI Scientists Live"
LIVE_SOURCE_URL = "https://live.ci-scientists/"


def seed() -> None:
    # Connectivity probe (fails loudly in the init chain if the DB is wrong).
    with SessionLocal() as db:
        db.execute(text("SELECT 1"))
    # Best-effort source-row upsert in its OWN session. The `sources` table exists
    # in the real init chain (created earlier), but a partial/scratch DB — e.g. the
    # DDL self-test, which builds only the live_* tables — legitimately lacks it, so
    # a missing table must SKIP rather than fail the seed.
    try:
        with SessionLocal() as db:
            existing = db.execute(
                select(Source).where(Source.url == LIVE_SOURCE_URL)
            ).scalar_one_or_none()
            if existing is None:
                db.add(Source(
                    name=LIVE_SOURCE_NAME,
                    url=LIVE_SOURCE_URL,
                    source_type=SourceType.investor,      # earnings/investor event capture
                    scraping_method=ScrapingMethod.api,   # first-party, not scraped
                    trust_score=100,                      # tier-1 curated
                    status=SourceStatus.active,
                    use_generic_parser=False,
                    requires_proxy=False,
                    notes="Internal first-party source for CI Scientists Live event captures (09 §2).",
                ))
                db.commit()
                print(f"seed_live_defaults: created sources row '{LIVE_SOURCE_NAME}'.")
            else:
                print(f"seed_live_defaults: sources row '{LIVE_SOURCE_NAME}' already present.")
    except Exception as exc:  # noqa: BLE001 — missing sources table (scratch DB) must not fail the seed
        print(f"seed_live_defaults: skipped sources row ({type(exc).__name__}); sources table not present yet.")
    print("seed_live_defaults: ok (transcription/model defaults are lazy-seeded).")


if __name__ == "__main__":
    seed()
