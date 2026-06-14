"""P2 zero-diff GATE (build-order 2.5 prerequisite) — proves the authoritative membership
planes reproduce today's derived columns, so flipping the writer is a no-op.

Before the N1.05 DERIVE step makes ``article_feeds`` the sole source of
``ArticleAIAnalysis.content_indications[]`` (and ``trial_indications`` the source of the
trial scalar), we must prove the planes already AGREE with the current columns on the
registry-valid membership. If this gate is green, the writer switch (2.5) changes nothing
observable for current reads (it only drops any non-registry keys, an intentional cleanup).
This test must stay green through 2.4 PROMOTE and gate 2.5 DERIVE.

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
_ARTICLE_GATE = text("""
WITH derived AS (
  SELECT article_id, array_agg(DISTINCT feed_key ORDER BY feed_key) AS keys
  FROM article_feeds GROUP BY article_id
),
current_valid AS (
  SELECT a.article_id,
         array_agg(DISTINCT ind ORDER BY ind) AS keys
  FROM article_ai_analysis a
  CROSS JOIN LATERAL unnest(a.content_indications) AS ind
  JOIN therapy_areas ta ON ta.key = ind
  WHERE a.content_indications IS NOT NULL AND a.article_id IS NOT NULL
  GROUP BY a.article_id
)
SELECT count(*) FROM derived d
FULL OUTER JOIN current_valid c ON d.article_id = c.article_id
WHERE COALESCE(d.keys, '{}') IS DISTINCT FROM COALESCE(c.keys, '{}')
""")

# Informational: raw diff (incl. non-registry content_indications entries the plane drops).
_ARTICLE_RAW = text("""
WITH derived AS (
  SELECT article_id, array_agg(DISTINCT feed_key ORDER BY feed_key) AS keys
  FROM article_feeds GROUP BY article_id
),
current_raw AS (
  SELECT a.article_id, array_agg(DISTINCT ind ORDER BY ind) AS keys
  FROM article_ai_analysis a
  CROSS JOIN LATERAL unnest(a.content_indications) AS ind
  WHERE a.content_indications IS NOT NULL AND a.article_id IS NOT NULL
  GROUP BY a.article_id
)
SELECT count(*) FROM derived d
FULL OUTER JOIN current_raw c ON d.article_id = c.article_id
WHERE COALESCE(d.keys, '{}') IS DISTINCT FROM COALESCE(c.keys, '{}')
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

        check("ARTICLE zero-diff: article_feeds == content_indications ∩ registry (gate)",
              art_gate == 0, f"{art_gate} articles differ")
        check("TRIAL zero-diff: every landscape indication is in trial_indications (gate)",
              trial_gate == 0, f"{trial_gate} trials differ")
        # Not a gate, just visibility: any raw diff must be ONLY non-registry array entries.
        print(f"  [INFO] article raw-diff (incl. non-registry entries the plane drops): {art_raw}")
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
