"""Encryption at rest for the provider API keys / OAuth tokens we persist.

The AI Settings and Transcription Settings pages let an operator paste a provider key
(OpenAI / Anthropic / Gemini / DeepSeek / Voyage / Groq) or a Claude-subscription OAuth
token, and we store it in Postgres (``ai_model_configs.api_key`` /
``transcription_configs.api_key``) so a change takes effect on the next call with no
rebuild. Those columns used to hold PLAINTEXT — a DB backup, a read replica, or a stray
``SELECT`` handed anyone the live keys. This module encrypts them at rest.

WHY Fernet (from ``cryptography``): symmetric AES-128-CBC + HMAC-SHA256 with key/IV
handling and a versioned token format done for us — no primitive assembly to get wrong.
The master key lives in ``settings.encryption_key`` (env ``ENCRYPTION_KEY``), generated
ONCE with ``python scripts/generate_key.py``.

WHAT THIS PROTECTS — and what it does NOT. This is DB-at-rest protection: a leaked
backup / read replica / SQL read no longer yields usable keys. It is NOT protection
against application-server compromise — anything that can read ``.env`` (or the process
env) holds the master key and can decrypt everything. That is the standard tradeoff for
app-tier symmetric encryption (cf. Django ``SECRET_KEY`` / Rails ``secret_key_base``).

TWO INVARIANTS A FUTURE READER MUST NOT "FIX":
  * ``decrypt_secret`` treats a value it cannot decrypt as *legacy plaintext* and
    returns it unchanged. That is deliberate — it is what keeps every row written before
    this module shipped working on first read, zero-downtime and with no migration
    ordering constraint. Do NOT turn that branch into a raise.
  * ``encrypt_secret`` fails LOUDLY when no key is configured. Never make it degrade to
    storing plaintext — a write that silently persists an unencrypted key is the exact
    bug this module exists to prevent.

KEY ROTATION IS SILENTLY DESTRUCTIVE: change ``ENCRYPTION_KEY`` and every already-
encrypted value stops decrypting — it then falls through the legacy-plaintext branch and
is sent to the provider as-is (a 401 with no obvious cause). The fallback logs a warning
for exactly that case so it is visible. Rotating the key means re-encrypting every stored
row: re-save each profile in the UI, or re-run ``scripts/encrypt_existing_api_keys.py``
against the new key.
"""
from __future__ import annotations

import logging

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

logger = logging.getLogger(__name__)


class CryptoError(Exception):
    """Raised when encryption is requested but no valid master key is configured."""


def _get_cipher() -> Fernet:
    """Build the Fernet cipher from ``settings.encryption_key``.

    The key must be a urlsafe-base64 32-byte Fernet key — mint one with
    ``python scripts/generate_key.py``.
    """
    key = settings.encryption_key
    if not key:
        raise CryptoError(
            "ENCRYPTION_KEY is not configured. Set it in .env "
            "(generate one with `python scripts/generate_key.py`)."
        )
    try:
        return Fernet(key.encode())
    except Exception as exc:  # noqa: BLE001 — malformed / wrong-length key value
        raise CryptoError("ENCRYPTION_KEY is not a valid Fernet key.") from exc


def encrypt_secret(secret: str) -> str:
    """Encrypt ``secret`` for storage. Empty in → empty out (an unconfigured profile).

    Raises ``CryptoError`` when no valid key is configured — we NEVER silently store
    plaintext (that would defeat the entire point of this module).
    """
    if not secret:
        return ""
    return _get_cipher().encrypt(secret.encode()).decode()


def decrypt_secret(secret: str) -> str:
    """Decrypt a stored ``secret``. Empty in → empty out.

    Falls back to returning the input UNCHANGED when it cannot be decrypted — a legacy
    plaintext key written before this module shipped, a value encrypted under a different
    (rotated) key, or no key configured at all. That pass-through is what makes the
    rollout zero-downtime: pre-existing plaintext rows keep working until they are
    re-saved or backfilled.
    """
    if not secret:
        return ""
    try:
        return _get_cipher().decrypt(secret.encode()).decode()
    except (InvalidToken, ValueError, TypeError, CryptoError):
        # Could not decrypt → treat as legacy plaintext and return unchanged.
        # Only a value that LOOKS like a Fernet token (they all start "gAAAAA") but
        # won't decrypt is worth a warning — that is the rotated/blank-key mismatch we
        # want visible. A real plaintext key (sk-…, AIza…) stays quiet so a not-yet-
        # backfilled row does not log once per LLM call.
        if secret.startswith("gAAAAA"):
            logger.warning(
                "decrypt_secret: value looks like a Fernet token but did not decrypt "
                "— ENCRYPTION_KEY may have changed. Returning it unchanged."
            )
        return secret


# ── Secrets embedded in free-form JSON/JSONB config blobs ────────────────────
# ``sources.scrapegraph_config`` / ``auth_config`` / ``custom_headers`` are open
# dicts that may carry a PER-SOURCE credential override: listing_spider reads
# ``scrapegraph_config["api_key"]`` and hands it straight to the LLM provider, and
# crawler/pubmed.py reads ``auth_config["api_key"]``. Those blobs were descoped when
# this module first shipped, which left them the last plaintext credentials in the
# database — and the ones ``GET /sources`` returned VERBATIM to every caller.
#
# The three helpers below give a JSON blob the same contract the dedicated
# ``api_key`` columns already have, but split across the three places a dict is
# touched, so no call site has to remember the rule:
#   * :func:`encrypt_config`  — at the write choke point (the PUT/POST handler).
#   * :func:`decrypt_config`  — at the read choke point (the crawler).
#   * :func:`redact_config`   — at serialisation, so a secret can never leave over HTTP.

#: What a redacted secret is replaced with in an API response. A client that edits a
#: source round-trips this value back unchanged, and :func:`encrypt_config` reads it as
#: "keep whatever is already stored" — the same leave-untouched convention the AI
#: Settings PUT uses for a blank ``api_key``. Without it, a GET→edit→PUT in the Source
#: Manager would silently erase the stored credential.
SECRET_SET = "__SET__"

#: Keys whose VALUES are credentials. Compared case-insensitively with ``-``/``_``
#: normalised, so ``API-Key``, ``api_key`` and ``Authorization`` all match.
_SECRET_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "token",
        "access_token",
        "auth_token",
        "password",
        "secret",
        "client_secret",
        "authorization",
    }
)


def _is_secret_key(key: object) -> bool:
    return isinstance(key, str) and key.strip().lower().replace("-", "_") in _SECRET_KEYS


def redact_config(cfg: dict | None) -> dict | None:
    """Return a copy of ``cfg`` with every credential value replaced by :data:`SECRET_SET`.

    Used by the response schema, so no source-config secret — plaintext OR ciphertext —
    is ever serialised. Returning the ciphertext would be nearly as bad as the plaintext:
    it is still the exact material an attacker needs the moment they also hold the master
    key, and it leaks that a credential exists and how long it is. Never mutates ``cfg``.
    """
    if not cfg:
        return cfg
    return {
        k: (SECRET_SET if (_is_secret_key(k) and v) else v)
        for k, v in cfg.items()
    }


def decrypt_config(cfg: dict | None) -> dict | None:
    """Return a copy of ``cfg`` with every credential value decrypted, for consumers.

    Inherits :func:`decrypt_secret`'s pass-through: a value written before this shipped
    (legacy plaintext) comes back unchanged, so the crawler keeps working during rollout.
    """
    if not cfg:
        return cfg
    return {
        k: (decrypt_secret(v) if (_is_secret_key(k) and isinstance(v, str) and v) else v)
        for k, v in cfg.items()
    }


def encrypt_config(incoming: dict | None, existing: dict | None = None) -> dict | None:
    """Prepare an operator-supplied config blob for storage, encrypting its secrets.

    Per credential key, ``incoming`` decides the outcome:
      * :data:`SECRET_SET` (the redacted value round-tripped by a client) → carry the
        ALREADY-ENCRYPTED value over from ``existing``; drop the key if there is none.
      * empty / ``None``  → drop the key entirely (an explicit clear).
      * any other value   → a genuinely new credential → encrypt it.

    Raises ``CryptoError`` (via :func:`encrypt_secret`) when no master key is configured,
    rather than silently persisting plaintext — the same fail-loud invariant as the rest
    of this module. Callers should surface that as an actionable 500.
    """
    if not incoming:
        return incoming
    existing = existing or {}
    out: dict = {}
    for key, value in incoming.items():
        if not _is_secret_key(key):
            out[key] = value
            continue
        if value == SECRET_SET:
            kept = existing.get(key)
            if kept:
                out[key] = kept  # already ciphertext on disk — never re-encrypt
            continue
        if not value or not isinstance(value, str):
            continue  # explicit clear
        out[key] = encrypt_secret(value)
    return out
