"""The BC_HRP scope statement, as an executable acceptance test.

The analyst's statement, verbatim:

    Identify all updates in HR+/HER2- breast cancer, including cases where HR+, ER+, and HER2-
    are reported either separately or together. Exclude HER2+ and triple-negative breast cancer
    (TNBC). Ensure that you capture any relevant updates related to clinical trials, regulatory
    changes, pipelines, partnerships, or company developments that pertain to these mechanisms.
    We are specifically focusing on KAT6 inhibitors, CDK4/6 inhibitors, SERDs, PROTACs, CDK7
    inhibitors, PI3K inhibitors, and PAM pathway inhibitors, as well as other mechanisms of
    action.

Every clause below is one fixture. The point is that the scope stops being a paragraph in a
document that the code may or may not still match, and becomes something a deploy cannot silently
violate. `bc_hrp_scope_verdict` is pure — no DB, no network — so this runs anywhere.

Two clauses are easy to get wrong and are pinned hardest:

* **"separately or together"** — an article saying only "ER+", or only "HER2-negative", is IN.
  A gate that required the full HR+/HER2- pair would quietly drop half the coverage.
* **"as well as other mechanisms of action"** — the seven named mechanisms are a RESCUE signal,
  not an allowlist. An eighth mechanism is not out of scope merely for being unnamed.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_bc_scope_statement.py
"""
from __future__ import annotations

import sys

from app.feed_scope import bc_hrp_scope_verdict

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _in(title: str, body: str = "", products=None, molecules=None) -> tuple[bool, str]:
    """True when the article is IN scope, plus the gate's stated reason."""
    is_out, reason = bc_hrp_scope_verdict(title, products, molecules, body)
    return (not is_out), (reason or "")


def keep(name: str, title: str, body: str = "", **kw) -> None:
    ok, reason = _in(title, body, **kw)
    check(name, ok, "" if ok else f"DROPPED as {reason!r}")


def drop(name: str, title: str, body: str = "", **kw) -> None:
    ok, reason = _in(title, body, **kw)
    check(name, not ok, "KEPT — should have been dropped" if ok else reason)


def main() -> int:
    print("\n-- receptor status, reported SEPARATELY --")
    keep("ER+ alone", "Phase 3 readout in ER-positive advanced breast cancer")
    keep("HR+ alone", "New data in HR-positive metastatic breast cancer")
    keep("HER2-negative alone", "Trial update in HER2-negative breast cancer")
    keep("er+ shorthand", "ER+ breast cancer trial begins enrolment")

    print("\n-- receptor status, reported TOGETHER --")
    keep("HR+/HER2- together", "Results in HR+/HER2- metastatic breast cancer")
    keep("hormone receptor-positive, HER2-negative",
         "Update in hormone receptor-positive, HER2-negative disease")

    print("\n-- EXCLUDE HER2+ and TNBC --")
    drop("HER2-positive clinical content",
         "Trial results in HER2-positive metastatic breast cancer")
    drop("HER2+ sign form", "New regimen for HER2+ breast cancer")
    drop("TNBC", "Pembrolizumab data in triple-negative breast cancer")
    drop("tnbc abbreviation", "TNBC trial misses primary endpoint")
    drop("HR+ does NOT rescue HER2+",
         "Approval in HR+/HER2+ metastatic breast cancer")
    drop("a competitor's HER2+ approval is not our franchise news",
         "FDA approves a novel bispecific for HER2-positive breast cancer")

    print("\n-- the franchise carve-out: a TRACKED asset's event survives the population filter --")
    # Deliberate: "capture any relevant updates related to ... regulatory changes ... that pertain
    # to these mechanisms". A label expansion for a drug we track moves the competitive picture
    # even when it lands in an adjacent population. Ordinary HER2+ clinical content does not.
    keep("tracked asset + approval in HER2+",
         "FDA approves Pfizer's IBRANCE for HR+/HER2+ metastatic breast cancer")
    drop("tracked asset WITHOUT an event word",
         "Ibrance combination explored in HER2-positive breast cancer")
    keep("HER2-low IS HER2-negative disease",
         "Datopotamab deruxtecan in HER2-low breast cancer")

    print("\n-- the seven focus mechanisms --")
    for label, title in [
        ("KAT6",    "PF-07248144 shows activity in breast cancer"),
        ("CDK4/6",  "Atirmociclib phase 3 initiated in breast cancer"),
        ("SERD",    "Oral SERD palazestrant reports phase 2 data"),
        ("PROTAC",  "PROTAC degrader advances in breast cancer"),
        ("CDK7",    "Samuraciclib combination data presented"),
        ("PI3K",    "PI3K-alpha inhibitor RLY-2608 reports data"),
        ("PAM",     "mTOR inhibitor combination in breast cancer"),
    ]:
        keep(f"{label} inhibitor", title)

    print("\n-- 'as well as OTHER mechanisms of action' --")
    keep("an unnamed mechanism is not excluded",
         "Novel HDAC inhibitor reports data in ER-positive breast cancer")

    print("\n-- the five update types --")
    keep("clinical trial", "Phase 3 trial in HR-positive breast cancer meets endpoint")
    keep("regulatory", "FDA approves elacestrant for ER-positive breast cancer")
    keep("pipeline", "Company advances CDK4/6 candidate into phase 2")
    keep("partnership", "Two firms partner on a SERD for HR-positive breast cancer")
    keep("company development", "Q2 results cite Kisqali growth in HR+ breast cancer")

    print("\n-- HISTOLOGY (2026-08-13 decision: lobular is in scope on its own) --")
    keep("invasive lobular, no receptor status stated",
         "Invasive Lobular Carcinoma: Diagnosis, Trials and What's Changing")
    keep("lobular carcinoma", "New approach in lobular carcinoma of the breast")
    keep("ILC abbreviation", "ILC patients respond differently to endocrine therapy")
    drop("HER2+ lobular still drops",
         "HER2-positive invasive lobular carcinoma trial results")

    print("\n-- trial vocabulary must NOT read as out-of-scope modality/bench --")
    keep("'screening' is enrolment language",
         "Phase 3 in ER-positive breast cancer completes enrolment",
         "The screening failure rate was 12% across 40 sites.")
    keep("'mortality' is a survival readout",
         "Ribociclib improves overall survival in HR-positive breast cancer",
         "A 25% reduction in mortality was observed at 5 years.")
    keep("'bone metastasis' describes the population",
         "Camizestrant data in HR+/HER2- advanced breast cancer",
         "Most patients had bone metastasis at baseline.")

    print("\n-- genuine out-of-scope still drops --")
    drop("screening/imaging paper", "Mammography screening interval and breast density")
    drop("surgical technique", "Sentinel lymph node biopsy after neoadjuvant therapy")
    drop("bench science", "Xenograft study of breast cancer cells and tumor growth")
    drop("other cancer", "Osimertinib improves survival in EGFR-mutant lung cancer")

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'scope statement fully honoured'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
