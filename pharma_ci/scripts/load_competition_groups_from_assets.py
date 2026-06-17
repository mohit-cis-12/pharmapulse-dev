"""Build a feed's 4 competition groups COMPANY-FIRST from the master-Excel assets, and
align each keyword rule's group_no to its company's group.

The data-driven CT.gov-sponsor suggester skews academic (NCI/MSKCC dominate breast-cancer
trial sponsorship); the real competitive set is the Excel's companies. This buckets them:
  group 2 = Large pharma            (a global big-pharma name list)
  group 1 = Key competitors         (companies with a HIGH-priority asset, not large pharma)
  group 3 = Emerging / other        (the remaining companies)
  group 4 = Adjacent / diagnostics  (reserved for manual curation)
A company lands in exactly one group (precedence: large pharma > high-priority > other).

Then each keyword_rule's group_no is set to its company's group (1-4) so the alert-criteria
topic-by-group matrix is meaningful.

Editable afterwards in Admin -> Indications. Idempotent (upsert on (feed_key, group_no)).

Run:  python scripts/load_competition_groups_from_assets.py BC_HRP scripts/bc_assets.json
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.indications import is_valid_feed  # noqa: E402
from app.models.feed_config import FeedCompetitionGroup, KeywordRule  # noqa: E402

_LARGE = (
    "roche", "genentech", "novartis", "pfizer", "astrazeneca", "eli lilly", "lilly",
    "merck", "msd", "gsk", "glaxosmithkline", "bristol myers squibb", "bristol-myers", "bms",
    "abbvie", "amgen", "gilead", "johnson", "janssen", "sanofi", "bayer", "takeda",
    "daiichi sankyo", "eisai", "otsuka", "boehringer", "novo nordisk", "sun pharma",
    "menarini", "servier", "astellas",
)
_CORP = re.compile(
    r"\b(inc|ltd|llc|co|corp|corporation|company|pharma|pharmaceutical|pharmaceuticals|"
    r"therapeutics|biopharmaceutical|biopharmaceuticals|biopharma|biosciences|bioscience|"
    r"biologics|bio|oncology|group|holdings|plc|ag|sa|nv|gmbh|kk|llp|limited)\b", re.I)
_PRANK = {"high": 3, "medium": 2, "low": 1, "unspecified": 0}


def _norm(name: str) -> str:
    n = _CORP.sub(" ", (name or "").lower())
    return re.sub(r"[^a-z0-9]+", "", n)


def _is_large(name: str) -> bool:
    return any(b in (name or "").lower() for b in _LARGE)


def load(feed_key: str, assets_path: Path) -> int:
    feed_key = feed_key.strip().upper()
    data = json.loads(assets_path.read_text(encoding="utf-8"))

    # company norm -> (canonical display spelling, best priority rank, is_large)
    info: dict[str, dict] = {}
    for a in data:
        for raw in re.split(r"\s*/\s*|,", a.get("company", "")):
            raw = raw.strip()
            if not raw:
                continue
            k = _norm(raw)
            if not k:
                continue
            d = info.setdefault(k, {"spellings": Counter(), "prank": 0, "large": _is_large(raw)})
            d["spellings"][raw] += 1
            d["prank"] = max(d["prank"], _PRANK.get((a.get("priority") or "").lower(), 0))
            d["large"] = d["large"] or _is_large(raw)

    norm_to_group: dict[str, int] = {}
    members: dict[int, list[str]] = {1: [], 2: [], 3: [], 4: []}
    for k, d in info.items():
        canonical = d["spellings"].most_common(1)[0][0]
        if d["large"]:
            g = 2
        elif d["prank"] >= 3:   # has a High-priority asset
            g = 1
        else:
            g = 3
        norm_to_group[k] = g
        members[g].append(canonical)
    for g in members:
        members[g] = sorted(set(members[g]))

    names = {1: f"Key {feed_key} competitors (High priority)", 2: "Large pharma",
             3: "Emerging / other biotech", 4: "Adjacent / diagnostics"}

    updated_rules = 0
    with SessionLocal() as db:
        if not is_valid_feed(db, feed_key):
            print(f"load_competition_groups: {feed_key} not a registered feed.")
            return 2
        for g in (1, 2, 3, 4):
            stmt = pg_insert(FeedCompetitionGroup).values(
                feed_key=feed_key, group_no=g, name=names[g], companies=members[g],
            ).on_conflict_do_update(
                index_elements=["feed_key", "group_no"],
                set_={"name": names[g], "companies": members[g]},
            )
            db.execute(stmt)
        # align keyword_rule group_no to the company's group
        rules = db.execute(select(KeywordRule).where(KeywordRule.feed_key == feed_key)).scalars().all()
        for r in rules:
            comps = (r.terms or {}).get("company") or []
            grp = None
            for c in comps:
                grp = norm_to_group.get(_norm(c))
                if grp:
                    break
            if grp and r.group_no != grp:
                r.group_no = grp
                updated_rules += 1
        db.commit()

    print(f"load_competition_groups: {feed_key} groups set "
          f"(g1={len(members[1])} key, g2={len(members[2])} large pharma, g3={len(members[3])} emerging); "
          f"re-grouped {updated_rules} keyword rule(s).")
    return 0


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: python scripts/load_competition_groups_from_assets.py <FEED> <assets.json>")
        return 2
    return load(sys.argv[1], Path(sys.argv[2]))


if __name__ == "__main__":
    raise SystemExit(main())
