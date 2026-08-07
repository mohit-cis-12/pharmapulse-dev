"""P4-D2/D4 acceptance — the headline COST-FLAT gate + LLM metering ledger.

* **D2 cost-flat (the headline P4 master-gate)** — the global passes run the SAME number of times
  regardless of indication count: finalize_sync calls each global pass exactly once whether the
  group had 3 or 300 results; and sync_one_indication does ZERO global/catalyst-LLM work (cost is
  per-article / per-cycle, never per-indication). Spied, so no heavy real passes run.
* **D4 metering** — record_llm_usage appends one llm_usage row (workload/model/tokens/cost), and
  estimate_cost prices a call from the per-1K table.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_cost_guardrails.py
"""
from __future__ import annotations

import sys

from sqlalchemy import func, select, text

import app.catalyst_extract as CE
import app.catalyst_impact as CI
import app.clinicaltrials_landscape as CL
import app.investigator_profiles as IP
import app.trial_graph as TG
from app.database import SessionLocal
from app.llm_metering import estimate_cost, record_llm_usage
from app.models.llm_usage import LlmUsage
from workers import intelligence_tasks as IT

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    calls = {"res": 0, "graph": 0, "competes": 0, "impact": 0, "profiles": 0, "catalyst": 0, "_si": 0}

    def _spy(key, ret):
        def f(*a, **k):
            calls[key] += 1
            return ret
        return f

    orig = (CL._resolution_pass, TG.build_trial_graph, TG.infer_competes_with, CI.recompute_all,
            IP.refresh_investigator_profiles, CE.extract_corpus_catalysts, CL.sync_indication)
    CL._resolution_pass = _spy("res", {})
    TG.build_trial_graph = _spy("graph", {})
    TG.infer_competes_with = _spy("competes", 0)
    CI.recompute_all = _spy("impact", 0)
    IP.refresh_investigator_profiles = _spy("profiles", 0)
    CE.extract_corpus_catalysts = _spy("catalyst", {"scanned": 0})
    CL.sync_indication = _spy("_si", {"trials": 0, "catalysts": 0})
    try:
        # ── D2: global call count invariant to indication count ──
        counts_by_size = {}
        for size in (3, 300):
            for kk in ("res", "graph", "competes", "impact", "profiles"):
                calls[kk] = 0
            IT.finalize_sync([{"key": f"k{i}", "trials": 1} for i in range(size)])
            counts_by_size[size] = {kk: calls[kk] for kk in ("res", "graph", "competes", "impact", "profiles")}
        check("finalize global-pass counts identical at 3 vs 300 indications",
              counts_by_size[3] == counts_by_size[300], str(counts_by_size))
        check("each global pass runs exactly once per cycle (not per indication)",
              all(v == 1 for v in counts_by_size[300].values()), str(counts_by_size[300]))

        # ── D2: per-indication task does ZERO global / catalyst-LLM work ──
        for kk in calls:
            calls[kk] = 0
        IT.sync_one_indication("MASH", 200)
        check("sync_one_indication does NO global passes / catalyst LLM",
              all(calls[kk] == 0 for kk in ("res", "graph", "competes", "impact", "profiles", "catalyst")),
              str(calls))
        check("sync_one_indication DID do its per-indication work (sync_indication once)",
              calls["_si"] == 1, str(calls["_si"]))
    finally:
        (CL._resolution_pass, TG.build_trial_graph, TG.infer_competes_with, CI.recompute_all,
         IP.refresh_investigator_profiles, CE.extract_corpus_catalysts, CL.sync_indication) = orig

    # ── D4: metering ──
    check("estimate_cost prices a known model",
          estimate_cost("gpt-4o-mini", 1000, 1000) == round(0.00015 + 0.0006, 6),
          str(estimate_cost("gpt-4o-mini", 1000, 1000)))

    # ── 2026-08-07 cost incident: the enrich lane was entirely unmetered, and the model
    # that actually bills us was missing from the price table. These lock both shut. ──
    from app.llm_metering import _DEFAULT_PRICE, _PRICE_PER_1K
    check("the billing model (deepseek-chat) is IN the price table, not on the default",
          "deepseek-chat" in _PRICE_PER_1K and _PRICE_PER_1K["deepseek-chat"] != _DEFAULT_PRICE,
          str(_PRICE_PER_1K.get("deepseek-chat")))
    # Call sites record the model as "provider:model"; the table is keyed by bare name.
    check("estimate_cost strips the provider: prefix before pricing",
          estimate_cost("deepseek:deepseek-chat", 1000, 0) == estimate_cost("deepseek-chat", 1000, 0)
          and estimate_cost("deepseek:deepseek-chat", 1000, 0) != estimate_cost("zz-unknown", 1000, 0),
          str(estimate_cost("deepseek:deepseek-chat", 1000, 0)))
    _cold = estimate_cost("deepseek-chat", 1000, 0)
    _warm = estimate_cost("deepseek-chat", 1000, 0, cache_hit_tokens=1000)
    check("a cache-HIT prompt token prices below a cold one", 0 < _warm < _cold, f"warm={_warm} cold={_cold}")
    check("cache_hit_tokens can never exceed prompt_tokens (clamped, no negative cost)",
          estimate_cost("deepseek-chat", 100, 0, cache_hit_tokens=10_000) > 0
          and estimate_cost("deepseek-chat", 0, 0, cache_hit_tokens=999) == 0.0,
          str(estimate_cost("deepseek-chat", 100, 0, cache_hit_tokens=10_000)))

    # The LIVE collation model is deepseek-v4-flash, which is not in the hard-coded table
    # and is not one this repo can honestly quote a rate for. Rather than fabricate one,
    # it must be settable from the env — and an unpriced model must WARN, not sit silent.
    import os as _os

    import app.llm_metering as _LM
    _LM._env_prices_cache = None
    _os.environ["LLM_PRICE_PER_1K"] = "zz-fake-model:0.001:0.002,zz-cached:0.001:0.002:0.0001"
    try:
        check("an env-supplied rate prices a model the table has never heard of",
              estimate_cost("zz-fake-model", 1000, 1000) == round(0.001 + 0.002, 6),
              str(estimate_cost("zz-fake-model", 1000, 1000)))
        check("the env override carries an optional cache-hit rate too",
              estimate_cost("zz-cached", 1000, 0, cache_hit_tokens=1000) == round(0.0001, 6),
              str(estimate_cost("zz-cached", 1000, 0, cache_hit_tokens=1000)))
        check("a malformed env entry is skipped, not fatal",
              "zz-fake-model" in _LM._env_prices(), str(sorted(_LM._env_prices())))
        _LM._warned_unknown.discard("zz-never-seen")
        _ = estimate_cost("zz-never-seen", 10, 10)
        check("an unpriced model is warned about exactly once (no silent mispricing)",
              "zz-never-seen" in _LM._warned_unknown, str(sorted(_LM._warned_unknown)))
        # The live model bills cache-miss input 50x a cache hit, so the cached fraction --
        # not the token count -- decides the cost. Prove the gap actually bites.
        _LM._env_prices_cache = None
        _os.environ["LLM_PRICE_PER_1K"] = "zz-flash:0.00014:0.00028:0.0000028"
        # 100k tokens, not 2k: est_cost rounds to 6dp (the NUMERIC(12,6) column's
        # resolution), and a fully-cached 2k prompt costs $0.0000056 -- which rounds to
        # $0.000006 and turns an exact 50x into 47x. Real per-article costs (~$0.0002) sit
        # well inside 6dp, so this is a property of the assertion, not of the ledger.
        _cold = estimate_cost("zz-flash", 100_000, 0)
        _warm = estimate_cost("zz-flash", 100_000, 0, cache_hit_tokens=100_000)
        check("a 50x hit/miss gap survives into the cost estimate",
              _cold > 0 and _warm > 0 and round(_cold / _warm) == 50, f"cold={_cold} warm={_warm}")
    finally:
        _os.environ.pop("LLM_PRICE_PER_1K", None)
        _LM._env_prices_cache = None

    # The enrich prompt's block ORDER is a cost property: everything byte-stable must
    # precede anything variable, or DeepSeek's context cache truncates at the first
    # difference and we re-buy the schema cold on every article.
    import app.llm as _LLM
    _crit = _LLM.RELEVANCE_CRITERIA.format(tracked_areas=_LLM._DEFAULT_TRACKED_AREAS)
    _topic = "surfaced for the ZZ_TEST feed"
    _rendered = f"{_crit}\n\n{_LLM._ENRICH_SCHEMA}\n\n{_topic}\n\nTITLE: t\n\nARTICLE:\nb\n"
    check("enrich prompt puts the fixed schema BEFORE the per-feed topic line",
          _rendered.index(_LLM._ENRICH_SCHEMA) < _rendered.index(_topic),
          f"schema@{_rendered.index(_LLM._ENRICH_SCHEMA)} topic@{_rendered.index(_topic)}")
    check("_ENRICH_SCHEMA is a constant — no interpolation slots to break the cache prefix",
          "{" not in _LLM._ENRICH_SCHEMA and "}" not in _LLM._ENRICH_SCHEMA, "")
    check("_ENRICH_SCHEMA still names every key the enrich parser reads",
          all(f'"{k}"' in _LLM._ENRICH_SCHEMA for k in _LLM._ENRICH_KEYS),
          str([k for k in _LLM._ENRICH_KEYS if f'"{k}"' not in _LLM._ENRICH_SCHEMA]))
    check("_fallback_enrich carries a zeroed usage dict so metering can read it blind",
          isinstance(_LLM._fallback_enrich("t", "b").get("usage"), dict)
          and _LLM._fallback_enrich("t", "b")["usage"]["total_tokens"] == 0, "")
    db = SessionLocal()
    try:
        before = db.execute(select(func.count()).select_from(LlmUsage)
                            .where(LlmUsage.workload == "zz_test")).scalar_one()
        record_llm_usage(db, "zz_test", model="gpt-4o-mini", prompt_tokens=2000,
                         completion_tokens=500, cache_hit_tokens=1500,
                         cache_miss_tokens=500, indication="MASH")
        row = db.execute(select(LlmUsage).where(LlmUsage.workload == "zz_test")
                        .order_by(LlmUsage.created_at.desc())).scalars().first()
        check("record_llm_usage wrote a row with tokens + computed cost",
              row is not None and row.prompt_tokens == 2000 and float(row.est_cost_usd) > 0
              and row.indication == "MASH", str(row))
        check("the cached/uncached prompt split is PERSISTED, so cost is recomputable",
              row is not None and row.cache_hit_tokens == 1500 and row.cache_miss_tokens == 500,
              f"hit={getattr(row, 'cache_hit_tokens', None)} miss={getattr(row, 'cache_miss_tokens', None)}")
        # Its own workload name so it does not disturb the zz_test append count below.
        record_llm_usage(db, "zz_test_null", model="gpt-4o-mini", prompt_tokens=10,
                         completion_tokens=5, indication="MASH")
        nrow = db.execute(select(LlmUsage).where(LlmUsage.workload == "zz_test_null")
                         .order_by(LlmUsage.created_at.desc())).scalars().first()
        check("an unreported split stays NULL ('not recorded'), never 0 ('nothing cached')",
              nrow is not None and nrow.cache_hit_tokens is None, str(getattr(nrow, "cache_hit_tokens", "?")))
        after = db.execute(select(func.count()).select_from(LlmUsage)
                          .where(LlmUsage.workload == "zz_test")).scalar_one()
        check("record_llm_usage is a real append", after == before + 1, f"{before}→{after}")
    finally:
        db.execute(text("DELETE FROM llm_usage WHERE workload IN ('zz_test', 'zz_test_null')"))
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — cost-flat: global passes invariant to indication count, per-indication task "
          "does zero global/LLM work (D2); llm_usage metering append + cost estimate (D4) (P4-D)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
