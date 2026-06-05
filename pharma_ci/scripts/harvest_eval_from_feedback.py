"""Harvest labeled eval examples from human feedback — close the eval loop.

Mines the ``review_actions`` table for clean human labels:
* approved alerts        → the article is genuinely alert-worthy → relevant=true
* mark-irrelevant rejects → an explicit "not relevant" → relevant=false

Writes them to eval/harvested.jsonl (pre-labeled). A human skims and appends the
good rows to eval/eval_set.jsonl, growing it toward Plan.txt's 200 (CSF #5).

Run:  docker compose exec -T api python scripts/harvest_eval_from_feedback.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.alert import ReviewAction, ReviewActionType  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.enrichment import ArticleAIAnalysis  # noqa: E402


def harvest() -> None:
    out = Path(__file__).resolve().parent.parent / "eval" / "harvested.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    seen: set = set()

    with SessionLocal() as db:
        positives = db.execute(
            select(ReviewAction.article_id)
            .where(ReviewAction.action == ReviewActionType.approve)
            .distinct()
        ).scalars().all()
        negatives = db.execute(
            select(ReviewAction.article_id)
            .where(ReviewAction.action == ReviewActionType.reject,
                   ReviewAction.notes == "marked_irrelevant")
            .distinct()
        ).scalars().all()

        def add(article_id, relevant: bool) -> None:
            if article_id in seen:
                return
            art = db.execute(select(Article).where(Article.id == article_id)).scalars().first()
            if art is None:
                return
            an = db.execute(
                select(ArticleAIAnalysis).where(ArticleAIAnalysis.article_id == article_id)
            ).scalars().first()
            rec = {
                "id": str(art.id),
                "title": art.title or "",
                "body": (art.cleaned_text or "")[:2000],
                "expected_relevant": relevant,
                "source": "feedback",
            }
            if relevant and an and an.event_type:
                rec["expected_event_type"] = an.event_type
                rec["expected_indications"] = list(an.indications or [])
            rows.append(rec)
            seen.add(article_id)

        for aid in positives:
            add(aid, True)
        for aid in negatives:
            add(aid, False)

    with open(out, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")

    pos = sum(1 for r in rows if r["expected_relevant"])
    neg = len(rows) - pos
    print(f"harvest_eval_from_feedback: wrote {len(rows)} labeled examples "
          f"({pos} relevant, {neg} not-relevant) to {out}")


if __name__ == "__main__":
    harvest()
