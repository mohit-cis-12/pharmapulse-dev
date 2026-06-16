"""P5-B2/B4 acceptance — onboarding config generators (CT.gov query + LLM-drafted config).

* **B4 build_ct_gov_query** — deterministic boolean-OR over the indication's keyword vocabulary;
  multi-word terms quoted; empty vocab → "".
* **B2 draft_config** — one LLM call (the ``classify`` seam INJECTED with a stub → no real LLM/keys
  needed) → normalized {synonyms, keyword_rules, competitors}; a disabled LLM ({}) yields empties,
  never raises. persist_drafts lands them as review-able config_drafts (nothing live).

Throwaway ZZGEN feed with seeded keyword_terms; self-cleaning.
    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_onboarding_generate.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app import config_drafts, onboarding_generate
from app.database import SessionLocal
from app.models.therapy_area import TherapyArea

FAILURES: list[str] = []
_FEED = "ZZGEN"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    try:
        db.add(TherapyArea(key=_FEED, label="ZZ generate", position=923, enabled=False,
                           keyword_terms=["ZZ disease", "ZZD", "zz-syndrome"]))
        db.commit()

        # ── B4: deterministic CT.gov query ──
        q = onboarding_generate.build_ct_gov_query(db, _FEED)
        check("build_ct_gov_query: OR-joins, quotes multi-word terms",
              '"ZZ disease"' in q and "ZZD" in q and q.startswith("(") and " OR " in q, q)
        db.add(TherapyArea(key="ZZGEN_EMPTY", label="empty", position=922, enabled=False))
        db.commit()
        check("build_ct_gov_query: empty vocab → ''", onboarding_generate.build_ct_gov_query(db, "ZZGEN_EMPTY") == "", "")

        # ── B2: LLM draft with an injected stub classify ──
        stub = lambda system, user: {  # noqa: E731
            "synonyms": ["zz disease", "ZZD", ""],
            "keyword_rules": [{"tab": "asset", "terms": {"indication": ["ZZD"]}}, "bad-not-a-dict"],
            "competitors": ["Acme", "Beta", "  "],
        }
        drafted = onboarding_generate.draft_config(db, _FEED, classify=stub)
        check("draft_config: synonyms normalized (blanks dropped)", drafted["synonyms"] == ["zz disease", "ZZD"], str(drafted["synonyms"]))
        check("draft_config: keeps only dict keyword_rules", drafted["keyword_rules"] == [{"tab": "asset", "terms": {"indication": ["ZZD"]}}], str(drafted["keyword_rules"]))
        check("draft_config: competitors normalized", drafted["competitors"] == ["Acme", "Beta"], str(drafted["competitors"]))

        # disabled LLM → empties, no raise
        empties = onboarding_generate.draft_config(db, _FEED, classify=lambda s, u: {})
        check("draft_config: disabled LLM → all empty (graceful)",
              empties == {"synonyms": [], "keyword_rules": [], "competitors": []}, str(empties))

        # ── persist_drafts → review-able config_drafts ──
        ids = onboarding_generate.persist_drafts(db, _FEED, drafted)
        db.commit()
        check("persist_drafts lands synonyms + keyword_rules + competition_groups drafts",
              set(ids) == {"synonyms", "keyword_rules", "competition_groups"}, str(sorted(ids)))
        kinds = {d.kind for d in config_drafts.list_drafts(db, _FEED, status="draft")}
        check("the 3 drafts are persisted as 'draft' (nothing live)",
              {"synonyms", "keyword_rules", "competition_groups"} <= kinds, str(sorted(kinds)))
    finally:
        db.execute(text("DELETE FROM config_drafts WHERE indication_key = :k"), {"k": _FEED})
        db.execute(text("DELETE FROM therapy_areas WHERE key IN (:a,:b)"), {"a": _FEED, "b": "ZZGEN_EMPTY"})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — onboarding generators: deterministic CT.gov query (B4), LLM draft_config via "
          "an injectable seam + graceful empty + persist as review-able drafts (B2) (P5-B2/B4)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
