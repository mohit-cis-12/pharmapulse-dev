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
                pack_slugs.add(_slugify(a.get("asset") or asset_terms[0]))
            live = {s for (s,) in db.execute(text(
                "SELECT slug FROM keyword_rules WHERE feed_key=:k AND slug IS NOT NULL"),
                {"k": feed})}
            section("keyword_rules (by slug)", pack_slugs, live,
                    f"{dropped} pack row(s) the loader would drop for having no usable asset term")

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
            live = {(n or "").strip().upper() for (n,) in db.execute(text(
                "SELECT nct_id FROM landscape_trials WHERE nct_id IS NOT NULL "
                "AND indication = :k"), {"k": feed})} - {""}
            section("watchlist (by trial id)", pack_ids, live,
                    "live side is landscape_trials.indication, which is NOT what the API reads "
                    "— trial_indications is; that gap is the propagation stage")

    out["reproduces"] = all(s["reproduces"] for s in out["sections"])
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
        # Deliberately not implemented in this commit. The stage list, the manifest contract and
        # the dry-run report are the parts that must be settled first — and the apply path cannot
        # honestly be called correct until it has been proven by replaying a KNOWN-GOOD pack
        # (KRAS) and reproducing that feed's current config exactly. That replay needs a database.
        # Shipping a write path whose only evidence is its own unit tests is precisely the failure
        # this architecture exists to prevent.
        report["warnings"].append(
            "--apply is not yet wired: the write path lands with the KRAS replay that proves it")

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        _print_human(report, applied=report["applied"])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
