"""Backend acceptance test for the registry read-layer (P1-A2 + P1-A3).

A self-contained, self-cleaning assertion script (no pytest dependency — the image
doesn't ship it). Run it in-container against a live DB + Redis:

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_indications.py

Covers the parts a UI test can't prove:
  - A2: the single accessor reads the registry correctly (enabled keys, membership,
        CT.gov query, keyword terms, alias resolution, key validation).
  - A3: the Redis-version-stamped cache INVALIDATES on a write+bump (a disable is
        reflected on the next read within the same/another process), and FAILS OPEN
        when Redis is down (still serves from the DB on TTL-only).

It mutates one row transiently (disable/re-enable AUD) and always restores it.
Exit 0 = all pass; non-zero = a failure (with the failing assertion printed).
"""
from __future__ import annotations

import sys
import uuid

from sqlalchemy import text

import app.indications as ind
from app.database import SessionLocal

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    status = "PASS" if cond else "FAIL"
    print(f"  [{status}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    try:
        # ── A2: accessor reads ──
        print("A2 — accessor reads:")
        enabled = ind.get_enabled_keys(db)
        check("get_enabled_keys includes the 3 defaults",
              all(k in enabled for k in ("MASH", "AUD", "ALD")), str(enabled))
        check("is_valid_feed true for enabled, false for unknown",
              ind.is_valid_feed(db, "AUD") and not ind.is_valid_feed(db, "FOO_NOPE"))
        check("ctgov_query_for returns a query for MASH",
              bool((ind.ctgov_query_for(db, "MASH") or "").strip()))
        check("keyword_terms_for returns terms for MASH",
              len(ind.keyword_terms_for(db, "MASH")) > 0)
        check("resolve_indication_key is identity for a live key",
              ind.resolve_indication_key(db, "MASH") == "MASH")
        check("validate_key accepts BREAST_CANCER",
              ind.validate_key("BREAST_CANCER") == "BREAST_CANCER")
        for bad in ("ALL", "breast cancer", "1ABC", ""):
            try:
                ind.validate_key(bad)
                check(f"validate_key rejects {bad!r}", False)
            except ValueError:
                check(f"validate_key rejects {bad!r}", True)

        # ── A3: cache invalidation on write+bump (self-cleaning) ──
        print("A3 — cache invalidation on write+bump:")
        redis_up = ind._registry_version() != -1
        check("Redis reachable (version-stamped path active)", redis_up,
              f"version={ind._registry_version()}")
        if redis_up:
            ind.clear_cache()
            v1 = ind.get_enabled_keys(db)              # warm the cache
            db.execute(text("UPDATE therapy_areas SET enabled=false WHERE key=:k"), {"k": "AUD"})
            db.commit()
            ind.bump_registry_version()
            v2 = ind.get_enabled_keys(db)              # must refetch (version changed)
            db.execute(text("UPDATE therapy_areas SET enabled=true WHERE key=:k"), {"k": "AUD"})
            db.commit()
            ind.bump_registry_version()
            v3 = ind.get_enabled_keys(db)
            check("disable+bump drops AUD on next read; restore brings it back",
                  ("AUD" in v1) and ("AUD" not in v2) and ("AUD" in v3),
                  f"{v1} -> {v2} -> {v3}")

        # ── A3: fail-open when Redis is down ──
        print("A3 — fail-open when Redis is down:")
        saved_client, saved_init = ind._redis_client, ind._redis_init
        try:
            ind._redis_init, ind._redis_client = True, None   # simulate Redis unreachable
            ind.clear_cache()
            check("version is -1 when Redis is down", ind._registry_version() == -1)
            keys = ind.get_enabled_keys(db)
            check("accessor still serves from DB when Redis is down",
                  all(k in keys for k in ("MASH", "AUD", "ALD")), str(keys))
        finally:
            ind._redis_client, ind._redis_init = saved_client, saved_init
            ind.clear_cache()

        # ── A7': alias resolution (resolve_indication_key over therapy_area_aliases) ──
        print("A7' — alias resolution:")
        tid, tkey, akey = str(uuid.uuid4()), "ZZALIASTGT", "ZZALIASOLD"
        db.execute(text("DELETE FROM therapy_areas WHERE key=:k"), {"k": tkey})
        db.execute(text("INSERT INTO therapy_areas (id,key,label,enabled,is_default,position) "
                        "VALUES (:id,:k,:l,true,false,999)"), {"id": tid, "k": tkey, "l": "alias tgt"})
        db.execute(text("INSERT INTO therapy_area_aliases (alias_key, therapy_area_id, kind) "
                        "VALUES (:ak,:tid,'rename') ON CONFLICT (alias_key) DO UPDATE "
                        "SET therapy_area_id=EXCLUDED.therapy_area_id"), {"ak": akey, "tid": tid})
        db.commit()
        ind.clear_cache()
        check("alias key resolves to the current TA key",
              ind.resolve_indication_key(db, akey) == tkey,
              f"{akey} -> {ind.resolve_indication_key(db, akey)}")
        check("a live (non-alias) key resolves to itself",
              ind.resolve_indication_key(db, tkey) == tkey)
        db.execute(text("DELETE FROM therapy_areas WHERE id=:id"), {"id": tid})  # cascades the alias
        db.commit()

        # ── C6: ctgov queries via the single cached accessor (de-hardcoded sync read) ──
        print("C6 — ctgov query consolidation:")
        ind.clear_cache()
        cq = ind.ctgov_queries(db)
        check("ctgov_queries includes a query for each enabled default",
              all(k in cq and cq[k] for k in ("MASH", "AUD", "ALD")), f"keys={sorted(cq)}")
        from app.clinicaltrials_landscape import resolve_indication_queries
        check("resolve_indication_queries delegates to the accessor (identical result)",
              resolve_indication_queries(db) == cq)

        # ── C8: registry default key (replaces the hardcoded export default='MASH') ──
        print("C8 — registry default key:")
        check("default_key returns an enabled key", ind.default_key(db) in set(ind.get_enabled_keys(db)),
              str(ind.default_key(db)))

        # ── D1: the relevance criteria inject the registry vocab (not a frozen list) ──
        print("D1 — relevance vocab injection:")
        from app.llm import RELEVANCE_CRITERIA
        crit = RELEVANCE_CRITERIA.format(tracked_areas=ind.llm_vocab_block(db))
        check("relevance criteria template has the {tracked_areas} injection slot",
              "{tracked_areas}" in RELEVANCE_CRITERIA)
        check("formatted relevance criteria embed the enabled registry keys",
              all(k in crit for k in ("MASH", "AUD", "ALD")) and "{tracked_areas}" not in crit)

        # ── C5: content tagging via the registry keyword vocab (registry-driven) ──
        print("C5 — content_indications / is_subject via registry keyword_terms:")
        from app.materiality import content_indications as _ci, is_subject as _isubj
        check("a MASH-about title tags MASH",
              "MASH" in _ci(db, "New NASH steatohepatitis trial readout", ""))
        check("an off-topic title tags nothing",
              _ci(db, "Quarterly earnings beat for a tech company", "") == [])
        check("is_subject true for a trial whose title carries the feed's term",
              _isubj(db, "MASH", "trial_update", "A phase 2 NASH steatohepatitis study"))
        check("is_subject false for an off-topic trial title in the feed",
              not _isubj(db, "MASH", "trial_update", "A myeloma study with no liver terms"))

        # C5 subject-gate — the scraped-nav cross-feed leak fix. A MASH-subject page
        # whose body carries the publisher's global nav menu (which lists "Breast
        # Cancer" alongside every therapy area) must NOT join the BC feed off that
        # lone incidental mention.
        print("C5 subject-gate — incidental nav mention does not cross-tag:")
        _nav = ("News Home Blood Cancer Breast Cancer Lung Cancer Diabetes "
                "Liver Disease Metabolic Dysfunction-Associated Steatohepatitis Subscribe")
        gated = _ci(db, "3 late-stage MASH drugs to watch in NASH steatohepatitis", _nav)
        check("a MASH-subject article with only a nav 'Breast Cancer' mention tags MASH, not BC",
              "MASH" in gated and "BC_HRP" not in gated, str(gated))
        # A genuine dual-SUBJECT (both named in the title) keeps both — the gate only
        # prunes a non-subject, weakly-present indication.
        dual = _ci(db, "Breast cancer and NASH steatohepatitis dual pipeline readout", _nav)
        check("a dual-subject title (breast cancer + NASH) keeps BOTH indications",
              "MASH" in dual and "BC_HRP" in dual, str(dual))
        # No competing subject -> nothing is dominant -> a lone in-body mention is kept
        # (single-topic articles are never over-pruned).
        solo = _ci(db, "Company provides a clinical update", "a note on breast cancer screening")
        check("a lone in-body 'breast cancer' mention (no rival subject) still tags BC",
              solo == ["BC_HRP"], str(solo))

        # ── D4: tag_indications resolves keyword hits + ontology(free-text labels) -> enabled keys ──
        print("D4 — tag_indications (content + LLM free-text -> enabled keys):")
        from app.materiality import tag_indications as _tag
        check("a keyword hit in the title tags the indication",
              "MASH" in _tag(db, "NASH steatohepatitis readout", ""))
        check("an LLM free-text label resolves via the ontology to a key",
              "AUD" in _tag(db, "an interventional study", "", llm_labels=["alcohol use disorder"]))
        check("off-topic content + off-topic label resolves to []",
              _tag(db, "tech earnings beat", "", llm_labels=["semiconductors"]) == [])
        # D2/D4: disable propagates through the tagging brain — a disabled
        # indication stops resolving (tag_indications ∩ get_enabled_keys). Self-
        # cleaning: AUD is always re-enabled, even if the assertion throws.
        try:
            db.execute(text("UPDATE therapy_areas SET enabled=false WHERE key=:k"), {"k": "AUD"})
            db.commit()
            ind.bump_registry_version()
            ind.clear_cache()
            check("disabling an indication drops it from tag_indications",
                  "AUD" not in _tag(db, "an alcoholism study", "",
                                    llm_labels=["alcohol use disorder"]))
        finally:
            db.execute(text("UPDATE therapy_areas SET enabled=true WHERE key=:k"), {"k": "AUD"})
            db.commit()
            ind.bump_registry_version()
            ind.clear_cache()

        # ── D3: the RAG structured planner resolves a free-text indication via the ──
        #        ontology to the same enabled key (so the agent answers about any
        #        enabled indication by name/synonym). _structured_answer takes a plain
        #        plan dict — no LLM — so the resolution is deterministically testable.
        print("D3 — rag structured-answer resolves free-text indications:")
        import re as _re
        from app.rag import _structured_answer

        def _cnt(plan):
            r = _structured_answer(db, plan)
            if not r:
                return None
            mm = _re.search(r"\*\*(\d+)\*\*", r.get("answer", ""))
            return int(mm.group(1)) if mm else None

        mash_key = _cnt({"mode": "count", "indication": "MASH", "days": 0})
        mash_syn = _cnt({"mode": "count", "indication": "NASH", "days": 0})
        check("a synonym (NASH) yields the same structured count as the key (MASH)",
              mash_key is not None and mash_key == mash_syn, f"MASH={mash_key} NASH={mash_syn}")
        aud_key = _cnt({"mode": "count", "indication": "AUD", "days": 0})
        aud_free = _cnt({"mode": "count", "indication": "alcohol use disorder", "days": 0})
        check("a free-text name ('alcohol use disorder') resolves to AUD's count",
              aud_key is not None and aud_key == aud_free, f"AUD={aud_key} free={aud_free}")

        # ── D5: skill indication vocabulary is registry + ontology driven (not a literal) ──
        print("D5 — skills_runtime indication vocabulary:")
        from app.skills_runtime import _indication_tokens, _skill_indications
        keys5, toks5 = _indication_tokens()
        check("D5 keys include the enabled registry indications",
              {"MASH", "AUD", "ALD"} <= set(keys5), str(sorted(keys5)))
        check("D5 tokens include an ontology synonym (nash -> MASH)",
              "nash" in toks5, str(sorted(toks5))[:80])
        check("D5 _skill_indications detects an enabled key from text",
              "AUD" in _skill_indications({}, "a skill scoped to AUD"))

        # ── §A: entitlements — visible_indications scoping (mechanism #1 accessor) ──
        print("§A — entitlements (visible_indications):")
        from types import SimpleNamespace
        from app.entitlements import ALL, visible_indications
        from app.models.user import UserRole
        check("platform-internal user (tenant_id None) sees ALL",
              visible_indications(db, SimpleNamespace(id=str(uuid.uuid4()), role=UserRole.member, tenant_id=None)) is ALL)
        check("admin sees ALL even with a tenant",
              visible_indications(db, SimpleNamespace(id=str(uuid.uuid4()), role=UserRole.admin, tenant_id=str(uuid.uuid4()))) is ALL)
        tt, uid = str(uuid.uuid4()), str(uuid.uuid4())
        try:
            db.execute(text("INSERT INTO tenants (id,name) VALUES (:t,'ZZTenant')"), {"t": tt})
            db.execute(text("INSERT INTO tenant_indication_grant (tenant_id,indication) "
                            "VALUES (:t,'MASH'),(:t,'AUD'),(:t,'ALD')"), {"t": tt})
            db.execute(text("INSERT INTO users (id,email,role,tenant_id,is_active) "
                            "VALUES (:u,:e,'member',:t,true)"),
                       {"u": uid, "e": f"zz-{uid[:8]}@test.local", "t": tt})
            db.commit()
            tu = SimpleNamespace(id=uid, role=UserRole.member, tenant_id=tt)
            check("tenant user sees the tenant grant", visible_indications(db, tu) == {"MASH", "AUD", "ALD"})
            db.execute(text("INSERT INTO user_indication_assignment (user_id,indication,role) "
                            "VALUES (:u,'MASH','analyst')"), {"u": uid})
            db.commit()
            check("a user assignment narrows within the tenant grant (intersection)",
                  visible_indications(db, tu) == {"MASH"})
        finally:
            db.execute(text("DELETE FROM users WHERE id=:u"), {"u": uid})   # cascades the assignment
            db.execute(text("DELETE FROM tenants WHERE id=:t"), {"t": tt})  # cascades the grant
            db.commit()

        # ── §A gateway: scope_gateway fail-closed clause registry (mechanism #1 egress) ──
        print("§A — scope_gateway (fail-closed scope_clause):")
        from app.scope_gateway import (ScopeError, SCOPE_RULES, scope_clause,
                                       require_visible, ALL as G_ALL)
        from app.entitlements import ALL as E_ALL

        def _raises(fn):
            try:
                fn()
                return False
            except ScopeError:
                return True

        check("gateway re-exports the entitlements ALL sentinel (same object)", G_ALL is E_ALL)
        check("ALL -> no clause (None) for a registered model",
              scope_clause("ArticleAIAnalysis", G_ALL) is None)
        check("a tenant set -> a non-None WHERE clause (articles)",
              scope_clause("ArticleAIAnalysis", {"MASH"}) is not None)
        check("a tenant set -> a non-None WHERE clause (trials)",
              scope_clause("LandscapeTrial", {"MASH"}) is not None)
        check("a tenant set -> a non-None WHERE clause (registry)",
              scope_clause("TherapyArea", {"MASH"}) is not None)
        check("fail-closed: visible=None is denied (ScopeError)",
              _raises(lambda: scope_clause("ArticleAIAnalysis", None)))
        check("fail-closed: an unregistered scoped model is denied (ScopeError)",
              _raises(lambda: scope_clause("SomeFutureScopedTable", {"MASH"})))
        check("the three P1-live scoped models are all registered",
              {"ArticleAIAnalysis", "LandscapeTrial", "TherapyArea"} <= set(SCOPE_RULES))
        check("require_visible(None) raises; require_visible(ALL) passes through",
              _raises(lambda: require_visible(None)) and require_visible(G_ALL) is G_ALL)
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — registry read-layer (A2 + A3) acceptance holds")
    return 0


if __name__ == "__main__":
    sys.exit(main())
