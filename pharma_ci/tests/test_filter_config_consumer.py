"""P3-B/D3 consumer zero-diff — filtering.load_filter_config through the resolver == the raw-row read.

The first consumer wired onto config_resolver (the pilot for the dual-read pattern). Proves that with
CONFIG_TEMPLATE_ENABLED on, load_filter_config(feed) returns a dict byte-identical to its legacy
FeedFilterConfig-row read, for every seeded feed — so flipping the flag is a no-op for behavior. Also
checks the guard: a feed with no class template falls back to the legacy path regardless of the flag.

Toggles the in-process settings flag (no restart needed); restores it on exit.
    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_filter_config_consumer.py
"""
from __future__ import annotations

import sys

from app.config import settings
from app.database import SessionLocal
from app.filtering import load_filter_config
from scripts.migrate_feed_configs_to_templates import _target_feeds

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    original = settings.config_template_enabled
    db = SessionLocal()
    try:
        feeds = _target_feeds(db)
        check("seeded feeds present", len(feeds) >= 1, str(feeds))

        for feed_key in feeds:
            settings.config_template_enabled = False
            legacy = load_filter_config(db, feed_key)
            settings.config_template_enabled = True
            resolved = load_filter_config(db, feed_key)
            check(f"{feed_key}: load_filter_config resolved == legacy", resolved == legacy,
                  "" if resolved == legacy else f"resolved={resolved!r} legacy={legacy!r}")

        # guard: a feed with no class template uses the legacy path even with the flag on
        settings.config_template_enabled = True
        no_class = load_filter_config(db, "ZZNOCLASS_FC")  # nonexistent feed → code defaults
        check("no-class feed falls back to legacy code defaults",
              no_class["ai_relevance_enabled"] is True and no_class["include_keywords"] == [], str(no_class))
    finally:
        settings.config_template_enabled = original
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — load_filter_config reads through config_resolver byte-identical to the raw "
          "FeedFilterConfig row (P3-B/D3 consumer zero-diff); no-class feeds keep the legacy path")
    return 0


if __name__ == "__main__":
    sys.exit(main())
