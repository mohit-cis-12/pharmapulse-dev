"""Re-score every enriched article's priority with the current rule weights.

Run after changing ``priority_rule_weights`` (e.g. via seed_weights.py) so the
feed's High/Medium/Low badges reflect the new tuning. Reconstructs the scoring
inputs from the stored ``ArticleAIAnalysis`` fields and re-runs the hybrid
``score_article`` + keyword-priority floor — no LLM calls.

Run with:  python scripts/backfill_priority.py
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.enrichment import ArticleAIAnalysis, Priority  # noqa: E402
from app.priority import load_weights, max_priority, score_article  # noqa: E402

_KW = {"high": Priority.high, "medium": Priority.medium, "low": Priority.low}


def run() -> None:
    with SessionLocal() as db:
        weights = load_weights(db)
        rows = db.execute(
            select(ArticleAIAnalysis, Article).join(
                Article, Article.id == ArticleAIAnalysis.article_id
            )
        ).all()

        changed = 0
        dist: Counter[str] = Counter()
        for an, art in rows:
            enrichment = {
                "headline": an.headline,
                "summary": an.summary,
                "key_facts": an.key_facts,
                "competitive_implications": an.competitive_implications,
                "event_type": an.event_type,
                "trial_phase": an.trial_phase,
                "companies": an.companies,
                "geography": an.geography,
                "regulatory_body": an.regulatory_body,
                "llm_signal": an.priority_llm_signal.value if an.priority_llm_signal else "low",
                "confidence_score": an.confidence_score,
            }
            scored = score_article(enrichment, feed_topic=art.feed_key, weights=weights)
            kw_floor = _KW.get((art.keyword_priority or "").lower())
            # Keyword priority floors at MEDIUM; only the event score earns HIGH.
            if kw_floor == Priority.high:
                kw_floor = Priority.medium
            new_priority = max_priority(scored["priority"], kw_floor)
            if an.priority != new_priority or an.priority_score != scored["score"]:
                an.priority = new_priority
                an.priority_score = scored["score"]
                changed += 1
            dist[new_priority.value] += 1
        db.commit()

    print(f"backfill_priority: re-scored {len(rows)} analyses, {changed} changed.")
    print("  new distribution: " + ", ".join(f"{k}={dist[k]}" for k in ("high", "medium", "low", "ignore") if dist.get(k)))


if __name__ == "__main__":
    run()
