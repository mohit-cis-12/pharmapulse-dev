"""Backfill indication provenance + content-first reassignment (S012).

Controlled migration — NOT in the init chain. For every analysis row:

* content_indications non-empty and different from indications → the article
  was mislabeled by the old feed-key override: reassign
  ``indications = content_indications``, ``indication_source = 'content'``.
* content_indications non-empty and equal → already correct: just stamp
  ``indication_source = 'content'``.
* content_indications empty → keep the feed-stamped value as the prior:
  ``indication_source = 'feed_prior'`` + record ``feed_prior``.

Idempotent: a second run relabels 0 rows (rows already stamped are skipped).
Prints the mislabel count — the headline number S012 asks for.

Run with:  python scripts/backfill_indication_provenance.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.enrichment import ArticleAIAnalysis  # noqa: E402

_BATCH = 500


def backfill() -> None:
    relabeled = kept_content = feed_prior = skipped = total = 0
    with SessionLocal() as db:
        rows = db.execute(select(ArticleAIAnalysis)).scalars()
        for an in rows:
            total += 1
            # Already stamped by the new pipeline or a prior run — leave alone.
            if an.indication_confidence is not None:
                skipped += 1
                continue
            content = [i for i in (an.content_indications or []) if i]
            current = [i for i in (an.indications or []) if i]
            if content:
                if sorted(content) != sorted(current):
                    an.indications = content
                    relabeled += 1
                else:
                    kept_content += 1
                an.indication_source = "content"
                an.indication_confidence = float(an.confidence_score or 0.7)
            else:
                an.indication_source = "feed_prior"
                an.indication_confidence = 0.3
                an.feed_prior = current[0] if current else None
                feed_prior += 1
            if total % _BATCH == 0:
                db.commit()
        db.commit()
    print(
        "backfill_indication_provenance: "
        f"total={total} relabeled(mislabel-fix)={relabeled} "
        f"content-confirmed={kept_content} feed-prior-kept={feed_prior} "
        f"already-stamped={skipped}"
    )


if __name__ == "__main__":
    backfill()
