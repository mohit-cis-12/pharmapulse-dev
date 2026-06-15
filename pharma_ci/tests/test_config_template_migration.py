"""P3-D1/D2/D3 acceptance — the live feed config migrated into the template plane resolves byte-identical.

After ``migrate_feed_configs_to_templates.py`` has run, every seeded feed must be linked to the
shared ``ci-default`` class and ``config_resolver.resolve(feed, kind)`` must reproduce that feed's
CURRENT serialized config for every templatable kind (the resolver-level D3 zero-diff — the
foundation each consumer's read-through is later proven against). Also asserts the migration did its
job structurally: the shared class exists with the shared kinds, and per-feed overrides are SPARSE
(only the per-feed kinds: keyword_rules / competition_groups / filter_config-include_keywords).

Read-only (assumes the migration already ran in the init chain / manually):
    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_config_template_migration.py
"""
from __future__ import annotations

import sys

from app.config_resolver import MERGE_SPEC, resolve
from app.database import SessionLocal
from app.models.config_template import ConfigTemplate
from app.models.feed_config_override import FeedConfigOverride
from scripts.migrate_feed_configs_to_templates import (
    SHARED_CLASS,
    _serialize_current,
    _target_feeds,
)

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    try:
        feeds = _target_feeds(db)
        check("seeded feeds present", len(feeds) >= 1, str(feeds))

        tmpl = db.get(ConfigTemplate, SHARED_CLASS)
        check(f"shared class '{SHARED_CLASS}' exists", tmpl is not None, "")
        if tmpl is not None:
            check("shared class carries views + filter_config base",
                  "views" in tmpl.payload and "filter_config" in tmpl.payload
                  and "include_keywords" not in tmpl.payload["filter_config"],
                  str(sorted(tmpl.payload)))

        # ── resolver-level zero-diff: resolve(feed, kind) == current, every feed×kind ──
        for feed_key in feeds:
            cur = _serialize_current(db, feed_key)
            for kind in MERGE_SPEC:
                got = resolve(db, feed_key, kind)
                check(f"{feed_key}/{kind} resolves byte-identical", got == cur[kind],
                      "" if got == cur[kind] else f"got={got!r} want={cur[kind]!r}")

        # ── overrides are sparse: only per-feed kinds, never the shared ones ──
        for feed_key in feeds:
            ov = db.get(FeedConfigOverride, feed_key)
            keys = set((ov.payload or {}).keys()) if ov else set()
            check(f"{feed_key} override is sparse (no shared kinds)",
                  keys <= {"keyword_rules", "competition_groups", "filter_config"}, str(sorted(keys)))
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — feed config migrated to the template plane: shared ci-default class + "
          "sparse per-feed overrides, resolve(feed, kind) byte-identical to current rows (P3-D1/D2/D3 "
          "resolver-level zero-diff)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
