"""Backfill corporate / investor catalysts from tracked-company PRs the news gate dropped,
and clean up mis-attributed corpus catalysts.

Companion to the corporate-catalyst capture lane (``app.catalyst_extract.capture_corporate_catalyst``
+ the ``enrich_article`` hook + the corpus-extractor indication guard). Run AFTER those deploy.

  1. RESCAN recent ``filtered_out`` articles that carry a ``feed_key`` and look like a corporate /
     investor event (earnings, investor / R&D day, conference call), and mine each for
     forward-looking dated catalysts — idempotent upsert, tied to the company + the feed's
     indication, with the tracked-company precision guard. This is what recovers the Merck
     "Q2 earnings Aug 4" catalyst that fell between the news gate and the corpus extractor.
  2. CLEAN UP existing ``corpus_llm`` catalysts whose indication was mis-attributed — an event
     whose company is NOT in that feed's tracked-competitor set (e.g. "Qualcomm / JPMorgan Q3
     earnings" tagged BC_HRP). Their indication is nulled so they drop out of that feed's calendar.

Read-only by default (prints what it WOULD do). ``--apply`` writes. Idempotent.

  python scripts/backfill_corporate_catalysts.py                      # dry-run (no LLM calls)
  python scripts/backfill_corporate_catalysts.py --preview 5          # dry-run + LLM-preview 5
  python scripts/backfill_corporate_catalysts.py --apply              # rescan + cleanup, commit
  python scripts/backfill_corporate_catalysts.py --apply --days 45 --limit 500
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from datetime import datetime, timedelta, timezone  # noqa: E402

from sqlalchemy import or_, select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.entities import load_alias_map  # noqa: E402
from app.catalyst_extract import (  # noqa: E402
    _CORP_EVENT_RX,
    capture_corporate_catalyst,
    company_matches_tracked,
    tracked_companies_for_feed,
)
from app.models.article import Article, ArticleStatus  # noqa: E402
from app.models.intelligence import Catalyst  # noqa: E402

# Broad SQL pre-filter (cheap, recall-safe) — the authoritative gate is the Python regex
# ``_CORP_EVENT_RX`` applied in ``capture_corporate_catalyst``.
_SQL_HINTS = ["earnings", "conference call", "webcast", "investor", "quarter",
              "results", "analyst day", "r&d day", "annual meeting", "guidance",
              "to present", "capital markets"]


def _rescan(db, *, days: int, limit: int, apply: bool, preview: int) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    hints = [Article.title.ilike(f"%{h}%") for h in _SQL_HINTS]
    hints += [Article.cleaned_text.ilike(f"%{h}%") for h in _SQL_HINTS]
    rows = db.execute(
        select(Article)
        .where(Article.status == ArticleStatus.filtered_out)
        .where(Article.feed_key.isnot(None))
        .where(Article.created_at >= cutoff)
        .where(or_(*hints))
        .order_by(Article.created_at.desc())
        .limit(limit)
    ).scalars().all()

    # Apply the real regex gate so the candidate list matches what capture would act on.
    candidates = [
        a for a in rows
        if _CORP_EVENT_RX.search(f"{a.title or ''}\n{(a.cleaned_text or '')[:2000]}")
    ]
    print(f"\n== RESCAN ==  {len(rows)} pre-filtered, {len(candidates)} match corporate-event gate "
          f"(last {days}d, filtered_out, has feed_key)")
    for a in candidates[:15]:
        print(f"   [{a.feed_key}] {(a.title or '')[:88]}")
    if len(candidates) > 15:
        print(f"   … +{len(candidates) - 15} more")

    if not apply:
        n = min(preview, len(candidates))
        if n:
            alias_map = load_alias_map(db)
            print(f"\n   -- LLM preview of {n} (dry-run, rolled back) --")
            for a in candidates[:n]:
                got = capture_corporate_catalyst(db, a, alias_map=alias_map)
                print(f"   +{got} catalyst(s) from: {(a.title or '')[:70]}")
            db.rollback()
        print("\n   (dry-run — no writes. Re-run with --apply to capture.)")
        return

    alias_map = load_alias_map(db)
    total = 0
    for a in candidates:
        try:
            total += capture_corporate_catalyst(db, a, alias_map=alias_map)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            print(f"   ! capture failed for {a.id}: {exc}")
    db.commit()
    print(f"\n   APPLIED — {total} corporate catalyst(s) upserted from {len(candidates)} PRs.")


def _cleanup(db, *, apply: bool) -> None:
    # Only EARNINGS-without-asset rows are eligible: those are pure corporate events that are
    # relevant to a feed ONLY if the feed tracks the company. Asset-driven catalysts
    # (trial_readout / pdufa / conference / a licensing "other") legitimately inherit the
    # surfacing article's indication and must NEVER be stripped just because their company isn't
    # in the competitor list (e.g. a Glenmark/Hengrui "trastuzumab rezetecan in breast cancer").
    rows = db.execute(
        select(Catalyst)
        .where(Catalyst.source.in_(["corpus_llm", "corporate_pr"]))
        .where(Catalyst.catalyst_type == "earnings")
        .where(Catalyst.asset.is_(None))
        .where(Catalyst.company.isnot(None))
        .where(Catalyst.indication.isnot(None))
    ).scalars().all()

    cache: dict[str, set[str]] = {}
    misattributed = []
    for c in rows:
        ind = (c.indication or "").strip()
        if ind not in cache:
            cache[ind] = tracked_companies_for_feed(db, ind)
        if not company_matches_tracked([c.company], cache[ind]):
            misattributed.append(c)

    print(f"\n== CLEANUP ==  {len(misattributed)} mis-attributed earnings catalyst(s) "
          f"(non-tracked company on a feed's calendar)")
    for c in misattributed[:20]:
        print(f"   drop indication [{c.indication}] from: {c.catalyst_type} · {c.company} · {c.title[:50]}")
    if len(misattributed) > 20:
        print(f"   … +{len(misattributed) - 20} more")

    if not apply:
        print("   (dry-run — no writes.)")
        return
    for c in misattributed:
        c.indication = None
    db.commit()
    print(f"   APPLIED — nulled indication on {len(misattributed)} mis-attributed catalyst(s).")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    ap.add_argument("--days", type=int, default=30, help="rescan window in days (default 30)")
    ap.add_argument("--limit", type=int, default=400, help="max PRs to rescan (default 400)")
    ap.add_argument("--preview", type=int, default=0, help="dry-run: run N candidates through the LLM")
    args = ap.parse_args()

    with SessionLocal() as db:
        _rescan(db, days=args.days, limit=args.limit, apply=args.apply, preview=args.preview)
        _cleanup(db, apply=args.apply)


if __name__ == "__main__":
    main()
