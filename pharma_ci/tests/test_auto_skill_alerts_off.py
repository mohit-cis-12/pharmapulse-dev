"""Auto-run CI skills is OFF: nothing generates a branded document in the background.

A CI skill costs an LLM call and produces a CLIENT-BRANDED .docx that can be attached to a
review-queue alert and mailed out. It must therefore only run when a person asks for one (the
article's "Run Skill" button, or the Summarize tab). This proves the gate:

  1. `auto_skill_alerts` ships OFF, and is an admin-togglable flag.
  2. With it OFF, the auto-alert path NEVER calls route_skill and NEVER calls run_and_store — so
     no LLM spend, no .docx, no house-voice alert body. The plain alert is still queued, carrying
     the AI summary (turning skills off must not silently kill the review queue).
  3. Flipping the flag ON restores the old behaviour exactly (the skill writes the alert).
  4. The MANUAL path is untouched by the flag — run_skill still works, which is the whole point.

Drives the real _maybe_create_realtime_alert with stubs at the boundaries (no LLM, no DB writes),
so it tests the actual production code path, not a copy of it.

    docker compose run --rm --no-deps api python tests/test_auto_skill_alerts_off.py
"""
from __future__ import annotations

import sys
import types
import uuid

from app import feature_flags
from app.config import settings

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


class _Article:
    id = uuid.uuid4()
    title = "AstraZeneca reports positive topline Phase 3 SERENA-6 results in HR+/HER2- breast cancer"
    cleaned_text = "Camizestrant met its primary endpoint. " * 20
    feed_key = "BC_HRP"


class _Analysis:
    headline = "SERENA-6 meets primary endpoint"
    summary = "Camizestrant improved PFS on ctDNA-guided switching."
    competitive_implications = "Direct read-through to ORSERDU's ESR1m lane."
    recommended_action = None
    event_type = "clinical_readout"
    indications = ["BC_HRP"]
    confidence_score = 0.9


class _DB:
    """Captures the Alert row the path adds; every query returns 'nothing yet'."""

    def __init__(self) -> None:
        self.added: list = []

    def add(self, obj) -> None:
        self.added.append(obj)

    def execute(self, *a, **k):
        return types.SimpleNamespace(first=lambda: None, scalar_one_or_none=lambda: None,
                                     all=lambda: [], scalars=lambda: types.SimpleNamespace(first=lambda: None))


def run_path(monkey_on: bool) -> dict:
    """Drive the REAL _maybe_create_realtime_alert with the flag on/off; record what it called."""
    import app.skill_alerts as skill_alerts
    import app.skills_runtime as SR
    from workers import enrich_tasks

    calls = {"route": 0, "run_and_store": 0}

    def fake_route(*a, **k):
        calls["route"] += 1
        return SR.get_skill("stemline-clinical-data-readouts")

    def fake_run_and_store(db, article, skill, **k):
        calls["run_and_store"] += 1
        row = object()
        result = types.SimpleNamespace(ok=True, headline="SKILL HEADLINE", text="SKILL BODY TEXT",
                                       docx_bytes=b"PK", error=None)
        return row, result

    orig_route, orig_ras = SR.route_skill, skill_alerts.run_and_store
    orig_should = enrich_tasks.__dict__.get("_should_auto_alert_patched")
    SR.route_skill = fake_route
    skill_alerts.run_and_store = fake_run_and_store

    # The feed's auto-alert criteria are a separate decision — force it True so we are
    # testing the SKILL gate, not the criteria.
    import app.alert_criteria as ac
    orig_criteria = ac.should_auto_alert
    ac.should_auto_alert = lambda *a, **k: True

    # Flag override (the admin toggle writes the same value to the DB).
    feature_flags._cache["v"] = {"auto_skill_alerts": monkey_on}
    feature_flags._cache["t"] = 1e9  # keep the stub cache warm; never hit the DB

    db = _DB()
    try:
        queued = enrich_tasks._maybe_create_realtime_alert(db, _Article(), _Analysis(), "high")
    finally:
        SR.route_skill, skill_alerts.run_and_store = orig_route, orig_ras
        ac.should_auto_alert = orig_criteria
        feature_flags._invalidate()
        _ = orig_should

    alert = db.added[0] if db.added else None
    return {
        "queued": queued,
        "calls": calls,
        "subject": getattr(alert, "subject", None),
        "body": getattr(alert, "body_text", None),
    }


def main() -> int:
    print("\nAuto-run CI skills — the gate\n")

    # ── 1. ships OFF, and is admin-togglable ─────────────────────────────────
    check("auto_skill_alerts ships OFF", settings.auto_skill_alerts is False,
          str(settings.auto_skill_alerts))
    keys = {f["key"] for f in feature_flags.FLAG_REGISTRY}
    check("exposed as an admin toggle (Admin → Feature flags)", "auto_skill_alerts" in keys)
    entry = next(f for f in feature_flags.FLAG_REGISTRY if f["key"] == "auto_skill_alerts")
    check("takes effect without a restart", entry["restart_required"] is False)

    # ── 2. OFF: no skill runs, no document, plain alert still queued ─────────
    print("\nFLAG OFF (the default)")
    off = run_path(False)
    check("NO skill is routed", off["calls"]["route"] == 0, str(off["calls"]["route"]))
    check("NO document is generated (run_and_store never called)",
          off["calls"]["run_and_store"] == 0, str(off["calls"]["run_and_store"]))
    check("the plain alert is STILL queued for review", off["queued"] is True)
    check("…carrying the AI summary, not a skill body",
          off["subject"] == "SERENA-6 meets primary endpoint"
          and "SKILL BODY TEXT" not in (off["body"] or ""),
          f"subject={off['subject']!r}")

    # ── 3. ON: the old behaviour, exactly ────────────────────────────────────
    print("\nFLAG ON (restores the previous behaviour)")
    on = run_path(True)
    check("the skill IS routed", on["calls"]["route"] == 1, str(on["calls"]["route"]))
    check("the document IS generated", on["calls"]["run_and_store"] == 1)
    check("the skill writes the alert", on["subject"] == "SKILL HEADLINE"
          and on["body"] == "SKILL BODY TEXT", f"subject={on['subject']!r}")

    # ── 4. the MANUAL path is unaffected — that is the point ─────────────────
    print("\nMANUAL PATH (must keep working with the flag off)")
    import app.skills_runtime as SR
    feature_flags._cache["v"] = {"auto_skill_alerts": False}
    feature_flags._cache["t"] = 1e9
    try:
        sk = SR.get_skill("stemline-news-flash")
        check("skills still load and are runnable by hand", sk is not None and sk.build_script.is_file())
        # run_skill has no flag check at all — the gate is only on the AUTO path.
        import inspect
        src = inspect.getsource(SR.run_skill)
        check("run_skill is NOT gated by the flag (the button must always work)",
              "auto_skill_alerts" not in src)
    finally:
        feature_flags._invalidate()

    print(f"\n{'ALL PASS' if not FAILURES else f'{len(FAILURES)} FAILURES: ' + ', '.join(FAILURES)}\n")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
