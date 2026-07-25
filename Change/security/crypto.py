"""
Utility functions for encrypting and decrypting sensitive secrets.

Used for:
- LLM API Keys
- Future OAuth tokens
- SMTP passwords
- Any other sensitive credentials

Encryption uses Fernet (AES128 + HMAC) from the cryptography package.
"""

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


class CryptoError(Exception):
    """Raised when encryption/decryption fails."""


def _get_cipher() -> Fernet:
    """
    Build Fernet cipher using the configured master key.

    The key must be a valid Fernet key generated using:
        Fernet.generate_key()
    """

    key = settings.encryption_key

    if not key:
        raise CryptoError(
            "Encryption key is not configured. "
            "Set ENCRYPTION_KEY in your environment."
        )

    try:
        return Fernet(key.encode())
    except Exception as exc:
        raise CryptoError(
            "Invalid ENCRYPTION_KEY configured."
        ) from exc


def encrypt_secret(secret: str) -> str:
    """
    Encrypt a secret before storing it in database.
    """

    if not secret:
        return ""

    cipher = _get_cipher()

    encrypted = cipher.encrypt(secret.encode())

    return encrypted.decode()


def decrypt_secret(secret: str) -> str:
    """
    Decrypt an encrypted secret from database.
    Falls back to returning the original string if it is not encrypted.
    """
    if not secret:
        return ""

    cipher = _get_cipher()
    try:
        decrypted = cipher.decrypt(secret.encode())
        return decrypted.decode()
    except InvalidToken:
        # If it fails to decrypt, assume it's an old plain-text key from before this patch
        return secret

# def decrypt_secret(secret: str) -> str:
#     if not secret:
#         return ""

#     # Old deployments stored plaintext keys.
#     if not secret.startswith("gAAAAA"):
#         return secret

#     cipher = _get_cipher()
#     return cipher.decrypt(secret.encode()).decode()