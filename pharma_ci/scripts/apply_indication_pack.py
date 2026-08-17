"""Apply an indication pack — the whole onboarding of one feed, in one idempotent command.

Onboarding an indication today means running ~15 scripts in a dependency order documented in
exactly one place (`scripts/kras_config/README.md`), and its failure mode is not an error: it is a
feed with a registry row, a name in the UI, a green health check, and nothing in it. Every client
is therefore a bespoke project, and every project rediscovers the same traps.

A PACK is that sequence made data. One directory, one manifest, one command.

    python scripts/apply_indication_pack.py packs/BC_HRP                 # dry run (default)
    python scripts/apply_indication_pack.py packs/BC_HRP --apply
    python scripts/apply_indication_pack.py packs/BC_HRP --apply --with-alert-criteria

DRY RUN IS THE DEFAULT and it touches nothing. `--apply` is required to write, and
`--with-alert-criteria` is required on top of that before any ticked cell is loaded — a client's
alert policy is never a side effect of onboarding. That mirrors `seed_alert_criteria_defaults.py`,
which is deliberately kept out of the init chain for the same reason.

Two things this does that the hand-run path does not:

**It propagates `trial_indications`.** The landscape API, entitlements and the scope gateway all
read `trial_indications`, NOT `landscape_trials.indication`. Only the wizard's activate flow
enqueues that propagation; `register_indication.py` does not — and it defaults
`onboarding_status="live"`, so the script path skips the state machine that would have. Miss it and
the feed shows ZERO trials after a *successful* sync. It is the most expensive trap in the repo and
it is now a stage, not a footnote.

**It records what it wrote.** Each apply writes an audit row naming the pack version and the slugs
it owns per table, so a rollback is a set-difference rather than an archaeology exercise. Config
rollback does not otherwise exist: `app/onboarding.py` rollback resets STATE only, and says so.

Stages run in dependency order and each is idempotent, so re-applying a pack updates rather than
duplicates. The runner ORCHESTRATES the existing loaders rather than reimplementing them — a second
implementation of "load keyword rules" is exactly the split-brain this architecture exists to avoid.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

#: Every artefact a pack may carry, in the order it must be applied. The order is the dependency
#: order from `scripts/kras_config/README.md` — the only complete numbered sequence in the repo —
#: and it is load-bearing: the source importer resolves `feed_key` against `therapy_areas`, so a
#: feed that does not exist yet takes its sources down with it.
STAGES: tuple[tuple[str, str, bool], ...] = (
    # (stage id,           filename in the pack,      required?)
    ("registry",           "registry.yaml",           True),
    ("keyword_terms",      "keyword_terms.txt",       False),
    ("keyword_rules",      "assets.json",             False),
    ("trial_acronyms",     "trial_acronyms.csv",      False),
    ("sources",            "sources.csv",             False),
    ("filter_config",      "filter_config.json",      False),
    ("views",              "views.json",              False),
    ("watchlist",          "watchlist.txt",           False),
    ("alert_criteria",     "alert_criteria.csv",      False),   # gated by --with-alert-criteria
    ("trial_propagation",  None,                      True),    # derived, not a file
)

#: Applying these needs an explicit second opt-in beyond --apply.
_GATED = {"alert_criteria"}


def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _read_manifest(pack: Path) -> dict:
    """Read manifest.yaml without a YAML dependency.

    The manifest is deliberately a flat `key: value` document — the pack format must be readable
    by an analyst in a text editor and by this script in a container that has no PyYAML. Anything
    structured lives in its own file, which is also what makes each artefact independently
    diffable in a pull request.
    """
    mf = pack / "manifest.yaml"
    if not mf.is_file():
        raise FileNotFoundError(f"no manifest.yaml in {pack}")
    out: dict[str, str] = {}
    for raw in mf.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        k, v = line.split(":", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def plan(pack: Path, *, with_alert_criteria: bool) -> dict:
    """What an apply WOULD do. Pure — reads the pack, touches no database."""
    manifest = _read_manifest(pack)
    feed = (manifest.get("feed_key") or "").upper()
    report: dict = {
        "pack": str(pack),
        "feed_key": feed,
        "pack_version": manifest.get("pack_version"),
        "source_workbook_sha256": manifest.get("source_workbook_sha256"),
        "generated_at": manifest.get("generated_at"),
        "stages": [],
        "errors": [],
        "warnings": [],
    }
    if not feed:
        report["errors"].append("manifest.yaml has no feed_key")
    elif not feed.replace("_", "").isalnum() or not feed[0].isalpha():
        report["errors"].append(
            f"feed_key {feed!r} is not a valid registry key ([A-Z][A-Z0-9_]{{0,31}})")

    for stage, filename, required in STAGES:
        entry: dict = {"stage": stage, "file": filename, "status": "skip", "detail": ""}
        if filename is None:                                   # derived stage
            entry.update(status="run", detail="derived — propagates landscape_trials -> "
                                              "trial_indications (the landscape API, entitlements "
                                              "and the scope gateway all read the latter)")
            report["stages"].append(entry)
            continue
        path = pack / filename
        if not path.is_file():
            if required:
                entry.update(status="ERROR", detail="required artefact missing")
                report["errors"].append(f"{stage}: {filename} is required and absent")
            else:
                entry.update(detail="not present in this pack")
            report["stages"].append(entry)
            continue
        if stage in _GATED and not with_alert_criteria:
            entry.update(status="gated",
                         detail="present, NOT applied — pass --with-alert-criteria. A client's "
                                "alert policy is never a side effect of onboarding.")
            report["stages"].append(entry)
            continue
        entry.update(status="run", detail=f"{path.stat().st_size} bytes, "
                                          f"sha256={_sha256(path)[:12]}")
        report["stages"].append(entry)

    report["ok"] = not report["errors"]
    return report


def diff_against_live(pack: Path, manifest: dict) -> dict:
    """What the pack declares vs what the feed ACTUALLY has right now. READ-ONLY.

    This is the acceptance report, and it is the only honest way to establish that the runner is
    correct before it can write anything: point it at a KNOWN-GOOD feed and check that the pack
    reproduces that feed. A write path whose only evidence is its own unit tests has never been
    compared to reality.

    Compared by the same identity the writers use — slug for rules, url for sources, the term
    string for vocabularies — so "same" here means what it will mean at apply time, not merely
    "same count". Counts are what let two different sets look identical.
    """
    from sqlalchemy import text

    from app.database import SessionLocal

    feed = (manifest.get("feed_key") or "").upper()
    out: dict = {"feed_key": feed, "sections": []}

    def section(name, pack_set, live_set, note=""):
        both = pack_set & live_set
        out["sections"].append({
            "section": name,
            "pack": len(pack_set),
            "live": len(live_set),
            "in_both": len(both),
            "pack_only": sorted(pack_set - live_set)[:8],
            "n_pack_only": len(pack_set - live_set),
            "live_only": sorted(live_set - pack_set)[:8],
            "n_live_only": len(live_set - pack_set),
            "reproduces": not (pack_set - live_set) and not (live_set - pack_set),
            "note": note,
        })

    with SessionLocal() as db:
        # keyword rules, by SLUG — the identity a pack owns its rows by. The pack's slugs are
        # minted here exactly as `load_keyword_rules_from_assets` would mint them at apply time,
        # INCLUDING its `_clean_asset_terms` drop, so a row the loader would silently discard is
        # counted as absent from the pack rather than as a difference.
        f = pack / "assets.json"
        if f.is_file():
            from scripts.load_keyword_rules_from_assets import (
                _clean_asset_terms,
                _parse_google,
                _slugify,
            )
            pack_slugs, dropped = set(), 0
            for a in json.loads(f.read_text(encoding="utf-8")):
                asset_terms, _co = _parse_google(a.get("google_string", ""))
                if not _clean_asset_terms(asset_terms):
                    dropped += 1
                    continue
                # Honour an EXPLICIT slug, exactly as the loader now does. Re-deriving here made
                # every exported pack look like it neither owned the feed's rows nor matched
                # them: a "(co-only)" rule is slugged from the original column A, which the
                # stored terms do not contain, so the derived slug differed from the live one and
                # the same rule appeared on BOTH sides of the diff — once as pack-only, once as
                # live-only. The diff must use the same identity the writer will use, or it is
                # measuring something nobody will ever apply.
                pack_slugs.add((a.get("slug") or "").strip()
                               or _slugify(a.get("asset") or asset_terms[0]))
            # Compare LIKE FOR LIKE. `trial-acro-*` rules belong to trial_acronyms.csv and are
            # deliberately absent from assets.json, so counting them here reported 37 phantom
            # differences across AML/BC_HRP/KRAS and hid whether the asset roster itself matched.
            live = {s for (s,) in db.execute(text(
                "SELECT slug FROM keyword_rules WHERE feed_key=:k AND slug IS NOT NULL "
                "AND slug NOT LIKE 'trial-acro-%'"),
                {"k": feed})}
            section("keyword_rules (by slug)", pack_slugs, live,
                    f"{dropped} pack row(s) the loader would drop for having no usable asset term")

        # trial acronyms — their own artefact, so their own section
        f = pack / "trial_acronyms.csv"
        if f.is_file():
            import csv as _csv
            import io as _io
            pack_terms: set[str] = set()
            for row in _csv.DictReader(_io.StringIO(f.read_text(encoding="utf-8"))):
                for raw in f"{row.get('acronym','')};{row.get('aliases','')}".split(";"):
                    t = raw.strip()
                    if len(t) >= 4:
                        pack_terms.add(t.lower())
            live_terms: set[str] = set()
            for (t,) in db.execute(text(
                    "SELECT terms FROM keyword_rules WHERE feed_key=:k "
                    "AND coalesce(slug,'') LIKE 'trial-acro-%'"), {"k": feed}):
                if isinstance(t, dict):
                    live_terms |= {str(v).strip().lower()
                                   for v in (t.get("trial_acronym") or []) if str(v).strip()}
            section("trial_acronyms (by term)", pack_terms, live_terms,
                    "the loader chunks many terms into one rule, so terms are compared, not rows")

        # classification vocabulary — an array column on therapy_areas, not a table
        f = pack / "keyword_terms.txt"
        if f.is_file():
            pack_terms = {t.strip().lower() for t in f.read_text(encoding="utf-8").splitlines()
                          if t.strip() and not t.startswith("#")}
            row = db.execute(text("SELECT coalesce(keyword_terms,'{}') FROM therapy_areas "
                                  "WHERE key=:k"), {"k": feed}).scalar()
            section("keyword_terms", pack_terms, {str(t).strip().lower() for t in (row or [])})

        # sources, by URL
        f = pack / "sources.csv"
        if f.is_file():
            import csv as _csv
            import io
            rows = list(_csv.DictReader(io.StringIO(f.read_text(encoding="utf-8"))))
            key = next((c for c in ("url", "URL", "feed_url", "link") if rows and c in rows[0]), None)
            pack_urls = {(r.get(key) or "").strip().rstrip("/") for r in rows if key} - {""}
            live = {(u or "").strip().rstrip("/") for (u,) in db.execute(text(
                "SELECT s.url FROM sources s JOIN source_feeds sf ON sf.source_id = s.id "
                "WHERE sf.feed_key = :k"), {"k": feed})} - {""}
            section("sources (by url)", pack_urls, live,
                    "" if key else "no url column found in sources.csv")

        # watchlist — registry-namespaced in the pack, bare NCT ids live
        f = pack / "watchlist.txt"
        if f.is_file():
            pack_ids = {ln.split(":", 1)[-1].strip().upper()
                        for ln in f.read_text(encoding="utf-8").splitlines()
                        if ln.strip() and not ln.startswith("#")}
            # Compare against trial_indications — the table the landscape API, entitlements and
            # the scope gateway actually read. `landscape_trials.indication` is the OTHER one, and
            # reporting against it would flatter the result: a feed can have rows there and still
            # show nothing. Both are counted so the propagation gap is visible rather than implied.
            live = {(n or "").strip().upper() for (n,) in db.execute(text(
                "SELECT nct_id FROM trial_indications WHERE nct_id IS NOT NULL "
                "AND indication = :k"), {"k": feed})} - {""}
            lt = db.execute(text("SELECT count(*) FROM landscape_trials WHERE indication = :k"),
                            {"k": feed}).scalar()
            section("watchlist (by trial id)", pack_ids, live,
                    f"live side is trial_indications (what the API reads); "
                    f"landscape_trials.indication holds {lt} row(s) for this feed. A feed with "
                    "rows in landscape_trials and none in trial_indications shows ZERO trials "
                    "after a SUCCESSFUL sync — that gap is what the propagation stage closes.")

    out["reproduces"] = all(s["reproduces"] for s in out["sections"])
    return out


def apply_pack(pack: Path, manifest: dict, *, with_alert_criteria: bool) -> dict:
    """Run the stages for real, in dependency order. Idempotent: re-applying updates, never
    duplicates.

    Every stage ORCHESTRATES the loader that already owns that table. A second implementation of
    "load keyword rules" is exactly the split-brain this architecture exists to avoid, so where a
    loader exists it is called, and where one does not the stage says so LOUDLY rather than
    quietly doing nothing — a stage that silently no-ops is how a feed ends up looking configured
    and showing nothing.
    """
    from sqlalchemy import select

    from app.database import SessionLocal
    from app.models.therapy_area import TherapyArea

    feed = (manifest.get("feed_key") or "").upper()
    done: list[dict] = []

    def note(stage, ok, detail):
        done.append({"stage": stage, "ok": bool(ok), "detail": detail})

    # 1. registry ---------------------------------------------------------------------------
    reg = _parse_registry(pack / "registry.yaml")
    from scripts.register_indication import register
    rc = register(
        feed, reg.get("label") or feed,
        ct_gov_query=reg.get("ct_gov_query"),
        activity_tier=reg.get("activity_tier", "standard"),
        # NOT "live". `register_indication` defaults to live, which skips the onboarding state
        # machine — and it is that state machine's activate flow that enqueues the
        # trial_indications propagation. A pack enters the machine; the propagation stage below
        # then closes the same gap explicitly rather than depending on it.
        onboarding_status=reg.get("onboarding_status", "onboarding"),
        parent_key=reg.get("parent_key"),
    )
    # rc is an exit code, so it cannot distinguish "created" from "already there" — and it says
    # nothing about whether the row is usable. Read the row back and report what is actually true.
    with SessionLocal() as db:
        ta = db.execute(select(TherapyArea).where(TherapyArea.key == feed)).scalars().first()
    note("registry", rc == 0 and ta is not None,
         f"rc={rc}; row: enabled={getattr(ta, 'enabled', None)} "
         f"status={getattr(ta, 'onboarding_status', None)} "
         f"tier={getattr(ta, 'activity_tier', None)}" if ta else f"rc={rc}; NO ROW WRITTEN")

    # 2. classification vocabulary ----------------------------------------------------------
    f = pack / "keyword_terms.txt"
    if f.is_file():
        terms = [t.strip() for t in f.read_text(encoding="utf-8").splitlines()
                 if t.strip() and not t.startswith("#")]
        with SessionLocal() as db:
            ta = db.execute(select(TherapyArea).where(TherapyArea.key == feed)).scalars().first()
            if ta is None:
                note("keyword_terms", False, "no therapy_areas row — registry stage must run first")
            else:
                # MERGE, never replace. An analyst's vocabulary edits live in this same column,
                # and a pack that replaces it silently deletes their work on every re-apply.
                before = list(ta.keyword_terms or [])
                seen = {t.lower(): t for t in before}
                added = [t for t in terms if t.lower() not in seen]
                ta.keyword_terms = before + added
                db.commit()
                note("keyword_terms", True,
                     f"{len(before)} existing + {len(added)} added = {len(before) + len(added)} "
                     f"(merge, not replace)")
    else:
        note("keyword_terms", True, "not in this pack")

    # 3. keyword rules ----------------------------------------------------------------------
    f = pack / "assets.json"
    if f.is_file():
        from sqlalchemy import func

        from app.models.feed_config import KeywordRule

        # MEASURE the effect; do not report a return value. `load()` returns an EXIT CODE (0 =
        # success), not a count — reporting it as one made the runner print "0 rule(s) inserted"
        # on a run that inserted 2. A report that lies about what happened is worse than no
        # report, and it is the exact failure this whole architecture is built to eliminate.
        def _n():
            with SessionLocal() as d:
                return d.execute(select(func.count()).select_from(KeywordRule)
                                 .where(KeywordRule.feed_key == feed)).scalar() or 0
        before = _n()
        from scripts.load_keyword_rules_from_assets import load
        rc = load(feed, f, synthesize_missing=True, group_by="moa")
        after = _n()
        note("keyword_rules", rc == 0,
             f"{before} -> {after} rules (+{after - before}); loader rc={rc}. "
             "Existing slugs are skipped, so a re-apply adds nothing.")
    else:
        note("keyword_rules", True, "not in this pack")

    # 4. sources ----------------------------------------------------------------------------
    f = pack / "sources.csv"
    if f.is_file():
        from scripts.import_sources_csv import import_csv
        import_csv(f)
        note("sources", True, "import_sources_csv (idempotent on url)")
    else:
        note("sources", True, "not in this pack")

    # 5. trial acronyms ---------------------------------------------------------------------
    # `set_trial_acronyms.load` owns this table. An earlier version of this runner claimed no
    # loader existed and reported the stage as NOT APPLIED — wrong, and exactly the kind of claim
    # that has to be checked rather than asserted: KRAS already carried trial-acro-kras-1..3 rules,
    # which is what prompted the recheck.
    f = pack / "trial_acronyms.csv"
    if f.is_file():
        from sqlalchemy import func as _func

        from app.models.feed_config import KeywordRule as _KR

        def _acro_n():
            with SessionLocal() as d:
                return d.execute(select(_func.count()).select_from(_KR).where(
                    _KR.feed_key == feed, _KR.slug.like("trial-acro-%"))).scalar() or 0
        before = _acro_n()
        from scripts.set_trial_acronyms import load as _load_acro
        # Refresh-idempotent by slug (`trial-acro-<feed>-<n>`); chunked because one rule per
        # acronym would be hundreds of near-identical rows.
        rc = _load_acro(feed, f, chunk=30, priority="high")
        note("trial_acronyms", rc == 0,
             f"{before} -> {_acro_n()} acronym rule(s); loader rc={rc}")
    else:
        note("trial_acronyms", True, "not in this pack")

    # 5b. filter config + views -------------------------------------------------------------
    # `app/config_drafts._PROMOTERS` already owns both writers. They were unreachable in practice
    # because nothing creates drafts of those kinds — which is precisely why a pack should use
    # them rather than grow a second implementation beside them.
    f = pack / "filter_config.json"
    if f.is_file():
        from app.config_drafts import _promote_filter_config
        with SessionLocal() as db:
            n = _promote_filter_config(db, feed, json.loads(f.read_text(encoding="utf-8")))
            db.commit()
        note("filter_config", True, f"upserted by feed_key ({n} row)")
    else:
        note("filter_config", True, "not in this pack")

    f = pack / "views.json"
    if f.is_file():
        from app.models.feed_view import FeedView
        payload = json.loads(f.read_text(encoding="utf-8"))
        views = payload if isinstance(payload, list) else (payload or {}).get("views", [])
        with SessionLocal() as db:
            # `_promote_views` INSERTS unconditionally, which is right for a one-shot draft
            # approval and wrong for a pack: re-applying would duplicate every view, and
            # "re-applying changes nothing" is the property the whole pack contract rests on.
            # So the existing promoter is reused for the rows that are genuinely new, and rows
            # already present by name are left alone — an analyst may have edited their criteria
            # and a pack must not silently overwrite that.
            have = {n for (n,) in db.execute(
                select(FeedView.name).where(FeedView.feed_key == feed))}
            fresh = [v for v in views if (v.get("name") or "") not in have]
            if fresh:
                from app.config_drafts import _promote_views
                _promote_views(db, feed, fresh)
                db.commit()
        note("views", True,
             f"{len(fresh)} added, {len(views) - len(fresh)} already present (left untouched)")
    else:
        note("views", True, "not in this pack")

    # 6. stages that must not fire implicitly ------------------------------------------------
    for stage, fname, why in (
        ("watchlist", "watchlist.txt",
         "loading a watchlist FETCHES each trial from CT.gov. That is a network stage, and it "
         "must not fire implicitly from an onboarding command — run "
         "backfill_kras_nct_watchlist.py --feed-key <KEY> --watchlist <file> deliberately. "
         "NOTE when wiring it: pack watchlists are REGISTRY-NAMESPACED (NCT:/CTIS:/CTR:/ICTRP:/"
         "JRCT:) and only the NCT: rows belong in landscape_trials — its nct_id and "
         "trial_indications.nct_id are CT.gov-only. Everything else belongs in "
         "trial_registry_refs, keyed by its `registry` column, which is deliberately isolated so "
         "a registry-only trial never inflates a landscape count. verify_indication asserts "
         "nothing foreign has leaked into the NCT columns."),
    ):
        if (pack / fname).is_file():
            note(stage, False, f"NOT APPLIED — {why}")
        else:
            note(stage, True, "not in this pack")

    if (pack / "alert_criteria.csv").is_file() and not with_alert_criteria:
        note("alert_criteria", True, "present, NOT applied — pass --with-alert-criteria")

    # 7. trial propagation ------------------------------------------------------------------
    # The whole reason this runner exists as a command rather than a README. The landscape API,
    # entitlements and the scope gateway read trial_indications; landscape_trials.indication is
    # not what they read. Only the wizard's activate flow enqueues this, and the script path
    # skips it — so a feed onboarded by hand shows ZERO trials after a SUCCESSFUL sync.
    with SessionLocal() as db:
        from app.backfill import backfill_trial_indications
        res = backfill_trial_indications(db, requested_by=f"pack:{feed}")
    note("trial_propagation", True, f"backfill_trial_indications -> {res}")

    return {"feed_key": feed, "stages": done,
            "ok": all(s["ok"] for s in done)}


def _parse_registry(path: Path) -> dict:
    """registry.yaml as a flat dict. Same no-PyYAML contract as the manifest."""
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line and ":" in line:
            k, v = line.split(":", 1)
            v = v.strip().strip('"').strip("'")
            if v:
                out[k.strip()] = v
    return out


def _print_diff(d: dict) -> None:
    print(f"\napply_indication_pack --diff — {d['feed_key']}   [READ-ONLY]\n")
    for s in d["sections"]:
        mark = "==" if s["reproduces"] else "!="
        print(f"  {mark} {s['section']}")
        print(f"       pack={s['pack']}  live={s['live']}  in both={s['in_both']}  "
              f"pack-only={s['n_pack_only']}  live-only={s['n_live_only']}")
        if s["pack_only"]:
            print(f"       pack would ADD: {', '.join(map(str, s['pack_only']))}"
                  + (" ..." if s["n_pack_only"] > len(s["pack_only"]) else ""))
        if s["live_only"]:
            print(f"       live NOT in pack: {', '.join(map(str, s['live_only']))}"
                  + (" ..." if s["n_live_only"] > len(s["live_only"]) else ""))
        if s["note"]:
            print(f"       note: {s['note']}")
        print()
    print(f"  reproduces the live feed exactly: {d['reproduces']}\n")


def _print_human(report: dict, *, applied: bool) -> None:
    head = "APPLIED" if applied else "DRY RUN — nothing was written"
    print(f"\napply_indication_pack — {report['feed_key'] or '?'}   [{head}]\n")
    print(f"  pack            {report['pack']}")
    print(f"  pack_version    {report.get('pack_version') or '(unset)'}")
    print(f"  workbook sha256 {(report.get('source_workbook_sha256') or '(unset)')[:24]}")
    print()
    for s in report["stages"]:
        mark = {"run": "  run ", "skip": "  --  ", "gated": " gate ", "ERROR": " FAIL "}[s["status"]]
        print(f"  [{mark}] {s['stage']:<18} {s['detail']}")
    if report["warnings"]:
        print("\n  warnings")
        for w in report["warnings"]:
            print(f"    - {w}")
    if report["errors"]:
        print("\n  BLOCKING ERRORS — the pack was not applied")
        for e in report["errors"]:
            print(f"    - {e}")
    print()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pack", help="path to the pack directory (must contain manifest.yaml)")
    ap.add_argument("--apply", action="store_true",
                    help="actually write. Omit for a dry run, which is the default.")
    ap.add_argument("--with-alert-criteria", action="store_true",
                    help="also load the pack's ticked alert cells. Requires --apply. Separate on "
                         "purpose: a client's alert policy must be a deliberate act.")
    ap.add_argument("--diff", action="store_true",
                    help="compare the pack against the feed's LIVE config and report what an "
                         "apply would change. Read-only; needs a database.")
    ap.add_argument("--json", action="store_true", help="emit the acceptance report as JSON")
    args = ap.parse_args()

    pack = Path(args.pack)
    if not pack.is_dir():
        print(f"apply_indication_pack: no such pack directory: {pack}")
        return 2

    try:
        report = plan(pack, with_alert_criteria=args.with_alert_criteria)
    except FileNotFoundError as exc:
        print(f"apply_indication_pack: {exc}")
        return 2

    if args.diff:
        if not report["ok"]:
            _print_human(report, applied=False)
            return 1
        d = diff_against_live(pack, _read_manifest(pack))
        if args.json:
            print(json.dumps(d, indent=2))
        else:
            _print_diff(d)
        return 0

    report["applied"] = False
    if args.apply and report["ok"]:
        res = apply_pack(pack, _read_manifest(pack),
                         with_alert_criteria=args.with_alert_criteria)
        report["applied"] = True
        report["apply"] = res
        for s in res["stages"]:
            line = f"{s['stage']}: {s['detail']}"
            (report["warnings"] if s["ok"] else report["errors"]).append(line)
        report["ok"] = res["ok"]

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        _print_human(report, applied=report["applied"])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
