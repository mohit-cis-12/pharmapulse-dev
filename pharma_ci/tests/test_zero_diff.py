"""P2 zero-diff GATE (build-order 2.5 prerequisite) — proves the authoritative membership
planes reproduce today's derived columns, so flipping the writer is a no-op.

Before the N1.05 DERIVE step makes ``article_feeds`` the sole source of
``ArticleAIAnalysis.content_indications[]`` (and ``trial_indications`` the source of the
trial scalar), we must prove the planes already AGREE with the current columns on the
registry-valid membership. If this gate is green, the writer switch (2.5) changes nothing
observable for current reads (it only drops any non-registry keys, an intentional cleanup).
This test must stay green through 2.4 PROMOTE, gate 2.5 DERIVE, and the ingest CUTOVER.

SEMANTIC DECISION — CONTENT-QUALIFIED ROUTING (revised 2026-06-17): ``content_indications[]``
DERIVEs to the CONTENT (``is_content=true``) ``article_feeds`` membership — the about-ness set —
NOT the full surfacing∪content union. This is the cross-feed-leak fix: a shared source surfacing
an article into a feed it isn't about (``is_content=false``) must NOT make that feed a
content member. The enrich DERIVE caches ``content_feed_keys_for`` (B2) and the feed display
filters ``is_content`` (``feed_membership_clause``, B1). The ARTICLE gate below therefore compares
``content_indications`` against the ``is_content`` subset of the plane. (Superseded the earlier
2026-06-14 decision-B "full membership" rule; surfacing rows still live on ``article_feeds`` for
an explicit firehose view but are excluded from about-ness.)

Read-only. Run:
    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_zero_diff.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app.database import SessionLocal

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


# Articles: the set derived from article_feeds per article must equal the current
# content_indications RESTRICTED TO REGISTRY-VALID keys (article_feeds.feed_key FKs the
# registry, so non-registry array entries are legitimately absent from the plane).
#
# DOMAIN = ENRICHED articles only (those with an ``article_ai_analysis`` row). The DERIVE
# invariant (content_indications == article_feeds membership ∩ registry) only applies once an
# article is enriched — that is when its ``content_indications`` cache is written. Two states
# are correctly OUTSIDE the invariant and scoped out by ``EXISTS article_ai_analysis``:
#   (1) a DELETED article whose membership rows were stranded (logical ref, G22, no FK cascade
#       — its aia row is gone too); surfaced by ``_ORPHAN_AF``;
#   (2) a CRAWLED-but-not-yet-enriched article — once the EXPANSION (INGEST_NM_EXPAND) attaches
#       keyword_rule rows at crawl, an article can have article_feeds rows before enrich creates
#       its aia row + content_indications cache; this crawl→enrich window is surfaced by
#       ``_PREENRICH_AF``, not red-flagged (the cache self-heals at enrich via feed_keys_for).
# Behavior-neutral today: every article_feeds row is written by enrich PROMOTE, so rows ⟹ aia
# exists ⟹ the predicate excludes the empty set ⟹ the gate result is unchanged (0).
_ARTICLE_GATE = text("""
WITH derived AS (
  SELECT af.article_id, array_agg(DISTINCT af.feed_key ORDER BY af.feed_key) AS keys
  FROM article_feeds af
  WHERE af.is_content
    AND EXISTS (SELECT 1 FROM article_ai_analysis aa WHERE aa.article_id = af.article_id)
  GROUP BY af.article_id
),
current_valid AS (
  SELECT a.article_id,
         array_agg(DISTINCT ind ORDER BY ind) AS keys
  FROM article_ai_analysis a
  CROSS JOIN LATERAL unnest(a.content_indications) AS ind
  JOIN therapy_areas ta ON ta.key = ind
  WHERE a.content_indications IS NOT NULL AND a.article_id IS NOT NULL
    AND EXISTS (SELECT 1 FROM articles ar WHERE ar.id = a.article_id)
  GROUP BY a.article_id
)
SELECT count(*) FROM derived d
FULL OUTER JOIN current_valid c ON d.article_id = c.article_id
WHERE COALESCE(d.keys, '{}') IS DISTINCT FROM COALESCE(c.keys, '{}')
""")

# Informational: raw diff (incl. non-registry content_indications entries the plane drops),
# enriched articles only (same domain as the gate).
_ARTICLE_RAW = text("""
WITH derived AS (
  SELECT af.article_id, array_agg(DISTINCT af.feed_key ORDER BY af.feed_key) AS keys
  FROM article_feeds af
  WHERE af.is_content
    AND EXISTS (SELECT 1 FROM article_ai_analysis aa WHERE aa.article_id = af.article_id)
  GROUP BY af.article_id
),
current_raw AS (
  SELECT a.article_id, array_agg(DISTINCT ind ORDER BY ind) AS keys
  FROM article_ai_analysis a
  CROSS JOIN LATERAL unnest(a.content_indications) AS ind
  WHERE a.content_indications IS NOT NULL AND a.article_id IS NOT NULL
    AND EXISTS (SELECT 1 FROM articles ar WHERE ar.id = a.article_id)
  GROUP BY a.article_id
)
SELECT count(*) FROM derived d
FULL OUTER JOIN current_raw c ON d.article_id = c.article_id
WHERE COALESCE(d.keys, '{}') IS DISTINCT FROM COALESCE(c.keys, '{}')
""")

# Pre-enrich article_feeds rows — membership for an article that EXISTS but is not yet enriched
# (no aia row). Zero today; grows during the crawl→enrich window once INGEST_NM_EXPAND attaches
# keyword_rule rows at crawl. Visible, not a hard gate — the cache self-heals at enrich.
_PREENRICH_AF = text("""
SELECT count(*) FROM article_feeds af
WHERE EXISTS (SELECT 1 FROM articles a WHERE a.id = af.article_id)
  AND NOT EXISTS (SELECT 1 FROM article_ai_analysis aa WHERE aa.article_id = af.article_id)
""")

# Orphan article_feeds rows — membership for an article that no longer exists. Visible (not a
# hard gate, since retention creates these between cleanup runs); zero after cleanup.
_ORPHAN_AF = text("""
SELECT count(*) FROM article_feeds af
WHERE NOT EXISTS (SELECT 1 FROM articles a WHERE a.id = af.article_id)
""")

# Decision (B) visibility — the article_feeds membership by routing_basis. Today this is
# 100% content_scan (backfill + the ingest PROMOTE), so the FULL-membership DERIVE the gate
# checks equals the content_scan subset. A non-content_scan row appearing here is the
# divergence point where content_indications legitimately starts expanding (decision B).
_BASIS_BREAKDOWN = text("""
SELECT COALESCE(routing_basis, '(null)') AS basis, count(*) AS n
FROM article_feeds GROUP BY routing_basis ORDER BY basis
""")

# (A)≡(B) probe (informational, NOT a hard gate): does deriving from the FULL membership
# equal deriving from ONLY the content_scan subset? Holds today (no non-content_scan rows);
# EXPECTED to grow once routing PROMOTEs keyword_rule/manual rows — that growth is the
# decision-(B) behavior change, surfaced here rather than as a silent expansion.
_AB_EQUIV = text("""
WITH full_d AS (
  SELECT article_id, array_agg(DISTINCT feed_key ORDER BY feed_key) AS keys
  FROM article_feeds GROUP BY article_id
),
scan_d AS (
  SELECT article_id, array_agg(DISTINCT feed_key ORDER BY feed_key) AS keys
  FROM article_feeds WHERE routing_basis = 'content_scan' GROUP BY article_id
)
SELECT count(*) FROM full_d f
FULL OUTER JOIN scan_d s ON f.article_id = s.article_id
WHERE COALESCE(f.keys, '{}') IS DISTINCT FROM COALESCE(s.keys, '{}')
""")

# Trials: every landscape_trials.indication (the scalar) must be present in the derived
# trial_indications multi-indication set for that nct (the seed is 1:1, so this holds).
_TRIAL_GATE = text("""
WITH derived AS (
  SELECT nct_id, array_agg(DISTINCT indication) AS inds
  FROM trial_indications GROUP BY nct_id
)
SELECT count(*) FROM landscape_trials lt
LEFT JOIN derived d ON d.nct_id = lt.nct_id
WHERE lt.indication IS NOT NULL
  AND (d.inds IS NULL OR NOT (lt.indication = ANY(d.inds)))
""")


def main() -> int:
    db = SessionLocal()
    try:
        art_gate = db.execute(_ARTICLE_GATE).scalar_one()
        art_raw = db.execute(_ARTICLE_RAW).scalar_one()
        trial_gate = db.execute(_TRIAL_GATE).scalar_one()
        basis_rows = db.execute(_BASIS_BREAKDOWN).all()
        ab_diff = db.execute(_AB_EQUIV).scalar_one()
        orphan_af = db.execute(_ORPHAN_AF).scalar_one()
        preenrich_af = db.execute(_PREENRICH_AF).scalar_one()

        check("ARTICLE zero-diff: CONTENT article_feeds membership (is_content) == content_indications ∩ registry (gate; content-qualified routing; enriched articles)",
              art_gate == 0, f"{art_gate} articles differ")
        check("TRIAL zero-diff: every landscape indication is in trial_indications (gate)",
              trial_gate == 0, f"{trial_gate} trials differ")
        # Not a gate, just visibility: any raw diff must be ONLY non-registry array entries.
        print(f"  [INFO] article raw-diff (incl. non-registry entries the plane drops): {art_raw}")
        # Not a gate: orphan article_feeds rows (article deleted, membership stranded). Cleaned
        # by backfill.cleanup_orphan_article_feeds; outside the DERIVE invariant (no cache row).
        print(f"  [INFO] orphan article_feeds rows (deleted article, no cache): {orphan_af}")
        # Not a gate: crawl→enrich window — article_feeds rows for an article not yet enriched
        # (no aia/cache). Zero today; grows transiently once INGEST_NM_EXPAND attaches at crawl.
        print(f"  [INFO] pre-enrich article_feeds rows (crawled, not yet enriched): {preenrich_af}")
        # Decision-(B) visibility: membership by basis + the (A)≡(B) equivalence today.
        print("  [INFO] article_feeds routing_basis breakdown: " +
              (", ".join(f"{b}={n}" for b, n in basis_rows) or "(empty)"))
        print(f"  [INFO] (A) content_scan-subset vs (B) full-membership diff: {ab_diff} "
              f"(0 = identical today; grows when keyword_rule/manual rows are PROMOTEd — the decision-B expansion)")
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — authoritative planes reproduce the current membership "
          "(registry-valid); the 2.5 DERIVE writer-switch is a no-op gate")
    return 0


if __name__ == "__main__":
    sys.exit(main())
