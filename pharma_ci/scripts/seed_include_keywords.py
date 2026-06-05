"""Seed per-feed required-topic (include) keywords + backfill-clean old noise.

The include-keyword list is now a REQUIRED topic gate in every ingestion path:
an article is kept only if its title/summary contains at least one of these
terms (ClinicalTrials.gov sources are exempt — they're query-pinned). This
drops off-topic therapeutic-area news (oncology, cardiology, …) that broad
health newswires pull into a feed.

Two actions, both idempotent:
1. Set the include list on each FeedFilterConfig **only if it's currently
   empty** (never overwrites the user's own edits).
2. Backfill: re-apply the gate to existing ``processed`` articles — any that
   don't contain a required term are set to ``filtered_out`` so the feed is
   cleaned immediately (pure keyword check, no LLM cost). CT.gov articles are
   left alone.

Run with:  python scripts/seed_include_keywords.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.filtering import has_included_keyword  # noqa: E402
from app.models.article import Article, ArticleStatus  # noqa: E402
from app.models.feed_filter import FeedFilterConfig  # noqa: E402

INCLUDE: dict[str, list[str]] = {
    "MASH": [
        # disease
        "MASH", "MASLD", "NASH", "NAFLD", "steatohepatitis", "fatty liver",
        "steatotic liver", "liver fibrosis", "hepatic fibrosis", "cirrhosis",
        "hepatology", "liver disease",
        # assets
        "resmetirom", "Rezdiffra", "efruxifermin", "pegozafermin", "survodutide",
        "lanifibranor", "semaglutide", "Wegovy", "Ozempic", "tirzepatide",
        "Zepbound", "Mounjaro", "denifanstat", "miricorilant", "efinopegdutide",
        "cilofexor", "retatrutide", "VK2809", "efocipegtrutide", "pemvidutide",
        "mazdutide", "pegbelfermin", "aldafermin",
        # tracked companies
        "Madrigal", "Akero", "89bio", "Viking Therapeutics", "Inventiva",
        "GENFIT", "Boehringer", "Novo Nordisk", "Eli Lilly", "Sagimet",
        "Galectin", "Altimmune", "Corcept", "Hepion", "Terns",
        # congresses
        "EASL", "AASLD",
    ],
    "AUD": [
        "alcohol use disorder", "AUD", "alcohol dependence", "alcohol abuse",
        "alcoholism", "alcohol misuse", "heavy drinking", "alcohol consumption",
        "alcohol craving", "naltrexone", "acamprosate", "disulfiram",
        "nalmefene", "topiramate", "baclofen", "alcohol-related disorders",
    ],
    "ALD": [
        "alcoholic hepatitis", "alcohol-associated liver", "alcohol associated liver",
        "alcoholic liver", "ALD", "alcoholic steatohepatitis", "alcohol-related liver",
        "alcoholic cirrhosis", "alcoholic fatty liver", "steatotic liver disease",
    ],
}


def _is_ct(url: str) -> bool:
    return "clinicaltrials.gov" in (url or "")


def run() -> None:
    set_count = 0
    cleaned = 0
    with SessionLocal() as db:
        for feed, terms in INCLUDE.items():
            row = db.get(FeedFilterConfig, feed)
            if row is None:
                row = FeedFilterConfig(feed_key=feed)
                db.add(row)
            # Only seed when empty — never clobber the user's own list.
            if not (row.include_keywords or []):
                row.include_keywords = list(terms)
                set_count += 1
            db.commit()

            active = list(row.include_keywords or [])
            if not active:
                continue

            # Backfill: hide already-ingested processed articles that don't
            # contain a required term (skip CT.gov — query-pinned).
            arts = db.execute(
                select(Article).where(
                    Article.feed_key == feed,
                    Article.status == ArticleStatus.processed,
                )
            ).scalars().all()
            for a in arts:
                if _is_ct(a.url):
                    continue
                text = f"{a.title or ''} {a.cleaned_text or ''}"
                if not has_included_keyword(text, active):
                    a.status = ArticleStatus.filtered_out
                    cleaned += 1
            db.commit()

    print(
        f"seed_include_keywords: set include list on {set_count} feed(s); "
        f"backfill filtered_out {cleaned} off-topic article(s)."
    )


if __name__ == "__main__":
    run()
