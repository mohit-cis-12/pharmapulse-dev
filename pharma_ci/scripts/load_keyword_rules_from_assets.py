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

# Excel categorical / common-English values that must NEVER become an asset match term —
# they leak from misaligned rows (e.g. a Priority "High" / ESRm "Yes" landing in asset/company)
# or fragmented descriptive names ("TROP2 CAR-NK Cells" -> "Cells"). A bare common word as an
# asset term matches almost everything and cross-contaminates feeds.
_META_STOP = {
    "high", "medium", "low", "unspecified", "yes", "no", "all comers", "approved",
    "preclinical", "filed", "submitted", "pre-registration", "none", "na", "study",
    "cells", "cell", "therapy", "combination", "vaccine", "molecule", "small molecule",
    "adc", "mab", "trop",
    # 'Absorb'/'Absorb BVS' = Abbott's bioresorbable coronary STENT — leaked into the
    # Novartis/Everolimus google_string from a misaligned paste; as an asset term it
    # word-boundary-matches ordinary English "absorb" and cross-routes cardiology
    # articles into oncology feeds (BC robustness audit 2026-07-03).
    "absorb", "absorb bvs",
}


def _is_asset_like(term: str) -> bool:
    """A token qualifies as a drug-identifier match term: not a meta/common word, and either
    contains a digit/hyphen or is a distinctive word (len >= 6). Bare short common words (High,
    Cells, Yes, TROP) are rejected — they match everything and leak across feeds."""
    tl = term.strip().lower()
    if not tl or tl in _META_STOP:
        return False
    if any(c.isdigit() for c in tl) or "-" in tl:
        return True
    return len(tl) >= 6


def _clean_asset_terms(terms: list[str]) -> list[str]:
    """Drop meta/common-word junk; keep drug identifiers. De-duplicated, order-preserving."""
    seen: set[str] = set()
    out: list[str] = []
    for t in terms:
        t = t.strip()
        if _is_asset_like(t) and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out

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
    """(asset_terms, company_terms) from a ``(A OR B) AND (Co)`` string.

    Paren-AGNOSTIC: extract the QUOTED terms and split asset|company on the first top-level
    ``AND``. Extracting quotes (not parenthesised groups) means a synonym with INTERNAL parens
    like ``"(Z)-endoxifen"`` survives intact (the old group regex matched the inner ``(Z)`` and
    truncated it to ``Z``). Falls back to ``OR``-splitting when a chunk has no quotes."""
    s = (s or "").strip()
    if not s:
        return [], []
    parts = re.split(r"\s+AND\s+", s, maxsplit=1)

    def _toks(chunk: str) -> list[str]:
        q = _QUOTED.findall(chunk)
        return q or [t.strip(" ()") for t in chunk.split(" OR ") if t.strip(" ()")]

    asset = _toks(parts[0])
    company = _toks(parts[1]) if len(parts) > 1 else []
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


def load(feed_key: str, assets_path: Path, *, synthesize_missing: bool, group_by: str,
         owned_by_pack: str | None = None) -> int:
    """Load asset rules into ``feed_key``.

    ``owned_by_pack`` stamps the pack lineage onto every row this call creates or claims. It is
    what makes a later deactivation safe: a row with no owner was written by an analyst (or
    predates provenance) and is never eligible to be retired by a pack.
    """
    feed_key = feed_key.strip().upper()
    data = json.loads(assets_path.read_text(encoding="utf-8"))
    inserted = skipped = no_terms = adopted = reactivated = 0
    with SessionLocal() as db:
        if not is_valid_feed(db, feed_key):
            print(f"load_keyword_rules: {feed_key} is not a registered/enabled feed — register it first.")
            return 2
        # Load the ROWS, not just the slugs. Skipping on slug membership alone made re-applying a
        # pack a no-op that printed success — including for a rule an earlier pack run had
        # deactivated, so the documented "re-apply the pack to roll back" was silently false.
        existing = {
            r.slug: r for r in db.execute(
                select(KeywordRule).where(KeywordRule.feed_key == feed_key)
            ).scalars().all() if r.slug
        }
        existing_slugs = set(existing)
        pos = db.execute(
            select(KeywordRule.position).where(KeywordRule.feed_key == feed_key)
            .order_by(KeywordRule.position.desc()).limit(1)
        ).scalar() or 0

        for a in data:
            asset_terms, company_terms = _parse_google(a.get("google_string", ""))
            if not asset_terms and synthesize_missing:
                asset_terms = _synonyms_from_ct(a.get("ct_keyword_string", "")) or [a.get("asset", "")]
                company_terms = [c.strip() for c in re.split(r"[/,]", a.get("company", "")) if c.strip()]
            # Drop meta/common-word junk (misaligned rows, fragmented names) so a rule never
            # matches on a bare word like "High"/"Cells". A rule with no drug-identifier asset
            # term left is not a real asset → skip it.
            asset_terms = _clean_asset_terms(asset_terms)
            if not asset_terms:
                no_terms += 1
                continue

            # Slug is derived from the unique asset NAME (col A) so it is stable
            # per asset across re-runs and collision-free.
            #
            # An EXPLICIT slug wins when the file carries one. `export_indication_pack.py` writes
            # the live slug into each entry so a pack exported from a feed can be re-applied to
            # that same feed and own the rows it already owns. Deriving instead would mint a NEW
            # slug from the asset name — and the existing rows were slugged from the ORIGINAL
            # workbook's column A, which the terms no longer contain ("BMS (co-only)" is nowhere
            # in `{"asset": [...], "company": ["BMS"]}`). Every row would then look new, the pack
            # would duplicate the feed instead of describing it, and rollback-by-slug-set would
            # have nothing to match.
            slug = (a.get("slug") or "").strip() or _slugify(a.get("asset") or asset_terms[0])
            if slug in existing_slugs:
                # The pack declares this rule, so the pack owns it — claim it if unclaimed, which
                # is what `--adopt` relies on to establish provenance for rows that predate it.
                row = existing[slug]
                if owned_by_pack and not row.owned_by_pack:
                    row.owned_by_pack = owned_by_pack
                    adopted += 1
                # ADOPT, don't blindly skip: a rule this pack lineage previously deactivated comes
                # back when the pack declares it again. `deactivated_by_run IS NULL` on an inactive
                # row means a HUMAN switched it off, and that decision is never overridden here.
                if not row.active and row.deactivated_by_run is not None:
                    row.active = True
                    row.deactivated_by_run = None
                    reactivated += 1
                else:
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
                owned_by_pack=owned_by_pack,
            ))
            inserted += 1
        db.commit()
    # Invalidate the cached rules_by_feed (app.keyword_rules) so string-routing sees the new rules.
    from app.indications import bump_registry_version
    bump_registry_version()
    print(f"load_keyword_rules: feed {feed_key} — inserted {inserted}, skipped {skipped} existing, "
          f"{no_terms} asset(s) with no usable terms.")
    if adopted or reactivated:
        print(f"load_keyword_rules: claimed {adopted} existing row(s) for pack "
              f"{owned_by_pack!r}, reactivated {reactivated} previously retired by a pack.")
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
    ap.add_argument("--owned-by-pack", default=None,
                    help="stamp this pack lineage on every row created or claimed. Required "
                         "before those rows can ever be retired by a deactivation run — an "
                         "unowned row is assumed to be an analyst's and is never touched.")
    args = ap.parse_args()
    return load(args.feed_key, Path(args.assets_json),
                synthesize_missing=args.synthesize_missing, group_by=args.group_by,
                owned_by_pack=args.owned_by_pack)


if __name__ == "__main__":
    raise SystemExit(main())
