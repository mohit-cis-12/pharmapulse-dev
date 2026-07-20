"""Generate a master ENCRYPTION_KEY for encrypting stored API keys (app.crypto).

Prints one urlsafe-base64 Fernet key. Paste it into ``ENCRYPTION_KEY`` in ``.env``.

IMPORTANT — generate ONCE, keep it stable. This key decrypts every API key/OAuth
token saved via AI Settings / Transcription Settings. Regenerating it for a deployment
that already has saved keys makes all of them undecryptable (they fall through to the
legacy-plaintext path and get sent to providers as-is → 401s). If you must rotate it,
re-encrypt every stored row afterwards: re-save each profile in the UI, or run
``python scripts/encrypt_existing_api_keys.py`` against the new key.

Use the SAME value in production and staging ``.env`` files — Clone-ProdToStaging.ps1
copies encrypted DB rows without touching ``.env``, so differing keys make the cloned
rows undecryptable in staging.

Run with:  python scripts/generate_key.py
"""
from __future__ import annotations

from cryptography.fernet import Fernet


def main() -> None:
    print(Fernet.generate_key().decode())


if __name__ == "__main__":
    main()
