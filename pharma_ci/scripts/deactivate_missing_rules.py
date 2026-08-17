"""The explicit approved deactivation mode the client specification requires.

    "Make missing records inactive only through an explicit approved deactivation mode."

Applying a new pack generation additively is the alternative, and it is not viable: AML goes from
346 rules to 537 with two config generations both live and both matching, so vocabulary the client
retired keeps banding their feed forever. This retires it — by flag, never by DELETE, because a
deleted rule takes the `article_feeds.matched_rule_id` provenance of every article it ever matched
with it.

Four properties make this safe enough to point at a live client feed:

**1. Ownership, not absence.** A row is a candidate only if `owned_by_pack` matches the pack doing
the retiring. `keyword_rules` had no provenance at all before `add_pack_deactivation.py`, so
"missing from the new pack" and "an analyst typed this last week" were the same observation, and a
plain set-difference would have switched off 100% of analyst-authored rules on its first run.
Unowned rows are counted and reported, never touched.

**2. Approval bound to the exact set.** `--approve` takes the SHA-256 the dry run printed over the
candidate slugs. Change the pack, or let the feed drift between review and apply, and the hash
stops matching and the run refuses. That is what makes the mode "approved" rather than a flag
somebody typed.

**3. A blast-radius guard.** A run retiring more than `--max-share` (default 20%) of a feed's
active rules stops and asks for `--force`. The failure this prevents is concrete: the three staged
Remix packs carry only `assets.json`/`manifest.yaml`/`registry.yaml`, and a pack that simply
LACKS an artefact must never be read as declaring it empty.

**4. A ledger, so it is reversible.** `pack_applications` + `pack_row_actions` record every row
retired, with its prior state. Reversal is `--reactivate <run_id>` reading the database — not a
file, because the nearest existing undo journal in this repo writes to `/tmp` inside a container
that `deploy.sh` recycles.

    python scripts/deactivate_missing_rules.py AML packs/AML/assets.json --pack AML-v2
    python scripts/deactivate_missing_rules.py AML packs/AML/assets.json --pack AML-v2 \
        --approve <sha256 from the dry run> --approved-by "dikshant"
    python scripts/deactivate_missing_rules.py --reactivate <run_id>

Dry run is the default, as with every repair tool in this repo.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from scripts.load_keyword_rules_from_assets import (  # noqa: E402
    _clean_asset_terms,
    _parse_google,
    _slugify,
    _synonyms_from_ct,
)

#: Refuse to retire more than this share of a feed's active rules without --force.
_DEFAULT_MAX_SHARE = 0.20


def declared_slugs(assets_path: Path, *, synthesize_missing: bool = False) -> set[str]:
    """The slugs this pack would MAINTAIN, derived exactly as the loader derives them.

    Not simply "every asset in the file". `load_keyword_rules_from_assets` drops any asset whose
    terms clean away to nothing (`_clean_asset_terms`) and never creates a rule for it. If this
    function counted those as declared, the two sets would disagree; if it ignored the cleaning
    entirely, an asset the loader silently skips would look absent and be retired. Reusing the
    loader's own helpers is the only way the sets are guaranteed to mean the same thing.
    """
    data = json.loads(assets_path.read_text(encoding="utf-8"))
    out: set[str] = set()
    for a in data:
        asset_terms, _company = _parse_google(a.get("google_string", ""))
        if not asset_terms and synthesize_missing:
            asset_terms = _synonyms_from_ct(a.get("ct_keyword_string", "")) or [a.get("asset", "")]
        asset_terms = _clean_asset_terms(asset_terms)
        if not asset_terms:
            continue
        out.add((a.get("slug") or "").strip() or _slugify(a.get("asset") or asset_terms[0]))
    return out


def candidate_hash(slugs: list[str]) -> str:
    """A stable fingerprint of the exact set a human approved."""
    return hashlib.sha256("\n".join(sorted(slugs)).encode("utf-8")).hexdigest()


def find_candidates(db, feed_key: str, pack: str, declared: set[str]) -> dict:
    """Rows this pack owns, is still active, and no longer declares — plus what was spared, and why."""
    rows = db.execute(text("""
        SELECT slug, terms, priority, active, owned_by_pack
        FROM keyword_rules
        WHERE feed_key = :k AND slug IS NOT NULL AND slug NOT LIKE 'trial-acro-%'
    """), {"k": feed_key}).all()

    retire, unowned, other_pack, already = [], 0, 0, 0
    active_total = 0
    for slug, terms, priority, active, owner in rows:
        if active:
            active_total += 1
        if slug in declared:
            continue
        if not active:
            already += 1
        elif owner is None:
            unowned += 1                       # an analyst's rule — never ours to retire
        elif owner != pack:
            other_pack += 1                    # a different lineage owns it
        else:
            retire.append({"slug": slug, "terms": terms, "priority": priority})
    return {"retire": retire, "unowned": unowned, "other_pack": other_pack,
            "already_inactive": already, "active_total": active_total}


def _log_run(db, *, feed_key, pack, mode, approved_by, digest, note) -> str:
    run_id = str(uuid.uuid4())
    db.execute(text("""
        INSERT INTO pack_applications
            (run_id, feed_key, pack_name, mode, approved_by, diff_sha256, state, note)
        VALUES (:r, :k, :p, :m, :a, :d, 'running', :n)
    """), {"r": run_id, "k": feed_key, "p": pack, "m": mode, "a": approved_by,
           "d": digest, "n": note})
    return run_id


def do_deactivate(args) -> int:
    feed = args.feed_key.strip().upper()
    declared = declared_slugs(Path(args.assets_json),
                              synthesize_missing=args.synthesize_missing)
    print(f"\ndeactivate_missing_rules — feed {feed}, pack {args.pack!r}"
          f"   [{'APPLY' if args.approve else 'DRY RUN — nothing written'}]\n")
    print(f"  the pack declares {len(declared)} rule(s)")

    with SessionLocal() as db:
        found = find_candidates(db, feed, args.pack, declared)
        retire = found["retire"]
        slugs = [r["slug"] for r in retire]
        digest = candidate_hash(slugs)

        print(f"  the feed has  {found['active_total']} active rule(s)\n")
        print(f"  SPARED — not this pack's to retire:")
        print(f"    {found['unowned']:>5}  written by an analyst (no pack owns them)")
        print(f"    {found['other_pack']:>5}  owned by a different pack lineage")
        print(f"    {found['already_inactive']:>5}  already inactive")
        print(f"\n  TO RETIRE — owned by {args.pack!r}, active, no longer declared: {len(retire)}")
        for r in retire[:15]:
            terms = ", ".join((r["terms"] or {}).get("asset", [])[:3])
            print(f"    [{(r['priority'] or '-')[:6]:<6}] {r['slug'][:44]:<46} {terms[:40]}")
        if len(retire) > 15:
            print(f"    ... and {len(retire) - 15} more")

        if not retire:
            print("\n  Nothing to retire. (If you expected rows here, check that the feed has been")
            print("  --adopt'ed by this pack — an unowned row is never a candidate.)\n")
            return 0

        # The digest is printed BEFORE the blast-radius check on purpose. Refusing first meant an
        # over-guard run never revealed its digest, so --force could not be combined with the
        # --approve it also requires: the run was unapprovable by construction.
        share = len(retire) / max(1, found["active_total"])
        print(f"\n  blast radius: {share:.1%} of active rules")
        print(f"  approval digest: {digest}")

        if share > args.max_share and not args.force:
            print(f"\n  [REFUSED] that is over the {args.max_share:.0%} guard.")
            print("            A pack that is merely MISSING an artefact must never be read as")
            print("            declaring it empty. If this really is intended:")
            print(f"            --force --approve {digest} --approved-by <name>\n")
            return 2

        # `is None`, not falsiness: `--approve ""` is a MALFORMED approval, and treating it as
        # "no approval given" exited 0 having written nothing, which reads exactly like success.
        if args.approve is None:
            print(f"\n  Re-run with --approve {digest} --approved-by <name> to write.\n")
            return 0
        if args.approve != digest:
            print(f"\n  [REFUSED] --approve does not match the candidate set "
                  f"({args.approve[:16] or '(empty)'}… != {digest[:16]}…).")
            print("            The set changed since the dry run you are approving, or the digest")
            print("            was not copied — review it again.\n")
            return 2
        if not args.approved_by:
            print("  [REFUSED] --approved-by is required: the ledger records WHO approved this.\n")
            return 2

        run_id = _log_run(db, feed_key=feed, pack=args.pack, mode="deactivate",
                          approved_by=args.approved_by, digest=digest, note=args.note)
        for r in retire:
            db.execute(text("""
                INSERT INTO pack_row_actions
                    (run_id, entity, feed_key, identity, action, prior_value)
                VALUES (:r, 'keyword_rule', :k, :i, 'deactivate', CAST(:v AS JSONB))
            """), {"r": run_id, "k": feed, "i": r["slug"],
                   "v": json.dumps({"active": True, "priority": r["priority"],
                                    "terms": r["terms"]})})
        db.execute(text("""
            UPDATE keyword_rules SET active = FALSE, deactivated_by_run = CAST(:r AS UUID)
            WHERE feed_key = :k AND slug = ANY(:s) AND active
        """), {"r": run_id, "k": feed, "s": slugs})
        db.execute(text("UPDATE pack_applications SET state='done', finished_at=now() "
                        "WHERE run_id = CAST(:r AS UUID)"), {"r": run_id})
        db.commit()

    from app.indications import bump_registry_version
    bump_registry_version()
    print(f"\n  {len(retire)} rule(s) retired.  run_id = {run_id}")
    print(f"  Reverse with:  python scripts/deactivate_missing_rules.py --reactivate {run_id}\n")
    return 0


def do_reactivate(run_id: str) -> int:
    print(f"\ndeactivate_missing_rules — REACTIVATING run {run_id}\n")
    with SessionLocal() as db:
        run = db.execute(text("SELECT feed_key, pack_name, state FROM pack_applications "
                              "WHERE run_id = CAST(:r AS UUID)"), {"r": run_id}).first()
        if run is None:
            print("  No such run.\n")
            return 2
        feed, pack, _state = run
        # Restore ONLY rows still carrying this run's stamp. A row a human has since disabled
        # by hand has `deactivated_by_run = NULL`, and their decision outranks this rollback.
        n = db.execute(text("""
            UPDATE keyword_rules SET active = TRUE, deactivated_by_run = NULL
            WHERE feed_key = :k AND deactivated_by_run = CAST(:r AS UUID) AND NOT active
        """), {"k": feed, "r": run_id}).rowcount
        db.execute(text("""
            INSERT INTO pack_row_actions (run_id, entity, feed_key, identity, action)
            SELECT run_id, entity, feed_key, identity, 'reactivate'
            FROM pack_row_actions WHERE run_id = CAST(:r AS UUID) AND action = 'deactivate'
        """), {"r": run_id})
        db.execute(text("UPDATE pack_applications SET state='reversed' "
                        "WHERE run_id = CAST(:r AS UUID)"), {"r": run_id})
        db.commit()
    from app.indications import bump_registry_version
    bump_registry_version()
    print(f"  {n} rule(s) returned to active on {feed} (pack {pack}).")
    print("  Rows a human disabled since the run were left alone.\n")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("feed_key", nargs="?", help="e.g. AML")
    ap.add_argument("assets_json", nargs="?", help="the NEW pack's assets.json")
    ap.add_argument("--pack", help="pack lineage that owns the rows (e.g. AML-v2)")
    ap.add_argument("--approve", help="the digest printed by the dry run")
    ap.add_argument("--approved-by", help="who approved it — recorded in the ledger")
    ap.add_argument("--note", default=None)
    ap.add_argument("--max-share", type=float, default=_DEFAULT_MAX_SHARE)
    ap.add_argument("--force", action="store_true", help="override the blast-radius guard")
    ap.add_argument("--synthesize-missing", action="store_true",
                    help="match the loader's flag, so the declared set agrees with what it wrote")
    ap.add_argument("--reactivate", metavar="RUN_ID", help="reverse a previous run")
    args = ap.parse_args()

    if args.reactivate:
        return do_reactivate(args.reactivate)
    if not (args.feed_key and args.assets_json and args.pack):
        ap.error("feed_key, assets_json and --pack are required (or use --reactivate)")
    return do_deactivate(args)


if __name__ == "__main__":
    sys.exit(main())
