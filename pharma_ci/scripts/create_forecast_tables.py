"""Create the forecast tables (forecast_priors) and seed the literature priors.

Idempotent create_all + seed (mirrors create_intelligence_tables.py) — safe to
re-run in the init chain or by hand.

Run with:  python scripts/create_forecast_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: F401,E402  — registers every model on Base.metadata
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.forecast.priors import seed_priors  # noqa: E402
from app.models.forecast import ForecastPrior, HistoricalTrial, Prediction  # noqa: E402


def create() -> None:
    Base.metadata.create_all(
        bind=engine,
        tables=[ForecastPrior.__table__, Prediction.__table__, HistoricalTrial.__table__],
    )
    db = SessionLocal()
    try:
        added = seed_priors(db)
        print(f"create_forecast_tables: ensured forecast_priors exists; seeded {added} new priors.")
    finally:
        db.close()


if __name__ == "__main__":
    create()
