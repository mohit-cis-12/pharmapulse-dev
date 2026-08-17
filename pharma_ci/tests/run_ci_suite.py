"""CI logic suite — every test that runs on a bare runner with no database.

Companion to ``run_scaling_suite.py``, which needs the full stack. This one is
the gate that runs on every pull request, so it may not touch postgres, redis,
minio, ollama, a browser, or the network.

Membership was determined EMPIRICALLY, not by reading imports: each of the 74
modules in tests/ was executed in a clean python:3.11-slim container with only
requirements-ci.txt installed and no database reachable. 17 passed, 56 needed
the DB. Of the 17, five turned out to be pytest-style (they define ``def
test_*`` and running them as a script exits 0 having done nothing) — those are
NOT listed here; the CI workflow runs them under pytest instead, where they
contribute 47 real assertions. Listing them here would have produced a green
gate that tested nothing.

So this file holds only modules that genuinely self-report:
  * ``main() -> int``            — the house convention, imported and called
  * module-level + ``sys.exit()`` — test_trial_change_feed's counter style

    cd pharma_ci && PYTHONPATH=. python tests/run_ci_suite.py
"""
from __future__ import annotations

import importlib
import io
import runpy
import sys
import traceback
from contextlib import redirect_stdout

# Modules exposing main() -> int (0 = pass).
SUITE = [
    "test_alert_cap",
    # Every intra-project import resolves to a GIT-TRACKED module. Cheap, dependency-free,
    # and the only gate that catches a file carried in from another branch that depends on
    # that branch's feature — which took staging down with ModuleNotFoundError while the
    # whole local suite was green.
    "test_intra_project_imports",
    # The [topic x band] alert matrix. Gates the rule the redesign turns on: the band picks
    # the COLUMN, it is not a threshold — so a LOW article with a ticked Low cell alerts,
    # which criteria-mode made structurally impossible before. Also pins that the criteria
    # matcher answers from a closed set and fails CLOSED on a provider outage.
    "test_alert_criteria_band_matrix",
    "test_auto_skill_alerts_off",
    "test_catalyst_tier_weight",
    "test_cross_indication_dedup",
    "test_ctgov_backpressure",
    "test_digest_rollup",
    # The listing-source recency gate. Pure logic + source-shape assertions, no DB:
    # guards the 48h window AND the fact that no path may re-admit what the gate dropped.
    "test_feed_recency_gate",
    "test_landscape_fetch_indication",
    "test_live_merge_prompt",
    # ABOUT-ness for news. `is_subject` returned True for every news article, which made
    # `exclude_mention_only` — seeded ON in the default views and correctly wired in the feed
    # API — a no-op for news since the day it shipped. This pins the replacement, and above all
    # pins that the flag DEFAULTS OFF: it is the first gate that removes an article from a view,
    # so a regression here means a deploy quietly starts hiding news.
    "test_subject_gate_news",
    # The BC_HRP scope statement as an executable acceptance test. Every clause of the analyst's
    # written scope is one fixture, so a future edit to feed_scope.py cannot silently violate the
    # agreed scope. Caught a live defect on its first run: the franchise carve-out tested for a
    # "tracked asset" using a pattern that also contains receptor status, so a bare HR+ inside
    # HR+/HER2+ rescued ANY competitor's HER2-positive approval past the exclusion.
    "test_bc_scope_statement",
    # The admission rule: a full article needs a keyword match, a headline lets the AI decide.
    # Pins the flag default (OFF — after this rule is on, a missing sheet row costs the STORY, not
    # the band), the 90-word boundary, and that a provider outage is UNDECIDED rather than
    # relevant — _fallback_enrich returns relevant=True on any exception, so without that the
    # title-only branch would turn a billing lapse into a flood.
    "test_admission_rule",
    # A keyword rule keeps its identity across save / reorder / edit. `save_keyword_rules`
    # re-inserted without slug=, so every "Save changes" nulled a whole tab's slugs — and
    # `_pin_slugs` then re-derived {tab}-{position}, so after a REORDER the same slug landed on a
    # DIFFERENT rule. slug is the merge key the config resolver and every indication pack depend
    # on, so that silently transplants per-rule attributes onto the wrong row, with no error.
    "test_keyword_slug_integrity",
    # The init chain seeds the registry BEFORE the scripts that iterate it. Several seeders do
    # `get_enabled_keys(db) or FALLBACK_FEEDS`, and that fallback is a silent wrong answer when it
    # fires because the registry is not seeded yet rather than because the DB is down. On a fresh
    # database seed_feed_views ran at step 96 and seed_therapy_areas at 113, so every feed but
    # MASH/AUD/ALD got nothing — and it self-corrected on the SECOND boot, which is why it
    # survived. Static read of docker-compose.yml; no DB, no container.
    "test_init_chain_order",
    # An indication pack plans safely. Pins the properties whose absence would make the runner
    # dangerous rather than merely wrong: dry-run is the DEFAULT; a missing required artefact
    # fails CLOSED rather than partially applying (a half-applied pack produces a feed that looks
    # configured); alert criteria need a SECOND opt-in beyond --apply, because a client's alert
    # policy is never a side effect of onboarding; and the trial_indications propagation ALWAYS
    # runs — the hand-run path skips it and the feed then shows zero trials after a good sync.
    "test_indication_pack",
    # Discovery is separable from qualification. Pins that the QUALIFICATION path never reads
    # discovery_eligible (one matching authority — a rule must always be able to band an article
    # that reached us another way), that BOTH branches of feed_queries filter on it (else a feed's
    # discovery set depends on whether it happens to have a config template), that absence means
    # TRUE in every reader, and that the save round-trips it and `slug` — the save is a full
    # replace, and a pack mints slugs from the ASSET NAME while the API mints from the TERMS
    # PAYLOAD, so a dropped slug re-slugs every pack-owned row in the tab.
    "test_discovery_eligible",
    # The Coverage console may only offer event types something can actually produce. EVENT_WEIGHT
    # held 29 keys and was the picker's sole source; article enrichment emits 9 and the live lane 6.
    # Measured on staging across 7,611 enriched articles, 18 of the 29 offered types had NEVER
    # appeared — so every view built on safety_alert / trial_results / partnership / label_change /
    # pricing matched nothing, silently and forever. It drifted the other way too: the live lane
    # emits rd_day, absent from EVENT_WEIGHT, so no view could select those events at all.
    "test_event_taxonomy",
    # The dedup scope flag may only WIDEN the candidate set. Under ingest_nm_expand the "same
    # feed" scope was REPLACED by an article_feeds membership test, and an article with no
    # membership rows makes that subquery empty — so dedup found NO candidates at all. Measured on
    # staging: 79% of 30-day articles (14,120 of 17,763) have no membership row, and all 470
    # near-identical (>=0.999) alive pairs lacked it on both sides, while 672 of the 697
    # uncollapsed pairs shared the scalar feed_key the old path used.
    "test_dedup_scope",
    # A crawl failure is charged to whoever caused it. crawl_source used to treat every exception
    # alike, so a crash in OUR code incremented the PUBLISHER's consecutive_failures and, at 5,
    # marked their site failed — dropping it from the rotation, backing it off to a weekly probe
    # and queueing it for LLM repair. That is how AbbVie's News Center was retired at 14
    # consecutive failures by an lxml "Type 'NoneType' cannot be serialized." Pins both
    # directions: an internal fault leaves source health untouched but stays loudly recorded, and
    # a remote failure still counts exactly as before, including reaching failed at 5 — because
    # regressing THAT would make dead sites look healthy forever.
    "test_crawl_error_attribution",
    # A placeholder proxy must behave as DISABLED. Production was found carrying the shipped
    # template in every proxy field (PROXY_POOL_URL=http://proxy-provider:port, credentials
    # "your_proxy_user"/"your_proxy_pass"), while every gate tested that string for TRUTHINESS —
    # which it passes. So "is the proxy configured?" answered yes for months with no provider
    # bought, and flipping PROXY_POOL_ENABLED would have fired tier 3 at a host that does not
    # resolve on every blocked fetch: a browser launch each time, silent fallback, nothing
    # reported. Also pins COST — tier 3 is metered and stealth_fetch runs once per ARTICLE, so
    # it defaults to off and obeys the per-source requires_proxy opt-in the other two proxy
    # paths already honoured.
    "test_proxy_tier_guard",
    # An indication pack may retire its OWN rules, and nothing else, and always reversibly. The
    # client spec requires deactivation ("make missing records inactive only through an explicit
    # approved deactivation mode") because applying additively takes AML 346 -> 537 rules with two
    # config generations both live and both matching. The dangerous half is provenance, not the
    # flag: keyword_rules recorded WHO created a row nowhere, so "missing from the new pack" and
    # "an analyst typed this last week" were the same observation — a plain set-difference would
    # have disabled 100% of analyst-authored rules on its first run. owned_by_pack makes that
    # unrepresentable. Also pins the three traps this repo has already hit: a flag no reader
    # consults is cosmetic (discovery_eligible is deliberately ignored by the matcher), the UI
    # rebuilds a tab by DELETE-then-INSERT so an un-round-tripped column is destroyed on every
    # save, and reconcile_schema creates a new column BARE and voids a later NOT NULL DEFAULT.
    "test_pack_deactivation",
    # An OPML is a list of FEEDS and a tracked trial must be able to alert. Production carried
    # ZERO of a curated 186-feed OPML (no news.google.com source existed anywhere, and neither the
    # KRAS-scoped CT.gov RSS nor the EU CTIS RSS), because the only loader hardcodes
    # scraping_method=scrapy — which points the HTML listing spider at an RSS document. And NOT ONE
    # active keyword rule on the platform contained an NCT number while the analyst workbook
    # carried 142 trial IDs, all High: their priorities lived only in the spreadsheet. Pins the
    # fetch METHOD (wrong method = polled but yields nothing) and the rule SHAPE (one rule per
    # trial, so matched_rule_id identifies WHICH trial hit).
    "test_opml_and_trial_rules",
    # A trial an analyst NAMES must appear, whatever a search would have returned.
    # fetch_landscape_studies is the ONLY way a trial has ever entered the landscape and it is a
    # DISCOVERY tool — condition query, interventional only, Phase 1-4 only, capped at 200 by
    # last-update. Measured on production 2026-08-17: 107 of the 142 trials on the KRAS workbook
    # existed in NO landscape table, lost four independent ways (observational, no phase at all —
    # an expanded-access programme scores 0 — beyond the 200, or a condition that does not match).
    # Pins that the by-ID path applies NONE of those filters, that the sync is STRICTLY ADDITIVE
    # (landscape_trials.indication is a single 1:1 column and _upsert_trial setattr's every key, so
    # re-syncing would relabel a KRAS_PDAC trial onto KRAS and off its child feed), and that it
    # propagates — trial_indications is what the API, entitlements and scope gateway actually read.
    "test_tracked_trial_sync",
    # Alias resolution CONVERGES and a cycle cannot hang. Single-hop resolution left one company
    # under two canonical names whenever the table is transitive — staging has 12 such chains
    # ("NVS" -> "Novartis" stopped there while "Novartis" -> "Novartis Pharmaceuticals"), so the
    # articles never grouped. Following the chain naively is unsafe too: lb2102 <-> DJI136 is a
    # genuine mutual pair in the data and would loop forever. Pins both halves.
    "test_alias_resolution",
    # The workbook compiler decides nothing and fails closed. A client workbook's real hazard is
    # not parsing — it is the row of judgement calls a person makes while parsing, which leaves no
    # trace afterwards. Pins that the sheet -> artefact -> feed mapping is DECLARED (artefact:null
    # and a missing feed_key both refuse; an undeclared sheet refuses), that header_row is explicit
    # so the banner trap cannot fire, and that every silent drop in the loader — meta-word terms
    # from a shifted column, duplicate slugs, sub-4-char terms, an unrecognised priority — fails
    # the whole pack with a row number instead. A refusal writes zero files: half a client's
    # roster loaded is worse than none, because it looks like it worked.
    "test_workbook_compiler",
    # Two defects an external audit found, both the same shape: a rule the UI accepts, lists,
    # and never matches. trial_id was missing from the topical column set, so every rule built on
    # the Trial ID tab was inert; and AML/ACC/MYB are each 3 chars, so the three feeds named after
    # them could not match their own names. Pins the case-sensitivity that keeps 'account' from
    # matching ACC, and that a bare acronym is still refused without other context.
    "test_short_acronym_and_trial_id",
    # Member feed access. The pure-logic half runs anywhere (no DB); the route-wiring
    # half auto-skips unless a database is reachable.
    "test_member_feed_access",
    "test_monitor_cadence",
    # Priority is inherited verbatim from the analyst keyword row. Gates the two properties
    # that are easy to regress silently: a configured HIGH is no longer demoted, and the band
    # comes from the STRONGEST matching row rather than whichever one the caller listed first.
    "test_priority_from_keyword_row",
    # The scope + section COVERAGE invariant. It was written as the forcing function for
    # unscoped reads but was never registered in any suite, so it had never actually run
    # in CI — the gate existed and guarded nothing. Pure AST + one import, no DB.
    "test_scope_coverage",
    "test_skill_pipeline",
    "test_skill_pipeline_real",
    "test_source_config_crypto",
]

# Script-style: no main(), does its checks at import and calls sys.exit(n).
# Must be run as __main__, not imported, or the sys.exit propagates weirdly.
SCRIPT_STYLE = [
    "test_trial_change_feed",
]


def _run_main(mod_name: str) -> tuple[str, str]:
    """Import a module and call its main(). Returns (status, detail)."""
    buf = io.StringIO()
    try:
        mod = importlib.import_module(f"tests.{mod_name}")
        if not hasattr(mod, "main"):
            return "FAIL", "no main() — is this pytest-style? run it under pytest instead"
        with redirect_stdout(buf):
            rc = mod.main()
        return ("PASS", "") if rc == 0 else ("FAIL", f"main() returned {rc}")
    except SystemExit as exc:  # a stray sys.exit inside main()
        code = exc.code if isinstance(exc.code, int) else 1
        return ("PASS", "") if code == 0 else ("FAIL", f"SystemExit({code})")
    except Exception:
        return "FAIL", traceback.format_exc(limit=4).strip().splitlines()[-1]


def _run_script(mod_name: str) -> tuple[str, str]:
    """Execute a script-style module as __main__ and read its sys.exit code."""
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            runpy.run_module(f"tests.{mod_name}", run_name="__main__")
        return "PASS", ""  # ran to completion without sys.exit(non-zero)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
        return ("PASS", "") if code == 0 else ("FAIL", f"exit {code}")
    except Exception:
        return "FAIL", traceback.format_exc(limit=4).strip().splitlines()[-1]


def main() -> int:
    results: list[tuple[str, str, str]] = []

    for name in SUITE:
        status, detail = _run_main(name)
        results.append((status, name, detail))
        print(f"  {status}  {name}" + (f"  — {detail}" if detail else ""))

    for name in SCRIPT_STYLE:
        status, detail = _run_script(name)
        results.append((status, name, detail))
        print(f"  {status}  {name}" + (f"  — {detail}" if detail else ""))

    failed = [r for r in results if r[0] == "FAIL"]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("\nFAILURES:")
        for _, name, detail in failed:
            print(f"  {name}: {detail}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
