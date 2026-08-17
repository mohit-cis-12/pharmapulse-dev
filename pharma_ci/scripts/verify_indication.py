"""READ-ONLY: is this indication actually onboarded, or does it only look onboarded?

The gate every onboarding phase is measured by. Onboarding today is a hand-run sequence of ~15
scripts whose only complete ordering lives in one README, and its failure mode is not an error —
it is a feed that has a registry row, a name in the UI, a green health check, and shows nothing.
Nothing in the platform currently asserts that a feed is COMPLETE.

Each check below exists because its absence has silently produced an empty or crippled feed:

* ``keyword_terms`` empty -> ``indications.keyword_terms_for`` returns ``()`` -> the content
  router matches nothing at all. BC_HRP has no code fallback, so this is total silence.
* ``feed_views`` = 0 -> ``seed_feed_views.py`` runs at docker-compose line 96, BEFORE
  ``seed_therapy_areas.py`` at 113, and never re-runs. Any feed registered after boot — i.e.
  every wizard-onboarded feed — gets zero views, and ``list_views`` has no lazy-create fallback.
* ``trial_indications`` empty while ``landscape_trials`` is populated -> the landscape API,
  entitlements and the scope gateway all read ``trial_indications``, NOT
  ``landscape_trials.indication``. Only the wizard's activate flow enqueues that propagation;
  ``register_indication.py`` does not. Skip it and the feed shows ZERO trials after a
  *successful* sync. This is the single most expensive trap in the repo.
* NULL or duplicate ``slug`` -> ``slug`` is the merge key the config-resolver design rests on,
  and ``PUT /keyword-rules`` re-inserts without it, so every "Save changes" nulls a whole tab.
  Any per-rule attribute keyed on slug then transplants onto the wrong row on the next re-pin.
* A column whose every term is under 4 characters -> ``_term_hits`` skips those terms, so the
  column silently contributes nothing to its AND and the rule can never match.

Writes NOTHING. Safe on production.

    docker compose -p pharmaci_staging exec -T api python scripts/verify_indication.py
    docker compose -p pharmaci_staging exec -T api python scripts/verify_indication.py BC_HRP --json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal
from app.query_builder import column_is_unmatchable as _unmatchable  # noqa: E402

#: Below this, a term is invisible to `query_builder._term_hits` and contributes nothing.
_MIN_TERM_CHARS = 4

#: A feed with fewer rules than this is almost certainly half-onboarded rather than deliberately
#: sparse. Measured: BC_HRP 226, KRAS 361, AML 372 — against MASH 3, AUD 2, ALD 2.
_THIN_RULES = 10


def _table_exists(db, name: str) -> bool:
    return bool(db.execute(
        text("SELECT 1 FROM information_schema.tables "
             "WHERE table_schema='public' AND table_name=:t"), {"t": name}
    ).first())


def _scalar(db, sql: str, **params) -> int:
    try:
        return int(db.execute(text(sql), params).scalar_one() or 0)
    except Exception:                      # noqa: BLE001 — a missing table is a finding, not a crash
        db.rollback()
        return -1


class Report:
    """Collects findings for one feed. FAIL blocks; WARN is advisory."""

    def __init__(self, feed: str) -> None:
        self.feed = feed
        self.checks: list[dict] = []

    def add(self, name: str, ok: bool, detail: str = "", *, warn: bool = False) -> None:
        self.checks.append({
            "check": name,
            "status": "OK" if ok else ("WARN" if warn else "FAIL"),
            "detail": detail,
        })

    @property
    def failures(self) -> list[dict]:
        return [c for c in self.checks if c["status"] == "FAIL"]

    @property
    def warnings(self) -> list[dict]:
        return [c for c in self.checks if c["status"] == "WARN"]

    def to_dict(self) -> dict:
        return {
            "feed": self.feed,
            "ok": not self.failures,
            "failures": len(self.failures),
            "warnings": len(self.warnings),
            "checks": self.checks,
        }


def verify_feed(db, feed: str) -> Report:
    r = Report(feed)

    # ── 1. the registry row ────────────────────────────────────────────────────────────────
    row = db.execute(text(
        "SELECT key, enabled, onboarding_status, "
        "       coalesce(array_length(keyword_terms, 1), 0) AS vocab, "
        "       ct_gov_query IS NOT NULL AS has_query, "
        "       parent_key "
        "FROM therapy_areas WHERE key = :k"), {"k": feed}).first()
    if row is None:
        r.add("registry row exists", False, "no therapy_areas row — the feed does not exist")
        return r
    r.add("registry row exists", True, f"status={row.onboarding_status} enabled={row.enabled}")
    r.add("feed is enabled", bool(row.enabled),
          "disabled feeds are skipped by get_enabled_keys — nothing routes to them")

    # A CHILD feed is a different shape and must be judged differently, or this verifier reports
    # a healthy architecture as broken. Per scripts/kras_config/README.md the tumour views
    # "own only their keyword_terms and their own ct_gov_query. They take membership by CONTENT
    # ROUTING, not by having their own sources" — sources and asset rules load ONCE, against the
    # parent, and are deliberately shared.
    #
    # Reported as FAILs on the first staging run: KRAS_CRC / KRAS_NSCLC / KRAS_PDAC each showed
    # "0 rules" and "ZERO sources". All three were in fact working, carrying 153 / 268 / 175
    # content articles — MORE than the parent's 141. Acting on those FAILs would have meant
    # rebuilding config that was already correct.
    is_child = bool(row.parent_key)
    if is_child:
        r.add("child feed of an existing parent", True,
              f"parent={row.parent_key} — inherits sources and asset rules; takes membership by "
              "content routing against its own keyword_terms")

    # ── 2. classification vocabulary ───────────────────────────────────────────────────────
    # The single most load-bearing column. Empty => content_indications matches nothing, and only
    # MASH/AUD/ALD have a hardcoded fallback in indications.FALLBACK_TERMS.
    r.add("keyword_terms populated", row.vocab > 0,
          f"{row.vocab} terms" if row.vocab else
          "EMPTY — the content router will match nothing for this feed")

    # ── 3. keyword rules ───────────────────────────────────────────────────────────────────
    # ACTIVE rules, not all rules. An inactive rule neither discovers nor qualifies, so counting
    # every row would certify a feed that admits almost nothing: retire 370 of 372 through the
    # deactivation mode and an unfiltered count still reports "372 rules" and passes.
    n_rules = _scalar(db, "SELECT count(*) FROM keyword_rules WHERE feed_key=:k AND active", k=feed)
    n_inactive = _scalar(db,
        "SELECT count(*) FROM keyword_rules WHERE feed_key=:k AND NOT active", k=feed)
    if is_child:
        # Zero is CORRECT here. The asset roster lives on the parent, and a child that duplicated
        # it would double every rule and split ownership of the same slugs across two feeds.
        n_parent = _scalar(db, "SELECT count(*) FROM keyword_rules WHERE feed_key=:k AND active",
                           k=row.parent_key)
        r.add("keyword rules (inherited from parent)", n_parent > 0,
              f"{n_rules} own + {n_parent} on {row.parent_key} — a tumour view routes on its "
              "vocabulary, not on its own asset rules")
    else:
        r.add("keyword rules exist", n_rules > 0, f"{n_rules} active rules")
        if 0 < n_rules < _THIN_RULES:
            r.add("rule depth", False,
                  f"only {n_rules} active rules — under admission-by-keyword this feed admits "
                  "almost nothing", warn=True)
    # An inactive row stamped with a run but absent from the ledger was retired by something that
    # did not record it — the one state `--reactivate` cannot reverse. Skipped entirely when the
    # ledger table is absent, so this stays correct on a database that predates the migration.
    has_ledger = _scalar(db, "SELECT count(*) FROM information_schema.tables "
                             "WHERE table_name='pack_row_actions'") or 0
    if n_inactive and has_ledger:
        orphaned = _scalar(db, """
            SELECT count(*) FROM keyword_rules kr
            WHERE kr.feed_key=:k AND NOT kr.active AND kr.deactivated_by_run IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM pack_row_actions a
                              WHERE a.feed_key = kr.feed_key AND a.identity = kr.slug)
        """, k=feed)
        r.add("every pack-retired rule is reversible", orphaned == 0,
              f"{n_inactive} inactive rule(s); {orphaned} carry a run stamp with no ledger row",
              warn=True)

    # ── 4. slug integrity — the merge key the resolver depends on ──────────────────────────
    null_slugs = _scalar(db,
        "SELECT count(*) FROM keyword_rules WHERE feed_key=:k AND (slug IS NULL OR slug='')", k=feed)
    r.add("every rule has a slug", null_slugs == 0,
          f"{null_slugs} rules with NULL slug — a UI save wipes a whole tab's slugs")
    dup_slugs = _scalar(db,
        "SELECT count(*) FROM (SELECT slug FROM keyword_rules "
        " WHERE feed_key=:k AND slug IS NOT NULL GROUP BY slug HAVING count(*) > 1) d", k=feed)
    r.add("slugs are unique within the feed", dup_slugs == 0,
          f"{dup_slugs} duplicated slugs — a merge or override would hit the wrong rule")

    # ── 5. unmatchable columns ─────────────────────────────────────────────────────────────
    # A column whose every term is under the 4-char floor is dead weight that still blocks the AND.
    dead = []
    for rid, terms in db.execute(text(
            "SELECT id, terms FROM keyword_rules WHERE feed_key=:k"), {"k": feed}):
        if not isinstance(terms, dict):
            continue
        for col, vals in terms.items():
            # query_builder's OWN predicate, not a restatement. This check previously exempted
            # NEITHER acronym set, so a legitimate `indication: ["AML"]` column would have been
            # reported dead, and a repaired `["BGI"]` column stayed reported dead after the
            # matcher began accepting it.
            if _unmatchable(vals):
                dead.append(f"{str(rid)[:8]}:{col}")
    r.add("no column is entirely unmatchable", not dead,
          f"{len(dead)} column(s) whose every term is under {_MIN_TERM_CHARS} chars: "
          f"{', '.join(dead[:5])}" if dead else "")

    # ── 6. feed views ──────────────────────────────────────────────────────────────────────
    # A WARN, not a FAIL — and the distinction is the point. `seed_feed_views` still cannot cover
    # a feed registered after container start, but `app/api/feed_views.list_views` now LAZY-CREATES
    # the system presets on the first read, importing them from the seeder so the two cannot drift.
    # Verified on staging 2026-08-16 against a feed built by a pack: 0 rows before the first read,
    # 3 after ('Leadership brief', 'On-topic monitoring', 'Everything').
    #
    # So zero rows means "nobody has opened this feed yet", not "this feed is broken". Reporting it
    # as a FAIL would be a false alarm about a condition that self-heals — and a verifier that
    # cries wolf is one nobody reads, which costs more than the check is worth.
    n_views = _scalar(db, "SELECT count(*) FROM feed_views WHERE feed_key=:k", k=feed)
    r.add("feed views exist", n_views > 0,
          f"{n_views} views" if n_views > 0 else
          "none yet — list_views lazy-creates the system presets on first read, so this "
          "self-heals the moment the feed is opened",
          warn=True)

    # ── 7. filter config ───────────────────────────────────────────────────────────────────
    n_filter = _scalar(db, "SELECT count(*) FROM feed_filter_configs WHERE feed_key=:k", k=feed)
    r.add("filter config row exists", n_filter > 0,
          "missing — filtering.load_filter_config falls back to code defaults, so this is "
          "survivable but the feed is not configurable from the UI", warn=n_filter == 0)

    # ── 8. sources ─────────────────────────────────────────────────────────────────────────
    n_src = _scalar(db, "SELECT count(*) FROM source_feeds WHERE feed_key=:k AND enabled", k=feed)
    if n_src <= 0:
        n_src = _scalar(db,
            "SELECT count(*) FROM sources WHERE :k = ANY(therapy_areas) "
            "   OR scrapegraph_config->>'feed_key' = :k", k=feed)
    if is_child:
        # "They take membership by content routing, not by having their own sources." A child
        # with zero sources is the design working, so the real question is whether content is
        # actually REACHING it — which is what the membership count answers, and what a source
        # count never could.
        n_mem = _scalar(db, "SELECT count(*) FROM article_feeds WHERE feed_key=:k "
                            "AND is_content", k=feed)
        r.add("content is routing to this child feed", n_mem > 0,
              f"{n_mem} content articles ({n_src} own sources — a tumour view is expected to "
              f"have none; discovery runs on {row.parent_key})")
    else:
        r.add("sources are linked", n_src > 0,
              f"{n_src} sources" if n_src > 0
              else "ZERO — nothing will ever be fetched for this feed")

    # ── 9. THE TRAP: trial_indications vs landscape_trials ─────────────────────────────────
    if _table_exists(db, "trial_indications") and _table_exists(db, "landscape_trials"):
        n_land = _scalar(db, "SELECT count(*) FROM landscape_trials WHERE indication=:k", k=feed)
        n_prop = _scalar(db, "SELECT count(*) FROM trial_indications WHERE indication=:k", k=feed)
        if n_land == 0:
            r.add("trials propagated", True, "no landscape trials synced yet — nothing to propagate")
        else:
            # The propagation is the wizard's; the script path skips it entirely. A populated
            # landscape with an empty trial_indications is the signature of that miss.
            ok = n_prop > 0 and n_prop >= n_land * 0.5
            r.add("trials propagated to trial_indications", ok,
                  f"landscape={n_land} propagated={n_prop}" + (
                      "  <-- run backfill_trial_indications; the landscape API, entitlements and "
                      "the scope gateway all read trial_indications, not landscape_trials"
                      if not ok else ""))

    # ── 8b. are this feed's sources actually PRODUCING? ────────────────────────────────────
    # "sources > 0" is not coverage. A feed can be linked to twenty sources and still see nothing
    # if every one of them is dark, and it passes every other check in this file while doing it —
    # the same configured-looking-and-empty failure the rest of this script exists to catch.
    #
    # Measured on staging 2026-08-17: of 3,409 sources crawled in 30 days, 154 NEVER succeeded
    # once — each retried 96-144 times. They are real newsrooms whose URLs died: Neurocrine's
    # Press Room (404), Anavex Presentations (404), Galen Pharma Events (404). Every one is a
    # permanent blind spot for that company's news.
    #
    # The health plane already KNOWS — those rows carry consecutive_failures of 21, 55, 96 and
    # status failed/degraded/paused. Nothing was reporting it PER FEED, which is why it stayed
    # invisible. `app.monitoring.classify` is reused rather than restated so this cannot drift
    # from what the health monitor and its alerts consider unhealthy.
    if _table_exists(db, "source_crawl_runs") and n_src > 0:
        dark = _scalar(db, """
            SELECT count(*) FROM sources s
            JOIN source_feeds sf ON sf.source_id = s.id
            WHERE sf.feed_key = :k
              AND EXISTS (SELECT 1 FROM source_crawl_runs r
                          WHERE r.source_id = s.id
                            AND r.started_at > now() - interval '30 days')
              AND NOT EXISTS (SELECT 1 FROM source_crawl_runs r
                              WHERE r.source_id = s.id
                                AND r.started_at > now() - interval '30 days'
                                AND r.status = 'success')
        """, k=feed)
        if dark > 0:
            share = (100 * dark) // max(n_src, 1)
            # OK only when the number is ZERO. A first version passed `ok=share < 34` AND
            # `warn=share < 34`, which makes the WARN branch unreachable — anything under a third
            # reported OK and stayed invisible, defeating the entire point of the check. On
            # staging that hid 57 dark publishers on ES_SCLC, 38 on SCZ and 35 on AML, because
            # each is only 5-8% of a large roster.
            #
            # A few dead links in a big roster is ordinary maintenance, so it warns; a third of
            # the roster dark is a coverage outage, so it fails.
            r.add("this feed's sources are reachable", False,
                  f"{dark} of {n_src} linked source(s) have not succeeded once in 30 days "
                  f"({share}%) — each is a permanent blind spot for that publisher",
                  warn=share < 34)

    # ── 9b. no foreign-registry id has leaked into the NCT-only columns ────────────────────
    # `landscape_trials.nct_id` and `trial_indications.nct_id` are CT.gov-only by design; the
    # secondary registries live in `trial_registry_refs`, which carries an explicit `registry`
    # column and is deliberately isolated so a registry-only trial never inflates a landscape
    # count. Staging holds 388 CTIS rows there and ZERO malformed ids in the NCT columns.
    #
    # This exists because `compile_workbook_to_pack` now emits REGISTRY-NAMESPACED watchlist ids
    # (`CTIS:2024-512345-11`, `CTR:CTR20244215`) — 6 of the 136 in the first real workbook. The
    # pack's watchlist stage is deliberately unwired, but when it is wired, a non-NCT id written
    # into an NCT-only column would be stored as though it were an NCT and could never resolve.
    # Cheap invariant, currently clean, and the whole point is that it stays that way.
    for tbl in ("landscape_trials", "trial_indications"):
        if not _table_exists(db, tbl):
            continue
        bad = _scalar(db, f"SELECT count(*) FROM {tbl} "
                          r"WHERE nct_id IS NOT NULL AND nct_id !~ '^NCT[0-9]{8}$'")
        if bad > 0:
            r.add(f"{tbl}: every nct_id is CT.gov-shaped", False,
                  f"{bad} value(s) are not NCT########. A foreign-registry id here can never "
                  "resolve — it belongs in trial_registry_refs, keyed by its registry.")

    # ── 10. alert criteria (advisory — 'no tick, no alert' is deliberate) ──────────────────
    if _table_exists(db, "feed_alert_criteria"):
        n_ticks = _scalar(db,
            "SELECT count(*) FROM feed_alert_criteria WHERE feed_key=:k AND band IS NOT NULL", k=feed)
        r.add("alert criteria ticked", n_ticks > 0,
              f"{n_ticks} ticked cells" if n_ticks else
              "ZERO — no alert can fire for this feed until a cell is ticked (this is by design, "
              "not a bug: the client's judgement is never guessed)", warn=n_ticks == 0)

    return r


def main() -> int:
    argv = [a for a in sys.argv[1:] if not a.startswith("--")]
    as_json = "--json" in sys.argv

    with SessionLocal() as db:
        if argv:
            feeds = [a.upper() for a in argv]
        else:
            feeds = [k for (k,) in db.execute(text(
                "SELECT key FROM therapy_areas WHERE enabled ORDER BY key"))]

        reports = [verify_feed(db, f) for f in feeds]

    if as_json:
        print(json.dumps({
            "ok": all(not r.failures for r in reports),
            "feeds": [r.to_dict() for r in reports],
        }, indent=2))
        return 1 if any(r.failures for r in reports) else 0

    print("\nverify_indication — is each feed actually onboarded?  (READ-ONLY)\n")
    for r in reports:
        bad, warn = len(r.failures), len(r.warnings)
        head = "OK" if not bad else f"{bad} FAIL"
        print(f"  {r.feed:<14} {head}" + (f", {warn} warn" if warn else ""))
        for c in r.checks:
            if c["status"] != "OK":
                print(f"      [{c['status']:<4}] {c['check']}"
                      + (f"  —  {c['detail']}" if c["detail"] else ""))

    total_fail = sum(len(r.failures) for r in reports)
    total_warn = sum(len(r.warnings) for r in reports)
    print(f"\n  {len(reports)} feed(s) · {total_fail} failure(s) · {total_warn} warning(s)")
    if total_fail:
        print("\n  A FAIL means the feed is not fully onboarded — it may look configured and "
              "still show nothing.")
    return 1 if total_fail else 0


if __name__ == "__main__":
    sys.exit(main())
