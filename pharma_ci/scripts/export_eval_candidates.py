"""Export real articles for human labeling — grow the eval set toward 200.

Pulls the most recent processed articles into eval/candidates.jsonl with the
``expected_*`` fields blank. A human fills them in, sanity-checks, and appends
the good ones to eval/eval_set.jsonl (Plan.txt: "human feedback loop -> eval
set growth").

Run:  docker compose exec -T api python scripts/export_eval_candidates.py
Env:  N (default 50)
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.article import Article, ArticleStatus  # noqa: E402

N = int(os.environ.get("N", "50"))


def main() -> None:
    out = Path(__file__).resolve().parent.parent / "eval" / "candidates.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)

    with SessionLocal() as db:
        rows = db.execute(
            select(Article)
            .where(Article.status == ArticleStatus.processed)
            .order_by(Article.created_at.desc())
            .limit(N)
        ).scalars().all()

    with open(out, "w", encoding="utf-8") as fh:
        for a in rows:
            fh.write(json.dumps({
                "id": str(a.id),
                "title": a.title or "",
                "body": (a.cleaned_text or "")[:2000],
                "expected_relevant": None,
                "expected_event_type": None,
                "expected_indications": [],
                "note": "LABEL ME — set expected_* by hand, then move good rows into eval_set.jsonl",
            }) + "\n")

    print(f"export_eval_candidates: wrote {len(rows)} candidates to {out}")


if __name__ == "__main__":
    main()
