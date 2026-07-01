"""Offline regression test for the CT.gov change -> feed surfacing logic.

Pure logic, no DB and no network: proves ``extract_nct`` parses trial ids out of
article URLs and ``latest_sidecars_from_rows`` collapses a trial's change rows to
the MOST-RECENT version bump, most-material field first, with correct version
provenance — the contract the feed row and the article page both depend on.

Run:  docker compose exec api python tests/test_trial_change_feed.py
"""
from __future__ import annotations

import datetime as dt
import sys

from app.models.trial_change import TrialChange
from app.trial_change_feed import extract_nct, latest_sidecars_from_rows

fails = 0


def check(cond, msg):
    global fails
    print(("PASS" if cond else "FAIL") + ": " + msg)
    if not cond:
        fails += 1


# ── extract_nct ──────────────────────────────────────────────────────────────
check(extract_nct("https://clinicaltrials.gov/study/NCT05014087?x=1") == "NCT05014087",
      "extract nct from a study URL with a query string")
check(extract_nct("https://clinicaltrials.gov/study/nct07604571") == "NCT07604571",
      "lower-case nct is upper-cased")
check(extract_nct(None, "nothing here") is None, "no nct -> None")
check(extract_nct(None, "x/NCT12345678") == "NCT12345678", "scans each argument in order")


def tc(nct, field, vto, mat, old, new, vfrom=None, vto_date=None):
    return TrialChange(
        nct_id=nct, field=field, version_to=vto, version_from=vfrom,
        materiality=mat, old_value=old, new_value=new, version_to_date=vto_date,
    )


# ── latest_sidecars_from_rows ────────────────────────────────────────────────
rows = [
    tc("NCT1", "enrollment", 8, 60, "100", "90"),                      # OLDER bump (v8)
    tc("NCT1", "status", 9, 95, "RECRUITING", "TERMINATED",            # latest bump, top mat
       vfrom=8, vto_date=dt.date(2026, 6, 20)),
    tc("NCT1", "completion", 9, 50, "2026-06", "2026-12", vfrom=8),    # latest bump, lower mat
    tc("NCT2", "sites", 3, 50, "2", "3", vto_date=dt.date(2026, 6, 29)),
]
sc = latest_sidecars_from_rows(rows)
check(set(sc.keys()) == {"NCT1", "NCT2"}, "one sidecar per trial")
n1 = sc["NCT1"]
check(n1.version_to == 9, "picks the LATEST version bump (v9, not v8)")
check([c.field for c in n1.changes] == ["status", "completion"],
      "most-material field first; the older v8 bump is excluded")
check(len(n1.changes) == 2, "only the latest bump's fields (not the v8 enrollment)")
check(n1.version_from == 8 and n1.version_to_date == "2026-06-20",
      "provenance taken from the latest bump")
check(sc["NCT2"].changes[0].field == "sites", "second trial handled independently")

sc2 = latest_sidecars_from_rows([tc("NCT3", "status", None, 95, "A", "B")])
check(sc2 == {}, "rows without a version_to are ignored")

print("\nRESULT: " + ("ALL GREEN" if fails == 0 else f"{fails} FAILURES"))
sys.exit(0 if fails == 0 else 1)
