"""Register drug + company aliases from the master-Excel assets into entity_aliases.

So entity resolution / tagging recognise an asset's code names — e.g. an article
saying "PF-07220060" resolves to "Atirmociclib", "RC48-ADC" to "Disitamab Vedotin".

* PRODUCT aliases: each asset's synonym cluster (from the asset name col A, the
  clinical-trial keyword string col F, and the Google-string asset group) →
  canonical = the first synonym, the rest registered as aliases (entity_type=product).
* COMPANY aliases: company spellings that normalise to the same key (case / spacing /
  corporate-suffix differences, e.g. "AstraZeneca" / "Astra Zeneca") collapse onto the
  most common spelling (entity_type=company). Conservative — it never fuzzy-merges
  distinct names, so genuine typos are left alone and reported, not mis-merged.

Global (entity_aliases is not feed-scoped). Idempotent:
``INSERT ... ON CONFLICT (alias, entity_type) DO NOTHING`` (mirrors seed_entity_aliases.py).

Run:  python scripts/load_entity_aliases_from_assets.py scripts/bc_config/assets.json
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.user import EntityAlias  # noqa: E402

_QUOTED = re.compile(r'"([^"]+)"')
_CORP_SUFFIX = re.compile(
    r"\b(inc|ltd|llc|co|corp|corporation|company|pharma|pharmaceutical|pharmaceuticals|"
    r"therapeutics|biopharmaceutical|biopharmaceuticals|biopharma|biosciences|bioscience|"
    r"biologics|bio|oncology|group|holdings|plc|ag|sa|nv|gmbh|kk|llp|limited)\b",
    re.IGNORECASE,
)


def _split(s: str) -> list[str]:
    return [p.strip() for p in re.split(r"\s*/\s*", s or "") if p.strip()]


def _drug_synonyms(a: dict) -> list[str]:
    """Ordered, de-duplicated synonym list for one asset (canonical first)."""
    syn: list[str] = []
    syn += _split(a.get("asset", ""))
    syn += _split(a.get("ct_keyword_string", ""))
    gs = a.get("google_string", "")
    grp = re.findall(r"\(([^()]*)\)", gs)
    if grp:
        syn += _QUOTED.findall(grp[0])
    seen: set[str] = set()
    out: list[str] = []
    for t in syn:
        t = t.strip()
        k = t.lower()
        if t and k not in seen:
            seen.add(k)
            out.append(t)
    return out


def _company_norm(name: str) -> str:
    n = (name or "").lower()
    n = _CORP_SUFFIX.sub(" ", n)
    n = re.sub(r"[^a-z0-9]+", "", n)
    return n


def load(assets_path: Path) -> int:
    data = json.loads(assets_path.read_text(encoding="utf-8"))
    rows: list[dict] = []

    # ── products ──
    for a in data:
        syn = _drug_synonyms(a)
        if len(syn) < 2:
            continue
        canonical = syn[0]
        for alias in syn[1:]:
            if alias.lower() == canonical.lower():
                continue
            rows.append({"canonical_name": canonical, "alias": alias, "entity_type": "product"})

    # ── companies (conservative normalisation) ──
    companies: list[str] = []
    for a in data:
        companies += [c.strip() for c in re.split(r"\s*/\s*|,", a.get("company", "")) if c.strip()]
    by_norm: dict[str, Counter] = {}
    for c in companies:
        k = _company_norm(c)
        if not k:
            continue
        by_norm.setdefault(k, Counter())[c] += 1
    company_alias_rows = 0
    for k, variants in by_norm.items():
        if len(variants) < 2:
            continue
        canonical = variants.most_common(1)[0][0]
        for v in variants:
            if v != canonical:
                rows.append({"canonical_name": canonical, "alias": v, "entity_type": "company"})
                company_alias_rows += 1

    if not rows:
        print("load_entity_aliases: nothing to insert.")
        return 0

    # de-dup rows on (alias, entity_type) before insert (avoids ON CONFLICT self-collision)
    uniq: dict[tuple, dict] = {}
    for r in rows:
        uniq[(r["alias"].lower(), r["entity_type"])] = r
    rows = list(uniq.values())

    with SessionLocal() as db:
        stmt = pg_insert(EntityAlias).values(rows)
        stmt = stmt.on_conflict_do_nothing(index_elements=["alias", "entity_type"])
        result = db.execute(stmt)
        db.commit()
        inserted = result.rowcount if result.rowcount is not None else 0

    prod = sum(1 for r in rows if r["entity_type"] == "product")
    print(f"load_entity_aliases: prepared {len(rows)} aliases "
          f"({prod} product, {len(rows)-prod} company), {inserted} inserted (rest already present).")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python scripts/load_entity_aliases_from_assets.py <assets.json>")
        raise SystemExit(2)
    raise SystemExit(load(Path(sys.argv[1])))
