"""One-time, idempotent backfill: encrypt any plaintext API keys already in the DB.

Before app.crypto shipped, ``ai_model_configs.api_key`` and
``transcription_configs.api_key`` held provider keys / OAuth tokens in PLAINTEXT. New
writes go through the encrypt-on-save path, but rows saved before the deploy stay
plaintext (they keep working — app.crypto.decrypt_secret passes unknown values through —
but the original problem isn't solved until they're encrypted). This script closes that.

For each row with a non-null key: try to decrypt it with the configured ENCRYPTION_KEY.
  * decrypt SUCCEEDS  → already encrypted → skip.
  * decrypt FAILS     → legacy plaintext → encrypt in place and commit.
So it is safe to run repeatedly (the second run is a no-op) — it is wired into the
docker-compose ``init`` chain, which re-runs on every ``docker compose up``.

Requires ENCRYPTION_KEY to be set (you cannot encrypt without the master key); exits
non-zero with a clear message if it is blank.

Run with:  python scripts/encrypt_existing_api_keys.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cryptography.fernet import Fernet  # noqa: E402

from app.config import settings  # noqa: E402
from app.crypto import encrypt_secret  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models.ai_config import AIModelConfig  # noqa: E402
from app.models.transcription_config import TranscriptionConfig  # noqa: E402


def _is_encrypted(cipher: Fernet, value: str) -> bool:
    """True if ``value`` decrypts under the master key (i.e. already encrypted)."""
    try:
        cipher.decrypt(value.encode())
        return True
    except Exception:  # noqa: BLE001 — anything that won't decrypt is legacy plaintext
        return False


def _backfill_table(db, cipher: Fernet, model, label: str) -> tuple[int, int]:
    """Encrypt plaintext api_key values for one model. Returns (encrypted, skipped)."""
    from sqlalchemy import select

    encrypted = skipped = 0
    for row in db.execute(select(model)).scalars().all():
        value = (row.api_key or "").strip()
        if not value:
            continue
        if _is_encrypted(cipher, value):
            skipped += 1
            continue
        row.api_key = encrypt_secret(value)
        encrypted += 1
    db.commit()
    print(f"encrypt_existing_api_keys: {label}: encrypted {encrypted}, already-encrypted {skipped}.")
    return encrypted, skipped


def _backfill_source_configs(db, cipher: Fernet) -> tuple[int, int]:
    """Encrypt credentials embedded in the sources JSON blobs. Returns (encrypted, skipped).

    ``scrapegraph_config`` / ``auth_config`` / ``custom_headers`` are free-form dicts that
    can carry a per-source provider key. They were descoped from the original encryption
    work, which left them the last plaintext credentials in the DB.
    """
    from sqlalchemy import select
    from sqlalchemy.orm.attributes import flag_modified

    from app.crypto import _is_secret_key  # noqa: PLC2701 — same package, one definition
    from app.models.source import Source

    encrypted = skipped = 0
    for row in db.execute(select(Source)).scalars().all():
        for field in ("scrapegraph_config", "auth_config", "custom_headers"):
            cfg = getattr(row, field, None)
            if not isinstance(cfg, dict) or not cfg:
                continue
            changed = False
            new_cfg = dict(cfg)
            for key, value in cfg.items():
                if not _is_secret_key(key) or not isinstance(value, str) or not value:
                    continue
                if _is_encrypted(cipher, value):
                    skipped += 1
                    continue
                new_cfg[key] = encrypt_secret(value)
                changed = True
                encrypted += 1
            if changed:
                # Reassign rather than mutate: SQLAlchemy does not track in-place edits
                # to a JSON/JSONB dict, so an in-place update would never be persisted.
                setattr(row, field, new_cfg)
                flag_modified(row, field)
    db.commit()
    print(f"encrypt_existing_api_keys: sources.*_config: encrypted {encrypted}, "
          f"already-encrypted {skipped}.")
    return encrypted, skipped


def main() -> int:
    key = (settings.encryption_key or "").strip()
    if not key:
        print(
            "encrypt_existing_api_keys: ENCRYPTION_KEY is not set — cannot encrypt. "
            "Set it in .env (generate with `python scripts/generate_key.py`) and re-run.",
            file=sys.stderr,
        )
        return 1
    try:
        cipher = Fernet(key.encode())
    except Exception as exc:  # noqa: BLE001
        print(f"encrypt_existing_api_keys: ENCRYPTION_KEY is not a valid Fernet key ({exc}).",
              file=sys.stderr)
        return 1

    total = 0
    with SessionLocal() as db:
        for model, label in ((AIModelConfig, "ai_model_configs"),
                             (TranscriptionConfig, "transcription_configs")):
            # A missing table (scratch/partial DB) must SKIP, not fail the init chain.
            try:
                enc, _ = _backfill_table(db, cipher, model, label)
                total += enc
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                print(f"encrypt_existing_api_keys: skipped {label} "
                      f"({type(exc).__name__}) — table not present yet.")
        try:
            enc, _ = _backfill_source_configs(db, cipher)
            total += enc
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            print(f"encrypt_existing_api_keys: skipped sources.*_config "
                  f"({type(exc).__name__}) — table not present yet.")
    print(f"encrypt_existing_api_keys: ok ({total} newly encrypted).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
