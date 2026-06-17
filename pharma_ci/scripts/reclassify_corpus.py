"""Re-classify the whole article corpus's feed membership from the CURRENT registry
content vocabulary — so existing articles get the right ``article_feeds.is_content``
after an indication's keyword_terms / ontology binding changed (e.g. onboarding BC_HRP).

For each enriched article it re-runs the content classifier ``tag_indications`` (registry
keyword scan + ontology) and PROMOTES the result with ``promote_article_feeds`` — the same
authoritative is_content writer the per-article enrich uses (the mechanism-#2 carve-out):
  - content feeds  -> is_content=true (UPSERT, creating the row if missing),
  - feeds no longer content -> is_content=false (DEMOTE),
  - stale content_scan rows -> deleted; surfacing (source_crawl/keyword_rule) rows survive demoted.
It then caches ``content_indications`` to the CONTENT subset (about-ness), matching the
content-qualified feed display.

Idempotent (promote UPSERTs by (article_id, feed_key)); safe to re-run. Commits in batches.

Run:  python scripts/reclassify_corpus.py [--limit N]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import String, bindparam, text  # noqa: E402
from sqlalchemy.dialects.postgresql import ARRAY  # noqa: E402

from app import materiality  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.membership import content_feed_keys_for, promote_article_feeds  # noqa: E402

_CACHE = text(
    "UPDATE article_ai_analysis SET content_indications = :tags WHERE article_id = :aid"
).bindparams(bindparam("tags", type_=ARRAY(String)))


def run(limit: int | None = None, batch: int = 200) -> int:
    with SessionLocal() as db:
        q = ("SELECT a.article_id AS aid, art.title AS title, art.cleaned_text AS body "
             "FROM article_ai_analysis a JOIN articles art ON art.id = a.article_id "
             "ORDER BY a.article_id")
        if limit:
            q += f" LIMIT {int(limit)}"
        corpus = db.execute(text(q)).mappings().all()
        n = 0
        for row in corpus:
            tags = materiality.tag_indications(db, row["title"], row["body"])
            promote_article_feeds(db, row["aid"], tags)
            content = content_feed_keys_for(db, row["aid"])
            db.execute(_CACHE, {"tags": content, "aid": str(row["aid"])})
            n += 1
            if n % batch == 0:
                db.commit()
                print(f"  …{n} re-classified")
        db.commit()
    print(f"reclassify_corpus: re-classified {n} article(s).")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()
    return run(limit=args.limit)


if __name__ == "__main__":
    raise SystemExit(main())
