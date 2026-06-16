"""Scaling-plan regression suite — run every scaling-plan test (P1-B6 / P3 / P4 / P5) in one pass.

A single runnable harness over all the test modules added for the scaling plan, plus the standing
zero-diff gate. Each module exposes a self-contained, self-cleaning ``main() -> int`` (0 = pass); this
imports and runs each in-process, tallies, and exits non-zero if any fail. Use as the scaling
regression check before a deploy or a flag flip.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/run_scaling_suite.py
"""
from __future__ import annotations

import importlib
import io
import sys
import traceback
from contextlib import redirect_stdout

# Ordered by phase. Each entry is a tests/ module with a main() -> int.
SUITE = [
    # P3 — config-as-template engine + migration + consumers + admin + cache + taxonomy
    "test_config_resolver", "test_feed_config_overrides", "test_slug_pinning",
    "test_config_template_migration", "test_filter_config_consumer", "test_alert_criteria_consumer",
    "test_feed_queries_consumer", "test_recipients_assignments", "test_config_templates_api",
    "test_resolver_cache", "test_class_taxonomy",
    # P4 — scheduling / parallel-sync / cost / Group C / Group F
    "test_scheduling", "test_feed_dispatch", "test_crawl_dispatch_source_driven",
    "test_scheduler_observability", "test_freshness_sla", "test_sync_groupb_core", "test_sync_chord",
    "test_cost_guardrails", "test_catalyst_tier_weight", "test_signals_position_global",
    "test_alert_sweep_cadence", "test_alert_cap", "test_cross_indication_dedup", "test_brief_scope",
    "test_digest_rollup", "test_monitor_cadence", "test_notifications_scope", "test_deprecate_excluded",
    # P5 — onboarding engine + generators + draft store + live-graph skills
    "test_onboarding_state_machine", "test_onboarding_activate", "test_competition_suggest",
    "test_config_drafts", "test_onboarding_generate", "test_live_background",
    "test_b2_llm_integration", "test_bulk_onboard", "test_skill_pipeline", "test_skill_pipeline_real",
    # P1 — MONDO ingest + ontology rollup + A6 integration
    "test_landscape_fetch_indication",
    "test_ingest_mondo", "test_ingest_mondo_scale", "test_ingest_mondo_reingest",
    "test_ontology_rollup", "test_indication_rollup_tagging", "test_mondo_a6_integration",
    # standing gate
    "test_zero_diff",
]


def main() -> int:
    results: list[tuple[str, str]] = []
    for name in SUITE:
        buf = io.StringIO()
        try:
            mod = importlib.import_module(name)
            with redirect_stdout(buf):
                rc = mod.main()
            results.append((name, "PASS" if rc == 0 else "FAIL"))
        except Exception:  # noqa: BLE001
            buf.write(traceback.format_exc())
            results.append((name, "ERROR"))
        if results[-1][1] != "PASS":
            # surface the failing module's own output for diagnosis
            print(f"\n----- {name} output -----\n{buf.getvalue()[-2000:]}")

    print("\n=== Scaling suite summary ===")
    for name, status in results:
        print(f"  [{status}] {name}")
    failed = [n for n, s in results if s != "PASS"]
    total = len(results)
    print()
    if failed:
        print(f"RESULT: FAIL — {len(failed)}/{total} failed: {', '.join(failed)}")
        return 1
    print(f"RESULT: PASS — all {total} scaling-plan test modules green (P1-B6 / P3 / P4 / P5 + zero-diff)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
