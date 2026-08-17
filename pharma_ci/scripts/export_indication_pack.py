"""READ-ONLY: turn a LIVE feed into a pack — the inverse of `apply_indication_pack.py`.

Twelve of thirteen feeds exist only as database rows. A clean clone therefore builds an almost
empty app, a feed cannot be rebuilt after a bad edit, and "what changed?" has no answer because
there is nothing to diff against. `apply_indication_pack.py` can build a feed FROM a pack; until
now nothing could produce the pack.

    python scripts/export_indication_pack.py BC_HRP --out packs/BC_HRP
    python scripts/export_indication_pack.py --all --out-dir packs

Writes files, reads the database, changes nothing.

**Slugs are exported verbatim, and that is the whole trick.** `load_keyword_rules_from_assets`
normally DERIVES a slug from the workbook's asset name — but the live rows were slugged from the
original column A, which the stored terms no longer contain ("BMS (co-only)" appears nowhere in
`{"asset": [...], "company": ["BMS"]}`). Re-deriving would mint a new slug for every row, so the
pack would DUPLICATE the feed rather than describe it, and rollback-by-slug-set would match
nothing. The loader was taught to honour an explicit `slug` for exactly this round trip.

The acceptance test is `apply_indication_pack.py <pack> --diff` reporting zero drift against the
feed it came from: a pack that cannot reproduce its own source feed is not a backup of anything.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402


def _rows(db, sql: str, **kw) -> list:
    try:
        return list(db.execute(text(sql), kw))
    except Exception:                      # noqa: BLE001 — a missing table is a skipped artefact
        db.rollback()
        return []


def export_feed(db, feed: str, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    written: dict[str, int] = {}

    # ---- registry -------------------------------------------------------------------------
    reg = _rows(db, "SELECT key, label, ct_gov_query, activity_tier, onboarding_status, "
                    "parent_key, enabled FROM therapy_areas WHERE key = :k", k=feed)
    if not reg:
        raise SystemExit(f"export_indication_pack: {feed} has no therapy_areas row")
    r = reg[0]
    lines = [f"key: {r[0]}", f"label: {r[1] or r[0]}"]
    if r[2]:
        lines.append(f"ct_gov_query: {r[2]}")
    lines += [f"activity_tier: {r[3] or 'standard'}",
              f"onboarding_status: {r[4] or 'live'}"]
    if r[5]:
        lines.append(f"parent_key: {r[5]}")
    (out / "registry.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    written["registry.yaml"] = len(lines)

    # ---- classification vocabulary --------------------------------------------------------
    vocab = _rows(db, "SELECT unnest(coalesce(keyword_terms, '{}')) FROM therapy_areas "
                      "WHERE key = :k", k=feed)
    if vocab:
        (out / "keyword_terms.txt").write_text(
            f"# {feed} content vocabulary -> therapy_areas.keyword_terms\n"
            f"# exported from the live feed; edit here, re-apply to update.\n"
            + "\n".join(str(v[0]) for v in vocab) + "\n", encoding="utf-8")
        written["keyword_terms.txt"] = len(vocab)

    # ---- keyword rules ---------------------------------------------------------------------
    # Only the ASSET tab: trial-acronym rules are owned by `set_trial_acronyms` and re-exporting
    # them here would have two artefacts writing the same rows.
    kr = _rows(db, "SELECT slug, terms, priority, group_no FROM keyword_rules "
                   "WHERE feed_key = :k AND coalesce(slug,'') NOT LIKE 'trial-acro-%' "
                   "ORDER BY position, slug", k=feed)
    assets = []
    for slug, terms, priority, group_no in kr:
        if not isinstance(terms, dict) or not terms:
            continue
        cols = [(c, [str(t).strip() for t in (terms.get(c) or []) if str(t).strip()])
                for c in ("asset", "indication", "company", "trial_acronym", "trial_id")]
        google = " AND ".join("(" + " OR ".join(f'"{t}"' for t in v) + ")"
                              for _c, v in cols if v)
        if not google:
            continue
        entry = {
            # Verbatim — see the module docstring. Without this the pack duplicates the feed.
            "slug": slug,
            "asset": (dict(cols).get("asset") or [slug or feed])[0],
            "company": "; ".join(dict(cols).get("company") or []),
            "google_string": google,
            "priority": priority or "medium",
        }
        if group_no:
            entry["group_no"] = group_no
        assets.append(entry)
    if assets:
        (out / "assets.json").write_text(json.dumps(assets, indent=1, ensure_ascii=False),
                                         encoding="utf-8")
        written["assets.json"] = len(assets)

    # ---- trial acronyms --------------------------------------------------------------------
    # These rules are EXCLUDED from assets.json because `set_trial_acronyms` owns them — but
    # excluding them without exporting them here meant a rebuild silently dropped every one:
    # 26 on AML, 8 on BC_HRP, 3 on KRAS. `--diff` caught it (pack-only 0, live-only 37, all
    # trial-acro-*), which is exactly what the acceptance test is for.
    #
    # The loader chunks many acronyms into one rule and reads only `acronym` and `aliases`, so
    # the terms are flattened back out one per row. The other columns of a hand-authored
    # workbook (asset, company, setting, phase) are curation context the rule does not carry and
    # cannot be recovered from it — they are left blank rather than invented.
    acro = _rows(db, "SELECT terms FROM keyword_rules WHERE feed_key = :k "
                     "AND coalesce(slug,'') LIKE 'trial-acro-%' ORDER BY position", k=feed)
    terms_out: list[str] = []
    seen_t: set[str] = set()
    for (t,) in acro:
        if not isinstance(t, dict):
            continue
        for v in (t.get("trial_acronym") or []):
            v = str(v).strip()
            if v and v.lower() not in seen_t:
                seen_t.add(v.lower())
                terms_out.append(v)
    if terms_out:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["acronym", "aliases", "asset", "company", "setting", "phase", "confidence"])
        for t in terms_out:
            w.writerow([t, "", "", "", "", "", ""])
        (out / "trial_acronyms.csv").write_text(buf.getvalue(), encoding="utf-8")
        written["trial_acronyms.csv"] = len(terms_out)

    # ---- sources ---------------------------------------------------------------------------
    src = _rows(db, "SELECT s.url, s.name, cast(s.source_type as text), s.trust_score "
                    "FROM sources s JOIN source_feeds sf ON sf.source_id = s.id "
                    "WHERE sf.feed_key = :k ORDER BY s.url", k=feed)
    if src:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["url", "name", "feed_key", "source_type", "trust_score"])
        for url, name, stype, trust in src:
            w.writerow([url, name, feed, stype or "news", trust if trust is not None else 5])
        (out / "sources.csv").write_text(buf.getvalue(), encoding="utf-8")
        written["sources.csv"] = len(src)

    # ---- filter config ---------------------------------------------------------------------
    fc = _rows(db, "SELECT include_keywords, exclude_keywords, blocked_publishers, "
                   "recency_hours, ai_relevance_enabled FROM feed_filter_configs "
                   "WHERE feed_key = :k", k=feed)
    if fc:
        f = fc[0]
        (out / "filter_config.json").write_text(json.dumps({
            "include_keywords": list(f[0] or []),
            "exclude_keywords": list(f[1] or []),
            "blocked_publishers": list(f[2] or []),
            "recency_hours": f[3],
            "ai_relevance_enabled": bool(f[4]) if f[4] is not None else True,
        }, indent=2, ensure_ascii=False), encoding="utf-8")
        written["filter_config.json"] = 1

    # ---- views -----------------------------------------------------------------------------
    # System presets are EXCLUDED: `feed_views.list_views` lazy-creates them from
    # `seed_feed_views.PRESETS`, so exporting them would mean two sources for the same three rows
    # and a pack that reintroduces them if the presets are ever changed.
    vs = _rows(db, "SELECT name, criteria, is_default, position FROM feed_views "
                   "WHERE feed_key = :k AND NOT coalesce(is_system, false) "
                   "ORDER BY position", k=feed)
    if vs:
        (out / "views.json").write_text(json.dumps(
            [{"name": v[0], "criteria": v[1] or {}, "is_default": bool(v[2]),
              "position": v[3] or i} for i, v in enumerate(vs)],
            indent=2, ensure_ascii=False), encoding="utf-8")
        written["views.json"] = len(vs)

    # ---- watchlist -------------------------------------------------------------------------
    # Registry-namespaced on the way out, matching what compile_workbook_to_pack emits.
    tw = _rows(db, "SELECT DISTINCT nct_id FROM trial_indications "
                   "WHERE indication = :k AND nct_id IS NOT NULL ORDER BY nct_id", k=feed)
    if tw:
        (out / "watchlist.txt").write_text(
            "\n".join(f"NCT:{t[0]}" for t in tw) + "\n", encoding="utf-8")
        written["watchlist.txt"] = len(tw)

    # ---- manifest --------------------------------------------------------------------------
    (out / "manifest.yaml").write_text(
        f"feed_key: {feed}\n"
        f"pack_version: 1\n"
        f"exported_from: live database\n"
        f"# Exported by scripts/export_indication_pack.py. Acceptance test:\n"
        f"#   python scripts/apply_indication_pack.py {out} --diff\n"
        f"# must report zero drift against the feed it came from.\n", encoding="utf-8")
    written["manifest.yaml"] = 1
    return written


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("feed", nargs="?", help="feed key, or use --all")
    ap.add_argument("--all", action="store_true", help="export every enabled feed")
    ap.add_argument("--out", help="pack directory (single feed)")
    ap.add_argument("--out-dir", default="packs", help="parent directory when using --all")
    args = ap.parse_args()

    with SessionLocal() as db:
        if args.all:
            feeds = [r[0] for r in _rows(db, "SELECT key FROM therapy_areas ORDER BY key")]
        elif args.feed:
            feeds = [args.feed.upper()]
        else:
            print("export_indication_pack: give a feed key or --all")
            return 2

        for feed in feeds:
            out = Path(args.out) if (args.out and not args.all) else Path(args.out_dir) / feed
            written = export_feed(db, feed, out)
            total = sum(written.values())
            print(f"  {feed:<12} -> {out}   "
                  + ", ".join(f"{k}={v}" for k, v in written.items()))
            if total <= 2:
                print("               (thin — this feed has almost no config to capture)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
