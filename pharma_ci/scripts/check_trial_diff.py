"""Deterministic unit-check for the trial diff engine (no network).

Builds two CT.gov-shaped study records, runs normalize -> diff -> grade, and
asserts the expected graded changes. Exits non-zero on any failure.

Run with:  python scripts/check_trial_diff.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.trial_diff import diff_and_grade, normalize_snapshot  # noqa: E402


def _study(*, status, enrollment, pcd, phases, sites, sponsor="Acme Bio"):
    return {
        "protocolSection": {
            "identificationModule": {"nctId": "NCT00000001", "briefTitle": "Demo MASH trial"},
            "statusModule": {
                "overallStatus": status,
                "primaryCompletionDateStruct": {"date": pcd},
                "startDateStruct": {"date": "2024-01-01"},
            },
            "designModule": {"phases": phases, "enrollmentInfo": {"count": enrollment}},
            "sponsorCollaboratorsModule": {"leadSponsor": {"name": sponsor}},
            "contactsLocationsModule": {"locations": sites},
            "outcomesModule": {"primaryOutcomes": [{"measure": "MASH resolution"}]},
            "eligibilityModule": {"minimumAge": "18 Years", "maximumAge": "75 Years"},
        }
    }


def main() -> None:
    old = normalize_snapshot(_study(
        status="RECRUITING", enrollment=300, pcd="2026-03",
        phases=["PHASE2"],
        sites=[{"city": "Boston", "country": "US"}, {"city": "Madrid", "country": "Spain"}],
    ))
    new = normalize_snapshot(_study(
        status="TERMINATED", enrollment=120, pcd="2026-09",
        phases=["PHASE3"],
        sites=[{"city": "Boston", "country": "US"}, {"city": "Berlin", "country": "Germany"}],
    ))
    changes = {c["field"]: c for c in diff_and_grade(old, new, "MASH")}
    fails = 0

    def check(cond, msg):
        nonlocal fails
        print(("PASS" if cond else "FAIL") + ": " + msg)
        if not cond:
            fails += 1

    check("status" in changes, "detects status change")
    check(changes.get("status", {}).get("new_value") == "TERMINATED", "status -> TERMINATED")
    check(changes.get("status", {}).get("materiality", 0) >= 90, "termination is high materiality")
    check("enrollment" in changes, "detects enrollment change")
    check(changes.get("enrollment", {}).get("direction") == "down", "enrollment direction down")
    check(changes.get("enrollment", {}).get("magnitude") == "-60%", "enrollment magnitude -60%")
    check("primary_completion" in changes, "detects primary completion change")
    check(changes.get("primary_completion", {}).get("direction") == "slip", "PCD slips")
    check("slipped 6 mo" in (changes.get("primary_completion", {}).get("magnitude") or ""), "PCD slip = 6 mo")
    check("phase" in changes, "detects phase change")
    check("sites" in changes, "detects site changes")
    sites_mag = changes.get("sites", {}).get("magnitude") or ""
    check("+1" in sites_mag and "-1" in sites_mag, f"sites +1/-1 ({sites_mag})")
    check("Berlin" in sites_mag, "names added Berlin site")
    # no-change case
    check(diff_and_grade(old, old, "MASH") == [], "identical snapshots -> no changes")

    print(f"\nRESULT: {'ALL GREEN' if fails == 0 else str(fails) + ' FAILURES'}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
