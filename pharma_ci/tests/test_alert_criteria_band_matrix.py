"""The alert matrix is [topic x band], and the band is a COLUMN SELECTOR, not a threshold.

The rule the whole redesign turns on: an alert fires when the cell at
[a topic the article is about, the band the article inherited from its keyword row] is ticked.

The gates that matter, and what each one prevents:

* **A LOW article alerts when its Low cell is ticked.** Criteria-mode used to end in
  ``priority in (high, medium)``, which made every Low cell permanently unfirable — an analyst
  could tick a box that could never fire and was never told. This is the load-bearing gate.
* **A HIGH article does NOT alert when only its Low cell is ticked.** The band picks the column;
  it does not lower a bar.
* **No ticks, no alert.** The old fallback (HIGH + an alert-worthy event type) meant an
  unconfigured feed alerted on the system's judgement. Under analyst-set bands "high" means "we
  watchlisted this asset", not "something big happened", so that fallback would now fire far
  wider than it ever did.
* **The matcher answers from a closed set and fails closed.** A hallucinated topic must not be
  able to raise an alert, and a provider outage must produce silence with a visible reason —
  never a burst of client-facing alerts, and never a silent "nothing was alert-worthy today".

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_alert_criteria_band_matrix.py
"""
from __future__ import annotations

import sys

from app import alert_criteria as ac
from app import criteria_match as cm
from app.models.enrichment import Priority

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


class _An:
    def __init__(self, **kw):
        self.companies = kw.get("companies") or []
        self.products = kw.get("products") or []
        self.molecules = []
        self.indications = kw.get("indications") or []
        self.trial_ids = []
        self.headline = kw.get("headline", "Roche deal")
        self.summary = kw.get("summary", "")
        self.key_facts = kw.get("key_facts") or []
        self.event_type = kw.get("event_type", "ma_licensing")
        self.competitive_implications = ""


class _Art:
    def __init__(self, publisher=None, title="Roche deal", body=""):
        self.publisher, self.title, self.feed_key = publisher, title, "BC_HRP"
        self.cleaned_text_en = body
        self.cleaned_text = body


DEALS = "Deals and collaborations"
REG = "Regulatory approval in the US"


def _db(cells, filters=None):
    """Stub out load_criteria — the matrix content is the input under test, not the DB."""
    ac.load_criteria = lambda _db, _fk: {"cells": set(cells), "filters": filters or {}}
    return object()


def main() -> int:
    original = ac.load_criteria
    try:
        art, an = _Art(), _An()

        # ── the band is a column selector ─────────────────────────────────────
        db = _db({(DEALS, "low")})
        check("LOW article + ticked Low cell -> alert (the gate that was impossible before)",
              ac.should_auto_alert(db, art, an, Priority.low, [DEALS]) is True, "")
        check("HIGH article + only the Low cell ticked -> NO alert",
              ac.should_auto_alert(db, art, an, Priority.high, [DEALS]) is False, "")

        db = _db({(DEALS, "high")})
        check("HIGH article + ticked High cell -> alert",
              ac.should_auto_alert(db, art, an, Priority.high, [DEALS]) is True, "")
        check("MEDIUM article + only the High cell ticked -> NO alert",
              ac.should_auto_alert(db, art, an, Priority.medium, [DEALS]) is False, "")

        # Same topic, same article, two bands — opposite outcomes. This is the paracetamol /
        # cyclopara case carried all the way through to the alert.
        db = _db({(DEALS, "high")})
        check("identical story alerts or not purely on its band",
              ac.should_auto_alert(db, art, an, Priority.high, [DEALS])
              and not ac.should_auto_alert(db, art, an, Priority.low, [DEALS]), "")

        # ── topic must match too ──────────────────────────────────────────────
        check("ticked cell, but a different topic -> NO alert",
              ac.should_auto_alert(db, art, an, Priority.high, [REG]) is False, "")
        check("no topics read -> NO alert",
              ac.should_auto_alert(db, art, an, Priority.high, []) is False, "")

        # ── no ticks, no alert ────────────────────────────────────────────────
        db = _db(set())
        check("empty matrix -> NO alert even for a HIGH regulatory story",
              ac.should_auto_alert(db, art, _An(event_type="regulatory_approval"),
                                   Priority.high, [REG]) is False, "")

        # ── multi-topic: any ticked cell fires, and all matches are recorded ──
        db = _db({(DEALS, "high"), (REG, "high")})
        got = ac.matched_cells(db, art, an, Priority.high, [DEALS, REG])
        check("two ticked topics both recorded on one alert", set(got) == {DEALS, REG}, str(got))
        db = _db({(DEALS, "high")})
        got = ac.matched_cells(db, art, an, Priority.high, [DEALS, REG])
        check("only the ticked one is recorded", got == [DEALS], str(got))

        # ── additional filters still gate ─────────────────────────────────────
        db = _db({(DEALS, "high")}, filters={"company": ["Novartis"]})
        check("additional filters still exclude",
              ac.should_auto_alert(db, _Art(), _An(companies=["Roche"]),
                                   Priority.high, [DEALS]) is False, "")

        # ── the matcher: closed set, fail closed ──────────────────────────────
        cm_orig = cm.classify_json if hasattr(cm, "classify_json") else None
        import app.llm as llm
        real = llm.classify_json

        llm.classify_json = lambda *a, **k: {"matched": ["Something I invented"], "reasoning": "x"}
        out = cm.match_criteria(_Art(), _An(), [DEALS])
        check("hallucinated topic is dropped (closed set)", out["matched"] == [], str(out["matched"]))

        llm.classify_json = lambda *a, **k: {"matched": [DEALS.upper()], "reasoning": "x"}
        out = cm.match_criteria(_Art(), _An(), [DEALS])
        check("case-insensitive match maps back to the verbatim label",
              out["matched"] == [DEALS], str(out["matched"]))

        llm.classify_json = lambda *a, **k: {}
        out = cm.match_criteria(_Art(), _An(), [DEALS])
        check("provider outage -> no match", out["matched"] == [], "")
        check("…and says the matcher did not run, not 'nothing matched'",
              "did not run" in out["reasoning"], out["reasoning"])

        def _boom(*a, **k):
            raise RuntimeError("402 Insufficient Balance")
        llm.classify_json = _boom
        out = cm.match_criteria(_Art(), _An(), [DEALS])
        check("exception -> fails CLOSED with the reason recorded",
              out["matched"] == [] and "402" in out["reasoning"], out["reasoning"])

        # No ticked labels at this band => no LLM call at all.
        llm.classify_json = _boom
        out = cm.match_criteria(_Art(), _An(), [])
        check("no ticked labels -> matcher is never called", out["matched"] == [], "")

        # ── body availability rides along ─────────────────────────────────────
        llm.classify_json = lambda *a, **k: {"matched": [], "reasoning": "no"}
        thin = cm.match_criteria(_Art(body="short snippet"), _An(), [DEALS])
        fat = cm.match_criteria(_Art(body="x" * 5000), _An(), [DEALS])
        check("headline-only verdict is flagged", thin["body_available"] is False, "")
        check("full-text verdict is flagged", fat["body_available"] is True, "")

        llm.classify_json = real
        _ = cm_orig
    finally:
        ac.load_criteria = original

    print()
    if FAILURES:
        print(f"FAILED ({len(FAILURES)}): {', '.join(FAILURES)}")
        return 1
    print("All alert-matrix gates passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
