"""Unit + integration coverage for API-key encryption at rest (app/crypto.py).

Locks in the behaviors the rest of the app depends on:
  * round-trip encrypt→decrypt, and that ciphertext is actually opaque;
  * legacy plaintext passes through unchanged (the zero-downtime rollout guarantee);
  * a missing ENCRYPTION_KEY degrades reads gracefully but fails writes loudly;
  * a real ai_model_configs row round-trips through the REAL llm.resolve_profile()
    DB path (the one integration point no existing test exercised);
  * a rotated/mismatched key does not crash — it falls through to plaintext.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_crypto.py
"""
from __future__ import annotations

import sys

from cryptography.fernet import Fernet
from sqlalchemy import text

from app import crypto, llm
from app.config import settings
from app.crypto import CryptoError, decrypt_secret, encrypt_secret
from app.database import SessionLocal
from app.models.ai_config import AIModelConfig

FAILURES: list[str] = []
_PROFILE = "zztest_crypto"  # unique throwaway profile key; never a real one


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    original_key = settings.encryption_key
    if not original_key:
        # The suite runs in-container with .env loaded; a blank key means the deploy
        # step was skipped. Fail loudly rather than silently testing the wrong path.
        print("test_crypto: ENCRYPTION_KEY is not set in this environment — set it in "
              ".env before running. RESULT: FAIL")
        return 1

    secret = "sk-real-looking-key-1234567890"

    # 1. Round-trip.
    ct = encrypt_secret(secret)
    check("round-trip: decrypt(encrypt(x)) == x", decrypt_secret(ct) == secret)

    # 2. Ciphertext is opaque (not a no-op, plaintext not embedded).
    check("ciphertext differs from plaintext and does not contain it",
          ct != secret and secret not in ct, ct[:24] + "…")
    check("ciphertext has the Fernet token prefix", ct.startswith("gAAAAA"))

    # 3. Legacy plaintext passthrough — THE zero-downtime guarantee.
    check("legacy plaintext passes through unchanged",
          decrypt_secret("sk-legacy-plaintext-key") == "sk-legacy-plaintext-key")
    # A non-base64 legacy value (e.g. containing '.') must also pass through, not crash.
    check("non-base64 legacy plaintext passes through unchanged",
          decrypt_secret("legacy.key.with.dots") == "legacy.key.with.dots")

    # 4. Empty-string identity on both functions (resolve_profile calls these on every
    #    profile, including unconfigured ones).
    check("encrypt('') == ''", encrypt_secret("") == "")
    check("decrypt('') == ''", decrypt_secret("") == "")

    # 5. Missing-key behavior: reads degrade, writes fail loudly.
    try:
        settings.encryption_key = ""
        check("missing key: decrypt passes value through unchanged",
              decrypt_secret("anything") == "anything")
        raised = False
        try:
            encrypt_secret("anything")
        except CryptoError:
            raised = True
        check("missing key: encrypt raises CryptoError (never stores plaintext)", raised)
    finally:
        settings.encryption_key = original_key

    # 6. Integration — a real row through the REAL resolve_profile() DB path.
    db = SessionLocal()
    try:
        db.execute(text("DELETE FROM ai_model_configs WHERE profile = :p"), {"p": _PROFILE})
        db.commit()
        db.add(AIModelConfig(profile=_PROFILE, provider="openai", model="gpt-4o-mini",
                             api_key=encrypt_secret("sk-test-real-round-trip"), endpoint=""))
        db.commit()
        cfg = llm.resolve_profile(_PROFILE)  # not monkeypatched — real DB read + decrypt
        check("resolve_profile decrypts the stored api_key",
              cfg["api_key"] == "sk-test-real-round-trip", cfg.get("api_key", "")[:16])
        # And the column on disk is ciphertext, not the raw key.
        stored = db.execute(
            text("SELECT api_key FROM ai_model_configs WHERE profile = :p"), {"p": _PROFILE}
        ).scalar_one()
        check("stored column is ciphertext, not the raw key",
              stored.startswith("gAAAAA") and "sk-test-real-round-trip" not in stored)
    finally:
        db.execute(text("DELETE FROM ai_model_configs WHERE profile = :p"), {"p": _PROFILE})
        db.commit()
        db.close()

    # 7. Rotation-safety: a value encrypted under a DIFFERENT key must not crash —
    #    it falls through to plaintext passthrough (a visible warning, not a 500).
    try:
        other = Fernet.generate_key().decode()
        settings.encryption_key = other
        check("rotated/mismatched key returns ciphertext unchanged (no raise)",
              decrypt_secret(ct) == ct)
    finally:
        settings.encryption_key = original_key

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — app/crypto encrypt/decrypt round-trips, legacy plaintext passes "
          "through, missing/rotated keys degrade safely, and resolve_profile decrypts a real row.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
