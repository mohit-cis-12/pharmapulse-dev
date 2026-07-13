"""Prune incidental (boilerplate/nav) cross-feed content memberships.

Reverses the leak fixed in ``materiality.content_indications`` (subject-gate): a
scraped article carries the publisher's global nav — a health-news menu listing
"Breast Cancer" alongside every therapy area — inside ``cleaned_text``, so the old
pure keyword scan read that lone nav mention as about-ness and PROMOTEd a
``content_scan`` membership (e.g. a MASH-subject article onto the BC feed). Those
stale rows already exist in ``article_feeds`` and, with ``INGEST_NM_EXPAND`` on, are
what surfaces the off-topic item in the wrong feed.

For every article that has a ``content_scan`` content membership, this recomputes the
corrected ``content_indications`` (title + cleaned_text) and DELETEs any
``content_scan`` ``is_content`` row whose feed is no longer in that corrected set.
Surfacing rows (``keyword_rule`` / ``source_crawl``) are never touched — the article
still shows in the feed that actually surfaced it. The derived
``ArticleAIAnalysis.content_indications`` cache is refreshed from the surviving
content memberships so the landscape / analytics counts agree.

Idempotent (a plain recompute); a second run is a no-op. Dry-run by default — pass
``--apply`` to commit.

Run with:  python scripts/backfill_prune_incidental_membership.py [--apply]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app import indications as _ind  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.materiality import content_indications  # noqa: E402
from app.membership import content_feed_keys_for  # noqa: E402
from app.query_builder import _term_pattern  # noqa: E402


def _keyword_candidates(db, title: str | None, text_: str | None) -> set[str]:
    """Enabled feeds whose keyword vocabulary matches title+body — the pre-subject-gate
    ``content_indications`` behaviour. The gate's effect is exactly
    ``candidates - content_indications``, so pruning only that difference touches ONLY
    rows the gate newly drops (a genuine keyword hit demoted as incidental) — never a
    non-English / LLM / ontology / string-routed membership the keyword scan never
    produced, and never a stale phantom row (feed that no longer matches at all)."""
    hay = f"{title or ''} {text_ or ''}"
    out: set[str] = set()
    for k in _ind.get_enabled_keys(db):
        terms = [t for t in _ind.keyword_terms_for(db, k) if t and len(t) >= 4]
        if any(_term_pattern(t).search(hay) for t in terms):
            out.add(k)
    return out


def run(apply: bool) -> None:
    pruned = 0
    touched = 0
    by_feed: dict[str, int] = {}
    with SessionLocal() as db:
        # Only articles carrying a content-origin membership can hold this leak.
        rows = db.execute(
            text(
                "SELECT DISTINCT a.id, a.title, coalesce(a.cleaned_text, '') "
                "FROM article_feeds af JOIN articles a ON a.id = af.article_id "
                "WHERE af.routing_basis = 'content_scan' AND af.is_content"
            )
        ).all()
        for aid, title, body in rows:
            gated = set(content_indications(db, title, body))
            candidates = _keyword_candidates(db, title, body)
            gate_pruned = candidates - gated  # feeds the subject-gate specifically drops
            # content_scan content rows the gate now demotes (and only those).
            existing = db.execute(
                text(
                    "SELECT feed_key FROM article_feeds "
                    "WHERE article_id = :aid AND routing_basis = 'content_scan' AND is_content"
                ),
                {"aid": str(aid)},
            ).scalars().all()
            drop = [fk for fk in existing if fk in gate_pruned]
            if not drop:
                continue
            touched += 1
            for fk in drop:
                by_feed[fk] = by_feed.get(fk, 0) + 1
                pruned += 1
            if apply:
                db.execute(
                    text(
                        "DELETE FROM article_feeds WHERE article_id = :aid "
                        "AND routing_basis = 'content_scan' AND is_content "
                        "AND feed_key = ANY(CAST(:drop AS text[]))"
                    ),
                    {"aid": str(aid), "drop": drop},
                )
                # Refresh the derived content_indications cache from surviving members.
                survivors = content_feed_keys_for(db, aid)
                db.execute(
                    text(
                        "UPDATE article_ai_analysis SET content_indications = CAST(:c AS text[]) "
                        "WHERE article_id = :aid"
                    ),
                    {"aid": str(aid), "c": survivors},
                )
            else:
                print(f"  {str(aid)[:8]} {(title or '')[:60]!r} drop={drop} keep={sorted(gated)}")
        if apply:
            db.commit()
    dist = ", ".join(f"{k}={v}" for k, v in sorted(by_feed.items())) or "none"
    verb = "pruned" if apply else "WOULD prune (dry-run; pass --apply)"
    print(f"backfill_prune_incidental_membership: {verb} {pruned} memberships "
          f"across {touched} articles. [{dist}]")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="commit changes (default: dry-run)")
    run(ap.parse_args().apply)
