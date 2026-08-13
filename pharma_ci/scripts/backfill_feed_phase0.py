"""Backfill the Phase-0 columns for existing articles.

For every feed article: set event_date (= published_at or scraped_at),
content_type + source_tier (from the URL), and on its AI analysis set subject_match.

KNOWN ISSUE, not fixed here — this script is wired into the compose init chain, so it runs on
EVERY deploy over the whole corpus with no already-done guard, and two of its writes contradict
what enrichment deliberately did:
  * `event_date = published_at or scraped_at` overwrites enrichment's deliberate NULL for an
    undated article. event_date is the feed's ONLY sort key, so every undated row gains a
    synthetic date and rises in the feed.
  * `content_type = derive_content_type(url)` clobbers the SHIP `event_capture` passthrough that
    enrichment sets for a CI-Scientists-Live capture.
Both predate the priority/alert rework and are left alone on purpose so this change stays
reviewable; fix them in their own commit.

subject_match heuristic (the cleanup that demotes off-topic CT.gov trials
without a hardcoded blocklist):
  * news rows  -> True (they came from topical keyword-rule queries)
  * trial rows -> True only if an indication phrase for that feed appears in the
    title, OR the LLM tagged the feed_key in its indications. Otherwise False
    (e.g. a semaglutide-for-PAD or tirzepatide-for-menopause trial in MASH, or a
    myeloma trial that merely excludes "alcohol abuse" in AUD).

On a fresh database there are no rows yet, so this is a safe no-op.

Run with:  python scripts/backfill_feed_phase0.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.materiality import (  # noqa: E402
    derive_content_type,
    derive_source_tier,
    is_subject,
)
from app.models.article import Article  # noqa: E402
from app.models.enrichment import ArticleAIAnalysis  # noqa: E402


def run() -> None:
    updated_articles = 0
    updated_analysis = 0
    with SessionLocal() as db:
        rows = db.execute(
            select(Article, ArticleAIAnalysis)
            .outerjoin(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
            .where(Article.feed_key.isnot(None))
        ).all()
        from crawler.spiders.rss_spider import clean_title

        for art, an in rows:
            # Repair any leaked template markup already in the DB — both the
            # article title and the AI headline (which copied the raw title).
            if art.title and "{{" in art.title:
                art.title = clean_title(art.title)
            if an is not None and an.headline and "{{" in an.headline:
                an.headline = clean_title(an.headline)
            ctype = derive_content_type(art.url)
            art.content_type = ctype
            art.source_tier = derive_source_tier(art.url, art.publisher)
            art.event_date = art.published_at or art.scraped_at
            updated_articles += 1
            if an is not None:
                # subject_match only. The materiality re-score that used to follow is gone
                # with the column; the band is the analyst's and no bulk pass may touch it.
                # Pass the SAME evidence the enrich path passes. This script runs in the init
                # chain on every deploy, so calling it with body=None/word_count=None would let a
                # bulk pass judge the whole corpus on weaker evidence than the live path did and
                # silently re-classify articles as mention-only — a stricter verdict reached only
                # because the caller withheld the text.
                an.subject_match = is_subject(
                    db, art.feed_key or "", ctype, art.title, an.indications,
                    body=(art.cleaned_text_en or art.cleaned_text),
                    word_count=art.word_count,
                )
                updated_analysis += 1
        db.commit()
    print(
        f"backfill_feed_phase0: {updated_articles} articles, "
        f"{updated_analysis} analyses updated."
    )


if __name__ == "__main__":
    run()
