"""P3-B/D3 consumer zero-diff — query_builder.feed_queries through the resolver == the raw-row read.

The ingestion-critical consumer: each entry compiles a KeywordRule into a Google News RSS URL, and
its rule_id flows into article_feeds.matched_rule_id (a UUID column). Proves the full output list —
rule_id (the preserved source UUID), tab, query, rss_url, priority, group_no, AND the supplementary
include-keywords entry — is byte-identical whether sourced from raw rows or from config_resolver, for
every seeded feed. This is the strongest D3 gate (it covers derived rss_urls + the rule_id identity).

Toggles the in-process flag; restores it on exit.
    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_feed_queries_consumer.py
"""
from __future__ import annotations

import sys

from app.config import settings
from app.database import SessionLocal
from app.query_builder import feed_queries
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
            legacy = feed_queries(db, feed_key)
            settings.config_template_enabled = True
            resolved = feed_queries(db, feed_key)
            check(f"{feed_key}: feed_queries count matches", len(resolved) == len(legacy),
                  f"resolved={len(resolved)} legacy={len(legacy)}")
            check(f"{feed_key}: feed_queries resolved == legacy (rule_id/rss_url/all fields)",
                  resolved == legacy,
                  "" if resolved == legacy else
                  f"first diff: {next((r, l) for r, l in zip(resolved, legacy) if r != l)!r}")
            # rule_ids must be valid UUID strings (not slugs) so matched_rule_id stays a UUID
            real = [e for e in resolved if e["rule_id"] != "include-keywords"]
            ok_ids = all(_is_uuid(e["rule_id"]) for e in real)
            check(f"{feed_key}: real-rule rule_ids are UUIDs", ok_ids,
                  str([e["rule_id"] for e in real][:3]))
    finally:
        settings.config_template_enabled = original
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — feed_queries reads through config_resolver byte-identical to the raw "
          "KeywordRule rows (rule_id UUID + rss_url + include-keywords preserved) (P3-B/D3 consumer zero-diff)")
    return 0


def _is_uuid(s: str) -> bool:
    import uuid
    try:
        uuid.UUID(str(s))
        return True
    except (ValueError, AttributeError, TypeError):
        return False


if __name__ == "__main__":
    sys.exit(main())
