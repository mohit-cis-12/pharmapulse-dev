"""Regression — fetch_landscape_studies threads the indication label (no dangling NameError).

When the landscape fetch was de-hardcoded to take a resolved CT.gov query string (P1-C6), two
references to the old ``indication`` variable were left in the body (``_parse_study(s, indication.upper())``
and the log line). That is a latent NameError: it never fired for the seeded indications (their landscape
rows predate the refactor) but crashed the FIRST real sync of any newly-onboarded indication
(onboarding backfill → sync_indication → fetch_landscape_studies), failing the backfill. This pins the
fix: the indication is a parameter, threaded to _parse_study and uppercased, with no network call.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_landscape_fetch_indication.py
"""
from __future__ import annotations

import sys

import app.clinicaltrials_landscape as cl

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


class _FakeResp:
    def raise_for_status(self):  # noqa: D401
        pass

    def json(self):
        return {"studies": [{"_": 1}], "nextPageToken": None}


def main() -> int:
    orig_get, orig_parse = cl.httpx.get, cl._parse_study
    captured: dict = {}

    def fake_parse(study, indication):
        captured["indication"] = indication           # what fetch_landscape_studies passed in
        return {"phase_rank": 2, "indication": indication, "nct_id": "NCT_TEST"}

    cl.httpx.get = lambda *a, **k: _FakeResp()
    cl._parse_study = fake_parse
    try:
        # before the fix this raised NameError: name 'indication' is not defined
        rows = cl.fetch_landscape_studies("some cond query", max_results=10, indication="pbc")
        check("fetch_landscape_studies runs without a NameError", True, "")
        check("the indication is threaded to _parse_study, uppercased",
              captured.get("indication") == "PBC", str(captured.get("indication")))
        check("returned rows carry the indication label", bool(rows) and rows[0]["indication"] == "PBC",
              str(rows[:1]))
        # empty query still short-circuits cleanly
        check("empty query returns [] (no fetch)", cl.fetch_landscape_studies("", indication="X") == [], "")
    except NameError as exc:
        check("fetch_landscape_studies runs without a NameError", False, str(exc))
    finally:
        cl.httpx.get, cl._parse_study = orig_get, orig_parse

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — fetch_landscape_studies threads the indication label to _parse_study with no "
          "dangling NameError, so a newly-onboarded indication's first landscape sync (the backfill) "
          "succeeds (P1-C6 regression)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
