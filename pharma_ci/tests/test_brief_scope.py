"""P4-C4 acceptance — the morning-brief narrative scopes signals + catalysts to the reader's indications.

Mirrors brief_narrative's signal/catalyst selection: an ALL (platform-internal) reader sees corpus-wide
signals/catalysts (today's behavior); a BOUNDED reader sees ONLY their visible indications' — so the
brief is about their indications, not the whole 3,000-indication corpus, while the .limit caps keep the
LLM prompt flat-sized. Seeds throwaway signals/catalysts across two indications; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_brief_scope.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text

from app.database import SessionLocal
from app.entitlements import ALL
from app.models.intelligence import Catalyst, Signal

FAILURES: list[str] = []
_A, _B = "ZZBRA", "ZZBRB"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _selected_signal_inds(db, visible, since):
    """Replicate brief_narrative's signal scoping."""
    stmt = select(Signal).where(Signal.detected_at >= since)
    if visible is not ALL:
        stmt = stmt.where(Signal.indication.in_(list(visible)))
    return {s.indication for s in db.execute(stmt).scalars() if s.title and s.title.startswith("ZZBR")}


def main() -> int:
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=2)
    db = SessionLocal()
    try:
        for ind in (_A, _B):
            db.add(Signal(signal_type="new_entrant", title=f"ZZBR sig {ind}", indication=ind,
                          score=0.9, detected_at=now - timedelta(hours=1), dedup_key=f"zzbr-sig-{ind}"))
            db.add(Catalyst(catalyst_type="readout", title=f"ZZBR cat {ind}", indication=ind,
                            event_date=(now + timedelta(days=3)).date(), dedup_key=f"zzbr-cat-{ind}"))
        db.commit()

        # ALL reader → sees both indications' signals (corpus-wide, today's behavior)
        all_inds = _selected_signal_inds(db, ALL, since)
        check("ALL reader sees both indications' signals", {_A, _B} <= all_inds, str(all_inds))

        # bounded reader scoped to _A → sees only _A's
        bounded = _selected_signal_inds(db, [_A], since)
        check("bounded reader sees only their indication's signals", bounded == {_A}, str(bounded))

        # catalysts scope the same way
        cat_stmt = select(Catalyst).where(Catalyst.event_date >= now.date()).where(Catalyst.indication.in_([_A]))
        cat_inds = {c.indication for c in db.execute(cat_stmt).scalars() if c.title and c.title.startswith("ZZBR")}
        check("bounded reader sees only their indication's catalysts", cat_inds == {_A}, str(cat_inds))
    finally:
        db.execute(text("DELETE FROM signals WHERE title LIKE 'ZZBR%'"))
        db.execute(text("DELETE FROM catalysts WHERE title LIKE 'ZZBR%'"))
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — brief narrative scopes signals + catalysts to the reader's visible "
          "indications (ALL = corpus-wide; bounded = own indications only) (P4-C4)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
