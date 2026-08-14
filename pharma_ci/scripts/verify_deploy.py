"""Assert that a deploy actually landed — by NEW SYMBOL, never by "the app responds".

Run this immediately after every deploy, before believing anything else.

The reason it exists. On 2026-08-13 a staging deploy was declared verified because the feed
handler returned 1,462 rows instead of raising. It had not landed at all: `deploy.sh` checks out
`BRANCH` from `/etc/ci/<env>.conf` rather than whatever is checked out in the directory, so the
working copy had been silently reset and the container was running an OLDER commit — one that
predated the very function being fixed. Old code passed a test written for new code, and the
false "verified" stood for two more steps until an unrelated `AttributeError` exposed it.

A working endpoint proves the app is up. It proves nothing about WHICH code is up. The only
honest check is to name a symbol that exists solely in the new commit and assert it is importable
and has the expected value — which old code cannot fake.

Every entry below is one shipped change. Add a line whenever you ship something; a check that
fails means that change is NOT running, whatever the deploy log said.

    docker compose -p pharmaci_staging exec -T api python scripts/verify_deploy.py
"""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'OK  ' if cond else 'FAIL'}] {name}" + (f"   {detail}" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    print("\nverify_deploy — asserting NEW SYMBOLS, not liveness\n")

    # ── settings that must EXIST (an AttributeError here means old code) ──────────────────
    from app.config import settings
    print("flags (existence is the proof; the value is the safety check)")
    check("settings.subject_gate_news exists",
          hasattr(settings, "subject_gate_news"),
          f"= {getattr(settings, 'subject_gate_news', '<MISSING>')}")
    check("settings.admission_requires_keyword exists",
          hasattr(settings, "admission_requires_keyword"),
          f"= {getattr(settings, 'admission_requires_keyword', '<MISSING>')}")
    check("settings.google_news_locales exists",
          hasattr(settings, "google_news_locales"),
          f"= {getattr(settings, 'google_news_locales', '<MISSING>')}")

    # ── the matcher ──────────────────────────────────────────────────────────────────────
    print("\nmatching")
    import app.query_builder as qb
    check("entity channel present (_entity_hits)", hasattr(qb, "_entity_hits"))
    check("short-acronym channel present (_short_token_hits)", hasattr(qb, "_short_token_hits"))
    check("locale fan-out present (_locale_params)", hasattr(qb, "_locale_params"))
    src = inspect.getsource(qb.match_entry_to_rules)
    check("trial_id is a topical column", '"trial_id"' in src)
    check("entity evidence cannot constitute a match on its own", "any_raw_hit" in src)
    check("short acronym is contextual, not standalone", "short_topical" in src)
    check("regex cache raised above the real term count",
          qb._term_pattern.cache_info().maxsize >= 32768,
          f"maxsize={qb._term_pattern.cache_info().maxsize}")

    # ── scope ────────────────────────────────────────────────────────────────────────────
    print("\nscope gate")
    import app.feed_scope as fs
    check("franchise asset list split from receptor terms (_FRANCHISE_ASSET)",
          hasattr(fs, "_FRANCHISE_ASSET"))
    check("histology is in scope", bool(fs._IN_SCOPE.search("invasive lobular carcinoma")))
    out, why = fs.bc_hrp_scope_verdict(
        "FDA approves a novel bispecific for HER2-positive breast cancer", None, None, "")
    check("a competitor's HER2+ approval is dropped", out, f"reason={why!r}")
    out, _ = fs.bc_hrp_scope_verdict(
        "Invasive Lobular Carcinoma: Diagnosis, Trials and What is Changing", None, None, "")
    check("an ILC article is kept", not out)

    # ── enrichment / admission ───────────────────────────────────────────────────────────
    print("\nenrichment")
    import workers.enrich_tasks as et
    esrc = inspect.getsource(et.enrich_article)
    check("admission block present", "admission refused" in esrc)
    check("per-feed band written after PROMOTE", "keyword_priority = :b" in esrc)
    check("scope-gate reasons logged", "scope gate dropped" in esrc)
    check("entity haystack helper present", hasattr(et, "_entity_haystack"))
    check("admission word threshold present", getattr(et, "_MIN_ADMISSION_WORDS", None) == 90,
          f"= {getattr(et, '_MIN_ADMISSION_WORDS', '<MISSING>')}")

    # ── alerts ───────────────────────────────────────────────────────────────────────────
    print("\nalerts")
    import workers.alert_tasks as at
    asrc = inspect.getsource(at.decide_alert)
    check("decide_alert reads the PER-FEED band", "ArticleFeed.keyword_priority" in asrc)
    check("sweep drains oldest-first (cap is a deferral, not a loss)",
          "scraped_at.asc()" in inspect.getsource(at._pending))

    # ── dedup + discovery ────────────────────────────────────────────────────────────────
    print("\ndedup + discovery")
    import app.dedup as dd
    check("dedup re-derive filters is_content",
          "is_content" in inspect.getsource(dd._rederive_one))
    import workers.feed_fetch_tasks as ff
    fsrc = inspect.getsource(ff.fetch_feed)
    check("sweep resume cursor present", "resume_at" in fsrc)
    check("skipped-rule count logged", "queries_skipped" in fsrc)
    import workers.freshrss_fetch_tasks as fr
    frsrc = inspect.getsource(fr)
    check("FreshRSS fetches full text for LOW too",
          'snippet-only, no fetch' not in frsrc,
          "band sets the PACE, never whether the article is read")

    # ── per-feed admission state (informational, not a pass/fail) ────────────────────────
    print("\nadmission, per feed (informational)")
    try:
        from app import feature_flags
        from app.database import SessionLocal
        from app.indications import get_enabled_keys
        with SessionLocal() as db:
            for fk in get_enabled_keys(db):
                state = "ENFORCED" if feature_flags.admission_enabled(fk) else "untouched"
                print(f"         {fk:<12} {state}")
    except Exception as exc:  # noqa: BLE001 — informational only; never fail the deploy check
        print(f"         (could not read feature flags: {exc})")

    print()
    if FAILURES:
        print(f"  {len(FAILURES)} CHECK(S) FAILED — this deploy did NOT land what you think:")
        for f in FAILURES:
            print(f"    - {f}")
        print("\n  Most likely cause: deploy.sh checks out BRANCH from /etc/ci/<env>.conf, not the\n"
              "  directory's checkout. Confirm the merge reached that branch before redeploying.")
        return 1
    print("  all checks passed — the running code is the code you shipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
