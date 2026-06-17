"""Set a feed's content-classification vocabulary (therapy_areas.keyword_terms) and,
optionally, bind its disease-ontology term — the two signals app.materiality.tag_indications
uses to decide which feed an article is ABOUT (drives article_feeds.is_content / routing).

keyword_terms is read by content_indications() as a lowercase substring scan of article
title+body; ontology_term_id lets the LLM's free-text disease labels resolve to this feed.

Both are normal, analyst-editable registry columns (Admin -> Indications). This loader just
bootstraps them from a plain terms file; nothing indication-specific is hardcoded here.

Run:
  python scripts/set_feed_keyword_terms.py BC_HRP scripts/bc_config/bc_keyword_terms.txt \
         --ontology-label "breast cancer"
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.indications import bump_registry_version, is_valid_feed  # noqa: E402
from app.models.therapy_area import TherapyArea  # noqa: E402


def _read_terms(path: Path) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        t = raw.strip()
        if not t or t.startswith("#"):
            continue
        k = t.lower()
        if k not in seen:
            seen.add(k)
            out.append(t.lower())
    return out


def run(feed_key: str, terms_path: Path, ontology_label: str | None) -> int:
    feed_key = feed_key.strip().upper()
    terms = _read_terms(terms_path)
    if not terms:
        print("set_feed_keyword_terms: no terms read.")
        return 2
    with SessionLocal() as db:
        if not is_valid_feed(db, feed_key):
            print(f"set_feed_keyword_terms: {feed_key} is not a registered/enabled feed.")
            return 2
        ta = db.execute(select(TherapyArea).where(TherapyArea.key == feed_key)).scalar_one()
        ta.keyword_terms = terms
        bound = None
        if ontology_label:
            row = db.execute(
                text_label(ontology_label)
            ).first()
            if row:
                ta.ontology_term_id = row[0]
                bound = row[1]
            else:
                print(f"  (no ontology_terms row matching label {ontology_label!r}; left unbound)")
        db.commit()
    bump_registry_version()
    print(f"set_feed_keyword_terms: {feed_key} keyword_terms={len(terms)} term(s)"
          + (f"; ontology bound to '{bound}'." if bound else "."))
    return 0


def text_label(label: str):
    """A SELECT for the indication-dimension ontology term whose canonical_label matches (case-insensitive)."""
    from sqlalchemy import text
    return text(
        "SELECT id, canonical_label FROM ontology_terms "
        "WHERE dimension='indication' AND lower(canonical_label)=lower(:l) "
        "AND status='active' ORDER BY version DESC LIMIT 1"
    ).bindparams(l=label)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("feed_key")
    ap.add_argument("terms_file")
    ap.add_argument("--ontology-label", default=None,
                    help="bind ontology_term_id to the indication term with this canonical_label")
    args = ap.parse_args()
    return run(args.feed_key, Path(args.terms_file), args.ontology_label)


if __name__ == "__main__":
    raise SystemExit(main())
