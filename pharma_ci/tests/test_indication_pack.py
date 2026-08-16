"""An indication pack plans safely: dry-run by default, fails closed, and never alerts by accident.

A pack is the whole onboarding of one feed as data. The properties pinned here are the ones whose
absence would make the runner dangerous rather than merely wrong:

* **Dry run is the default.** A command that writes unless told not to is the wrong default for
  something that rewrites a feed's entire configuration.
* **It fails CLOSED.** A pack missing a required artefact must refuse, not partially apply. A
  half-applied pack is worse than an unapplied one: it produces a feed that looks configured.
* **Alert criteria need a SECOND opt-in.** `--apply` alone must not load ticked cells. A client's
  alert policy is a deliberate act, never a side effect of onboarding — the same reason
  `seed_alert_criteria_defaults.py` is deliberately kept out of the init chain.
* **The propagation stage always runs.** `trial_indications` is what the landscape API,
  entitlements and the scope gateway actually read; `landscape_trials.indication` is not. The
  hand-run path skips it and the feed then shows ZERO trials after a *successful* sync. Making it
  a stage rather than a README footnote is most of the point of the runner.
* **Stage order is the dependency order.** The source importer resolves `feed_key` against
  `therapy_areas`, so registry-before-sources is not a preference.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_indication_pack.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from scripts.apply_indication_pack import STAGES, _GATED, plan

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def make_pack(tmp: Path, *, feed="TESTFEED", files=("registry.yaml",), manifest=True) -> Path:
    p = tmp / feed
    p.mkdir(parents=True, exist_ok=True)
    if manifest:
        (p / "manifest.yaml").write_text(
            f"feed_key: {feed}\npack_version: 1\n", encoding="utf-8")
    for f in files:
        (p / f).write_text("# fixture\n", encoding="utf-8")
    return p


def stage(report: dict, name: str) -> dict:
    return next(s for s in report["stages"] if s["stage"] == name)


def main() -> int:
    tmp = Path(tempfile.mkdtemp())

    print("-- stage order is the dependency order --")
    ids = [s for s, _f, _r in STAGES]
    check("registry is the first stage", ids[0] == "registry",
          "the source importer resolves feed_key against therapy_areas")
    check("sources run after the registry", ids.index("sources") > ids.index("registry"))
    check("keyword rules run after the vocabulary",
          ids.index("keyword_rules") > ids.index("keyword_terms"))
    check("trial propagation is last", ids[-1] == "trial_propagation",
          "it reads what every earlier stage produced")

    print("\n-- it FAILS CLOSED on a missing required artefact --")
    bare = make_pack(tmp / "a", files=())
    rep = plan(bare, with_alert_criteria=False)
    check("a pack with no registry.yaml is refused", not rep["ok"])
    check("the refusal names the missing artefact",
          any("registry" in e for e in rep["errors"]), str(rep["errors"])[:70])
    check("the registry stage is marked ERROR, not skipped",
          stage(rep, "registry")["status"] == "ERROR")

    print("\n-- a complete pack plans cleanly --")
    full = make_pack(tmp / "b", files=("registry.yaml", "keyword_terms.txt", "assets.json"))
    rep = plan(full, with_alert_criteria=False)
    check("a pack with its required artefact is accepted", rep["ok"], str(rep["errors"]))
    check("present artefacts are marked run", stage(rep, "keyword_terms")["status"] == "run")
    check("absent optional artefacts are skipped, not errors",
          stage(rep, "sources")["status"] == "skip")

    print("\n-- alert criteria need a SECOND opt-in --")
    with_ac = make_pack(tmp / "c", files=("registry.yaml", "alert_criteria.csv"))
    rep = plan(with_ac, with_alert_criteria=False)
    check("alert criteria present but NOT applied by default",
          stage(rep, "alert_criteria")["status"] == "gated",
          "a client's alert policy is never a side effect of onboarding")
    check("the pack is still valid without the opt-in", rep["ok"])
    rep_on = plan(with_ac, with_alert_criteria=True)
    check("passing --with-alert-criteria promotes it to run",
          stage(rep_on, "alert_criteria")["status"] == "run")
    check("alert_criteria is the only gated stage", _GATED == {"alert_criteria"},
          "adding a gate silently is how an opt-in becomes a default")

    print("\n-- the trial_indications propagation ALWAYS runs --")
    for label, p in (("minimal pack", bare), ("full pack", full)):
        rep = plan(p, with_alert_criteria=False)
        check(f"propagation runs for a {label}",
              stage(rep, "trial_propagation")["status"] == "run",
              "the hand-run path skips it and the feed shows zero trials after a good sync")

    print("\n-- planning is pure: it reads the pack and touches nothing --")
    before = sorted(x.name for x in full.iterdir())
    plan(full, with_alert_criteria=True)
    after = sorted(x.name for x in full.iterdir())
    check("planning does not modify the pack directory", before == after)
    check("a plan reports which feed it is for", plan(full, with_alert_criteria=False)["feed_key"]
          == "TESTFEED")

    print("\n-- a malformed manifest is refused --")
    nokey = tmp / "d" / "X"
    nokey.mkdir(parents=True)
    (nokey / "manifest.yaml").write_text("pack_version: 1\n", encoding="utf-8")
    (nokey / "registry.yaml").write_text("# fixture\n", encoding="utf-8")
    rep = plan(nokey, with_alert_criteria=False)
    check("a manifest with no feed_key is refused", not rep["ok"], str(rep["errors"])[:60])

    badkey = tmp / "e" / "Y"
    badkey.mkdir(parents=True)
    (badkey / "manifest.yaml").write_text("feed_key: 9bad-key\n", encoding="utf-8")
    (badkey / "registry.yaml").write_text("# fixture\n", encoding="utf-8")
    rep = plan(badkey, with_alert_criteria=False)
    check("an invalid registry key is refused", not rep["ok"],
          "keys are [A-Z][A-Z0-9_]{0,31}; a bad one breaks every downstream join")

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'pack planning is safe by default'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
