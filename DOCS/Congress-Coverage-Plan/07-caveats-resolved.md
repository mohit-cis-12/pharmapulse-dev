# Congress Plan — Grounding Caveats Resolved (closes v2 §J)

Verified directly against the real code on 2026-06-30. These close the four "verify
before building" items the v2 appendix flagged, making the plan fully build-ready.

1. **Keyword-terms importer entry point.** `pharma_ci/scripts/set_feed_keyword_terms.py`
   exposes `run(feed_key: str, terms_path: Path, ontology_label: str | None) -> int`
   (+ `main()`). The `import_congress_config.py` step-2 delegate calls
   `set_feed_keyword_terms.run(feed_key, terms_path, ontology_label)` — NOT a guessed name.

2. **`routing_basis` does not encode the tab.** `article_feeds.routing_basis` is
   `VARCHAR(16)` and stores HOW the article reached the feed:
   `keyword_rule` | `content_scan` | `source_crawl` | `dedup_union` | `backfill`.
   It carries no `congress` prefix (and is too short to). => DROP the
   `_surfaced_via_congress_tab` helper from the Phase-1 spec (§G.2). Rely on the
   `event_type ∈ _CONGRESS_EVENTS` branch + the `derive_content_type` host branch —
   both fully grounded. If tab-level provenance is ever needed, join
   `article_feeds.matched_rule_id -> keyword_rules.tab` instead.

3. **Alembic head.** Only `0001_initial_schema.py` and `0002_add_matched_company.py`
   exist => the real head is `0002`. Both new revisions chain off it:
   `000X_add_congress_source_type` (ALTER TYPE) and `0003_add_congress_vertical`
   (tables). Confirm the exact internal `revision` string inside `0002_add_matched_company.py`
   for `down_revision` at build time.

4. **Off-season health/disable path.** `pharma_ci/workers/health_tasks.py` exposes
   `check_source_health() -> dict`. That is the function the seasonal-exemption guard
   (congress sources must not be auto-disabled off-season) and its unit test target.
   Read its consecutive-failure/disable logic before wiring the exemption.

Net: no blockers remain on the platform-integration side. Residual risk is entirely
upstream data acquisition (paywalled bodies, planner fragility, embargo-date curation),
which the supplement-first sourcing strategy (§A.2) is designed around.
