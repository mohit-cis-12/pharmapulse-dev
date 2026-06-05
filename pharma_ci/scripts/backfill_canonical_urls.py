"""Re-resolve Google News redirect URLs for articles missing ``canonical_url``.

Existing articles in the database may have a Google News redirect URL stored in
``Article.url`` (and ``canonical_url IS NULL``) because the original pipeline
threw away the resolved publisher URL. This script walks every such article,
calls ``crawler.fetcher.resolve_url`` to decode the redirect, and writes the
publisher URL back to both ``url`` and ``canonical_url``.

Safe to re-run — only touches rows where ``canonical_url`` is NULL, and skips
URLs the decoder can't resolve.

Run with:
    docker compose exec api python scripts/backfill_canonical_urls.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

# Allow running as a plain script (python scripts/backfill_canonical_urls.py).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.article import Article  # noqa: E402
from crawler.fetcher import resolve_url  # noqa: E402


def main() -> None:
    db = SessionLocal()
    try:
        rows = (
            db.execute(select(Article).where(Article.canonical_url.is_(None)))
            .scalars()
            .all()
        )
        total = len(rows)
        print(f"Resolving {total} article URLs...")
        fixed = 0
        skipped = 0
        for i, art in enumerate(rows, 1):
            try:
                resolved = resolve_url(art.url)
            except Exception as exc:  # noqa: BLE001
                print(f"  [{i}/{total}] skip {art.id}: {exc}")
                skipped += 1
                continue
            if resolved and resolved != art.url and resolved.startswith("http"):
                art.canonical_url = resolved
                art.url = resolved
                fixed += 1
            else:
                skipped += 1
            # Commit in small batches so a crash doesn't lose all progress.
            if i % 25 == 0:
                db.commit()
                print(f"  [{i}/{total}] checkpoint — fixed={fixed} skipped={skipped}")
            # Gentle pacing so we don't trip Google's rate-limit during the
            # backfill itself.
            time.sleep(0.5)
        db.commit()
        print(f"Backfill complete: fixed={fixed} skipped={skipped} of {total}.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
