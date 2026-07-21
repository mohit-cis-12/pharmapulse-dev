"""Coverage for credentials embedded in the sources JSON config blobs.

``sources.scrapegraph_config`` / ``auth_config`` / ``custom_headers`` are free-form dicts
that can carry a per-source provider key (listing_spider hands ``scrapegraph_config
["api_key"]`` straight to the LLM provider). They were descoped from the original
encryption work, so they stayed PLAINTEXT — and ``GET /sources``, which had no auth,
serialised them verbatim. This locks in the three-part fix:

  * :func:`app.crypto.encrypt_config` — encrypt at the write choke point;
  * :func:`app.crypto.decrypt_config` — decrypt at the read choke point (crawler);
  * :func:`app.crypto.redact_config`  — never serialise a secret, ciphertext included;
  * and that ``SourceRead`` actually applies the redaction, so no handler can forget.

The ``__SET__`` round-trip is the subtle one: the Source Manager does GET → edit → PUT,
so a redacted value comes back on the write. If that were treated as a new credential we
would encrypt the literal ``"__SET__"`` and destroy the real key.

Run:
    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_source_config_crypto.py
"""
from __future__ import annotations

import sys
import uuid
from datetime import datetime, timezone

from cryptography.fernet import Fernet

from app import crypto
from app.crypto import (
    SECRET_SET,
    decrypt_config,
    encrypt_config,
    redact_config,
)

FAILURES: list[str] = []
SECRET = "sk-ant-api03-NOT-A-REAL-KEY-just-for-this-test-0000000000"


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        print(f"  PASS  {name}")
    else:
        print(f"  FAIL  {name}{(' — ' + detail) if detail else ''}")
        FAILURES.append(name)


def main() -> int:
    # A deterministic throwaway master key, so the test never depends on the deployed
    # ENCRYPTION_KEY and never touches real ciphertext.
    original = crypto.settings.encryption_key
    crypto.settings.encryption_key = Fernet.generate_key().decode()
    try:
        print("encrypt_config / decrypt_config")
        stored = encrypt_config({"mode": "auto", "api_key": SECRET})
        check("secret is not stored in plaintext", stored["api_key"] != SECRET)
        check("secret is stored as a Fernet token", stored["api_key"].startswith("gAAAAA"))
        check("non-secret keys are untouched", stored["mode"] == "auto")
        check("decrypt_config round-trips", decrypt_config(stored)["api_key"] == SECRET)

        print("redact_config")
        shown = redact_config(stored)
        check("response carries no ciphertext", shown["api_key"] == SECRET_SET)
        check("response carries no plaintext", SECRET not in str(shown))
        check("redaction leaves non-secrets alone", shown["mode"] == "auto")
        check("redact_config does not mutate its input", stored["api_key"] != SECRET_SET)
        check(
            "Authorization headers are redacted too",
            redact_config({"Authorization": "Bearer abc"})["Authorization"] == SECRET_SET,
        )

        print("__SET__ round-trip (GET -> edit -> PUT must not destroy the key)")
        resaved = encrypt_config({"mode": "css", "api_key": SECRET_SET}, stored)
        check("stored ciphertext is carried over", resaved["api_key"] == stored["api_key"])
        check("the edited non-secret field is applied", resaved["mode"] == "css")
        check("carried-over value still decrypts", decrypt_config(resaved)["api_key"] == SECRET)
        check(
            "__SET__ with nothing stored drops the key (never persists the sentinel)",
            "api_key" not in encrypt_config({"api_key": SECRET_SET}, None),
        )

        print("explicit clear")
        check("empty value removes the key", "api_key" not in encrypt_config({"api_key": ""}, stored))

        print("legacy plaintext passes through (zero-downtime rollout)")
        legacy = {"api_key": SECRET}  # written before encryption shipped
        check("decrypt_config returns legacy plaintext unchanged",
              decrypt_config(legacy)["api_key"] == SECRET)
        check("legacy plaintext is still redacted in responses",
              redact_config(legacy)["api_key"] == SECRET_SET)

        print("empty / None inputs are safe")
        check("None survives encrypt_config", encrypt_config(None) is None)
        check("None survives decrypt_config", decrypt_config(None) is None)
        check("None survives redact_config", redact_config(None) is None)

        print("SourceRead applies the redaction (no handler can forget)")
        from app.models.source import ScrapingMethod, SourceStatus, SourceType
        from app.schemas.source import SourceRead

        row = SourceRead(
            id=uuid.uuid4(),
            name="test",
            url="https://example.invalid/feed",
            source_type=SourceType.news,
            crawl_frequency_minutes=60,
            scraping_method=ScrapingMethod.rss,
            use_generic_parser=False,
            status=SourceStatus.active,
            trust_score=50,
            requires_proxy=False,
            rate_limit_per_minute=10,
            respect_robots_txt=True,
            failure_count=0,
            consecutive_failures=0,
            created_at=datetime.now(timezone.utc),
            scrapegraph_config=stored,
            auth_config={"api_key": SECRET},
            custom_headers={"Authorization": "Bearer abc", "User-Agent": "ci"},
        )
        dumped = row.model_dump()
        blob = str(dumped)
        check("no plaintext secret in the serialised response", SECRET not in blob)
        check("no ciphertext in the serialised response", stored["api_key"] not in blob)
        check("no bearer token in the serialised response", "Bearer abc" not in blob)
        check("scrapegraph_config redacted", dumped["scrapegraph_config"]["api_key"] == SECRET_SET)
        check("auth_config redacted", dumped["auth_config"]["api_key"] == SECRET_SET)
        check("custom_headers redacted", dumped["custom_headers"]["Authorization"] == SECRET_SET)
        check("harmless headers survive", dumped["custom_headers"]["User-Agent"] == "ci")
    finally:
        crypto.settings.encryption_key = original

    print()
    if FAILURES:
        print(f"FAILED ({len(FAILURES)}): " + ", ".join(FAILURES))
        return 1
    print("all source-config crypto checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
