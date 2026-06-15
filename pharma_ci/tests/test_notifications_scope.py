"""P4-C6 acceptance — the notification bell is scoped to the reader's indications.

get_notifications: an ALL (platform-internal) reader sees corpus-wide signals (today's behavior); a
BOUNDED reader sees only their visible indications' signals + badge — so the bell isn't a
3,000-indication firehose. Calls the endpoint function directly with visible=ALL vs a bounded list;
seeds throwaway high-score signals across two indications; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_notifications_scope.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

from sqlalchemy import text

from app.api.notifications import get_notifications
from app.database import SessionLocal
from app.entitlements import ALL
from app.models.intelligence import Signal

FAILURES: list[str] = []
_A, _B = "ZZNOTA", "ZZNOTB"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    now = datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        for ind in (_A, _B):
            db.add(Signal(signal_type="new_entrant", title=f"ZZNOT sig {ind}", indication=ind,
                          score=9.0, detected_at=now, dedup_key=f"zznot-{ind}"))
        db.commit()

        def _titles(resp):
            return {i.title for i in resp.items if i.kind == "signal" and i.title.startswith("ZZNOT")}

        all_resp = get_notifications(limit=50, db=db, _user=None, visible=ALL)
        check("ALL reader sees both indications' signals in the bell",
              {f"ZZNOT sig {_A}", f"ZZNOT sig {_B}"} <= _titles(all_resp), str(_titles(all_resp)))

        bounded = get_notifications(limit=50, db=db, _user=None, visible=[_A])
        bt = _titles(bounded)
        check("bounded reader sees ONLY their indication's signal", bt == {f"ZZNOT sig {_A}"}, str(bt))
        check("bounded badge counts fewer signals than ALL",
              bounded.signal_count < all_resp.signal_count, f"{bounded.signal_count} < {all_resp.signal_count}")
    finally:
        db.execute(text("DELETE FROM signals WHERE title LIKE 'ZZNOT%'"))
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — notification bell scoped to the reader's indications (ALL = corpus-wide; "
          "bounded = own indications), badge reflects scope (P4-C6)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
