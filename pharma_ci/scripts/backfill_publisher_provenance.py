"""Fix publisher provenance for link-out articles.

A listing/scrapy source that links out to another site (e.g. a company events
page linking a *different* firm's press release) previously stamped the monitored
source's name as the publisher. Re-attribute those to the article's own domain.

Only touches articles whose URL is on a different site than their source — safe
and idempotent. Run with:  python scripts/backfill_publisher_provenance.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.source import Source  # noqa: E402
from app.outlet import resolve_publisher, same_site  # noqa: E402


def run() -> None:
    with SessionLocal() as db:
        rows = db.execute(
            select(Article, Source).join(Source, Source.id == Article.source_id)
        ).all()
        fixed = 0
        for art, src in rows:
            if art.url and src.url and not same_site(art.url, src.url):
                new_pub = resolve_publisher(art.url, src.url, src.name)
                if new_pub and new_pub != art.publisher:
                    art.publisher = new_pub
                    fixed += 1
        db.commit()
        print(f"backfill_publisher_provenance: re-attributed {fixed} link-out article(s).")


if __name__ == "__main__":
    run()
