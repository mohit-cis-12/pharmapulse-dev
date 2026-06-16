"""P4-C2 acceptance — tier-aware monitor cadence (longtail monitors don't all run on the hourly floor).

* **_monitor_indications** — extracts every ``indication`` predicate value from the monitor's filter
  tree (nested children, eq scalar + in list), robust to shape.
* **_monitor_tier** — fastest tier among the scoped indications; no scope → hot.
* **_is_due** — with a tier map, a per-tier minimum re-run FLOOR (standard ≥6h, longtail ≥24h) is
  layered on the monitor's own cadence, so an hourly longtail monitor run 2h ago is NOT due; flag off
  (tiers=None) keeps today's behavior.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_monitor_cadence.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

from workers.monitor_tasks import _is_due, _monitor_indications, _monitor_tier

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


class _Mon:
    def __init__(self, filt, cadence="hourly", last_run_at=None):
        self.filter = filt
        self.cadence = cadence
        self.last_run_at = last_run_at


def main() -> int:
    now = datetime(2026, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
    tiers = {"ZZMONHOT": "hot", "ZZMONLT": "longtail", "ZZMONSTD": "standard"}

    # ── _monitor_indications (nested tree, eq + in) ──
    filt = {"children": [
        {"field": "phase", "op": "eq", "value": "PHASE3"},
        {"children": [{"field": "indication", "op": "in", "value": ["ZZMONLT", "ZZMONHOT"]}]},
        {"field": "indication", "op": "eq", "value": "ZZMONSTD"},
    ]}
    inds = _monitor_indications(_Mon(filt))
    check("_monitor_indications walks the tree (in + eq, nested)",
          inds == {"ZZMONLT", "ZZMONHOT", "ZZMONSTD"}, str(inds))
    check("_monitor_indications: no filter → empty", _monitor_indications(_Mon(None)) == set(), "")

    # ── _monitor_tier (fastest wins; no scope → hot) ──
    check("tier = fastest among scoped (hot beats longtail+standard)",
          _monitor_tier(_Mon(filt), tiers) == "hot", "")
    check("longtail-only monitor → longtail",
          _monitor_tier(_Mon({"children": [{"field": "indication", "op": "eq", "value": "ZZMONLT"}]}), tiers) == "longtail", "")
    check("unscoped monitor → hot", _monitor_tier(_Mon({"children": []}), tiers) == "hot", "")

    # ── _is_due tier floor ──
    lt_filt = {"children": [{"field": "indication", "op": "eq", "value": "ZZMONLT"}]}
    lt_mon = _Mon(lt_filt, cadence="hourly", last_run_at=now - timedelta(hours=2))
    check("flag OFF (tiers=None): hourly longtail monitor run 2h ago IS due (today's behavior)",
          _is_due(lt_mon, now, None) is True, "")
    check("flag ON: hourly longtail monitor run 2h ago is NOT due (24h floor)",
          _is_due(lt_mon, now, tiers) is False, "")
    lt_old = _Mon(lt_filt, cadence="hourly", last_run_at=now - timedelta(hours=25))
    check("flag ON: longtail monitor run 25h ago IS due (past the 24h floor)",
          _is_due(lt_old, now, tiers) is True, "")
    hot_mon = _Mon({"children": [{"field": "indication", "op": "eq", "value": "ZZMONHOT"}]},
                   cadence="hourly", last_run_at=now - timedelta(hours=2))
    check("flag ON: hot monitor keeps its hourly cadence (no floor)",
          _is_due(hot_mon, now, tiers) is True, "")
    check("never-run monitor is always due", _is_due(_Mon(lt_filt), now, tiers) is True, "")

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — tier-aware monitor cadence: indication extraction from the filter tree, "
          "fastest-tier, per-tier re-run floor layered on cadence (flag-gated) (P4-C2)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
