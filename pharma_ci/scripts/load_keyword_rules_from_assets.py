"""Load per-asset KeywordRules for a feed from the extracted master-Excel assets.

Each asset's Google-Alerts boolean string (``("A" OR "B" …) AND ("Company")``) maps
1:1 onto a ``KeywordRule``: the first parenthesised OR-group becomes the ``asset``
column, the remaining group(s) become the ``company`` column, and the asset's
Excel priority (High/Medium/Low/Unspecified) becomes the rule ``priority``. The
rule then both (a) compiles to a Google-News RSS monitor (app.query_builder) and
(b) tags incoming RSS articles (app.query_builder.match_entry_to_rules) — so this
reproduces the analyst's Google Alerts inside the platform, editable afterwards in
the Manage Keywords UI.

Input is ``assets.json`` (extracted from the Excel by hand-off, plain JSON so no
openpyxl is needed in the baked container). Feed is validated against the live
registry — nothing indication-hardcoded.

Idempotent: keyed on a stable per-asset ``slug``; an existing rule for that slug is
left untouched (never clobbers an analyst's edits), so re-running only adds new ones.

``--synthesize-missing`` also creates a rule for assets that have NO Google string,
built from the clinical-trial keyword synonyms (col F) + company.

Run:  python scripts/load_keyword_rules_from_assets.py BC_HRP scripts/bc_config/assets.json [--synthesize-missing] [--group-by moa|priority|none]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.indications import is_valid_feed  # noqa: E402
from app.models.feed_config import KeywordRule  # noqa: E402

# Excel priority -> KeywordRule.priority. 'Unspecified' -> medium (the model/seed
# default) so unlabeled assets still clear the alert floor (>= medium) rather than
# being silently buried below explicitly-Low assets.
_PRIORITY = {"high": "high", "medium": "medium", "low": "low", "unspecified": "medium"}
_QUOTED = re.compile(r'"([^"]+)"')
_GROUP = re.compile(r"\(([^()]*)\)")

# 4 competition categories for HR+/HER2- breast cancer, matched on MoA text.
# group_no ties a rule to the feed's FeedCompetitionGroup of the same number.
_MOA_GROUP = [
    (1, ("cdk",)),                                   # CDK4/6, CDK2, CDK4 inhibitors
    (2, ("serd", "serm", "estrogen", "er ", "esr", "aromatase", "sarm")),  # endocrine / ER-directed
    (3, ("pi3k", "akt", "mtor", "pten")),            # PI3K/AKT/mTOR pathway
    (4, ()),                                          # everything else (ADC/anti-HER2/PARP/…)
]


def _slugify(text: str, prefix: str = "asset") -> str:
    """Deterministic, collision-free per-asset slug (stable across re-runs).

    A 6-char hash of the full asset name guarantees two different assets never
    collide on a truncated base, while the same asset always yields the same slug
    (so the loader is idempotent on slug)."""
    base = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40] or "x"
    h = hashlib.md5((text or "").encode("utf-8")).hexdigest()[:6]
    return f"{prefix}-{base}-{h}"


def _parse_google(s: str) -> tuple[list[str], list[str]]:
    """(asset_terms, company_terms) from a `(A OR B) AND (Co)` string.

    Falls back to a parenthesis-free form (``"A" OR "B" AND "Co"``) by splitting on
    the first top-level ``AND`` — covers the handful of rows missing their parens."""
    groups = _GROUP.findall(s or "")
    if not groups:
        parts = re.split(r"\s+AND\s+", s or "", maxsplit=1)
        asset = _QUOTED.findall(parts[0]) or [t.strip() for t in parts[0].split(" OR ") if t.strip()]
        company = _QUOTED.findall(parts[1]) if len(parts) > 1 else []
        return asset, company
    asset = _QUOTED.findall(groups[0]) or [t.strip() for t in groups[0].split(" OR ") if t.strip()]
    company: list[str] = []
    for g in groups[1:]:
        company += _QUOTED.findall(g) or [t.strip() for t in g.split(" OR ") if t.strip()]
    return asset, company


def _synonyms_from_ct(s: str) -> list[str]:
    """Asset synonyms from the slash-separated clinical-trial keyword string (col F)."""
    return [p.strip() for p in re.split(r"\s*/\s*", s or "") if p.strip()]


def _group_no(asset: dict, mode: str) -> int:
    if mode == "priority":
        return {"high": 1, "medium": 2, "low": 3, "unspecified": 4}.get(
            (asset.get("priority") or "").lower(), 4)
    if mode == "moa":
        moa = (asset.get("moa") or "").lower()
        for gno, hints in _MOA_GROUP:
            if hints and any(h in moa for h in hints):
                return gno
        return 4
    return 1


def load(feed_key: str, assets_path: Path, *, synthesize_missing: bool, group_by: str) -> int:
    feed_key = feed_key.strip().upper()
    data = json.loads(assets_path.read_text(encoding="utf-8"))
    inserted = skipped = no_terms = 0
    with SessionLocal() as db:
        if not is_valid_feed(db, feed_key):
            print(f"load_keyword_rules: {feed_key} is not a registered/enabled feed — register it first.")
            return 2
        existing_slugs = {
            s for s in db.execute(
                select(KeywordRule.slug).where(KeywordRule.feed_key == feed_key)
            ).scalars().all() if s
        }
        pos = db.execute(
            select(KeywordRule.position).where(KeywordRule.feed_key == feed_key)
            .order_by(KeywordRule.position.desc()).limit(1)
        ).scalar() or 0

        for a in data:
            asset_terms, company_terms = _parse_google(a.get("google_string", ""))
            if not asset_terms and synthesize_missing:
                asset_terms = _synonyms_from_ct(a.get("ct_keyword_string", "")) or [a.get("asset", "")]
                company_terms = [c.strip() for c in re.split(r"[/,]", a.get("company", "")) if c.strip()]
            if not asset_terms:
                no_terms += 1
                continue

            # Slug is derived from the unique asset NAME (col A) so it is stable
            # per asset across re-runs and collision-free.
            slug = _slugify(a.get("asset") or asset_terms[0])
            if slug in existing_slugs:
                skipped += 1
                continue
            existing_slugs.add(slug)

            terms: dict[str, list[str]] = {"asset": asset_terms}
            if company_terms:
                terms["company"] = company_terms
            pos += 1
            db.add(KeywordRule(
                feed_key=feed_key,
                tab="asset",
                terms=terms,
                priority=_PRIORITY.get((a.get("priority") or "").lower(), "medium"),
                group_no=_group_no(a, group_by),
                position=pos,
                slug=slug,
            ))
            inserted += 1
        db.commit()
    print(f"load_keyword_rules: feed {feed_key} — inserted {inserted}, skipped {skipped} existing, "
          f"{no_terms} asset(s) with no usable terms.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("feed_key")
    ap.add_argument("assets_json")
    ap.add_argument("--synthesize-missing", action="store_true",
                    help="also create rules for assets lacking a Google string (from CT synonyms)")
    ap.add_argument("--group-by", choices=["moa", "priority", "none"], default="none",
                    help="how to assign group_no (1-4 competition category); default none=1, "
                         "refine after competition groups exist")
    args = ap.parse_args()
    return load(args.feed_key, Path(args.assets_json),
                synthesize_missing=args.synthesize_missing, group_by=args.group_by)


if __name__ == "__main__":
    raise SystemExit(main())
