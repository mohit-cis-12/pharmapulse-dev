"""P4-F7 acceptance — the parallel-sync chord paces CT.gov on the shared 'ctgov' scope.

sync_one_indication must apply the macro rate-limiter (scope='ctgov') before each CT.gov fetch, so a
3,000-wide chord draining 8-at-a-time stays under CT.gov's tolerance. Spies the pacing call + the
fetch to assert the limiter runs BEFORE the sync, and that a pacing failure never breaks the sync.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_ctgov_backpressure.py
"""
from __future__ import annotations

import sys

import app.clinicaltrials_landscape as CL
import crawler.pacing as PACING
from workers import intelligence_tasks as IT

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    order: list[str] = []
    orig_pause, orig_si = PACING.maybe_macro_pause, CL.sync_indication
    PACING.maybe_macro_pause = lambda scope="global": order.append(f"pause:{scope}")
    CL.sync_indication = lambda db, key, max_results=200: (order.append("sync") or {"trials": 1, "catalysts": 0})
    try:
        res = IT.sync_one_indication("MASH", 200)
        check("sync_one_indication paces the 'ctgov' scope BEFORE the CT.gov fetch",
              order == ["pause:ctgov", "sync"], str(order))
        check("returns the normal success result", res == {"key": "MASH", "trials": 1, "catalysts": 0}, str(res))

        # a pacing failure (e.g. Redis down) must NOT break the sync
        order.clear()
        PACING.maybe_macro_pause = lambda scope="global": (_ for _ in ()).throw(RuntimeError("redis down"))
        res2 = IT.sync_one_indication("AUD", 200)
        check("pacing failure is swallowed — sync still runs", res2.get("trials") == 1, str(res2))
    finally:
        PACING.maybe_macro_pause, CL.sync_indication = orig_pause, orig_si

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — CT.gov backpressure: sync_one_indication paces scope='ctgov' before each "
          "fetch; a pacing failure never breaks the sync (P4-F7)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
