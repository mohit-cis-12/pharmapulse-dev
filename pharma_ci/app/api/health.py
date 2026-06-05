"""Health endpoint — live-checks Postgres, Redis and S3/MinIO on every call."""
from __future__ import annotations

import redis
from fastapi import APIRouter
from sqlalchemy import text

from app.config import settings
from app.database import engine

router = APIRouter(tags=["health"])


def _check_db() -> tuple[bool, str]:
    """Return (ok, status_string) for the Postgres connection."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "connected"
    except Exception as exc:  # noqa: BLE001 - surfaced verbatim in the response
        return False, f"error: {exc}"


def _check_redis() -> tuple[bool, str]:
    """Return (ok, status_string) for the Redis connection."""
    try:
        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=3)
        client.ping()
        client.close()
        return True, "connected"
    except Exception as exc:  # noqa: BLE001
        return False, f"error: {exc}"


def _check_s3() -> tuple[bool, str]:
    """Return (ok, status_string) for the S3/MinIO connection."""
    try:
        # Imported lazily so a missing boto3 config never breaks app import.
        from storage.s3_client import S3Client

        S3Client().ping()
        return True, "connected"
    except Exception as exc:  # noqa: BLE001
        return False, f"error: {exc}"


@router.get("/health")
def health() -> dict:
    """Report overall service health and each backing-service connection."""
    db_ok, db_status = _check_db()
    redis_ok, redis_status = _check_redis()
    s3_ok, s3_status = _check_s3()

    return {
        "status": "ok" if (db_ok and redis_ok and s3_ok) else "degraded",
        "db": db_status,
        "redis": redis_status,
        "s3": s3_status,
    }
