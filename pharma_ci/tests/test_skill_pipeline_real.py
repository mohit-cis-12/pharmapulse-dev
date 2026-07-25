"""P5-A3/A4 — the REAL shipped category skills load, route, and render (everything but the LLM step).

test_skill_pipeline proves the loader/router/renderer mechanism on a throwaway fixture; this proves the
six REAL branded skills under SKILLS_DIR (mash-{earnings,partnerships,pipeline,regulatory,guidelines,
market-access}-alert) are wired end-to-end: each SKILL.md parses into a Skill with a build script +
template, route_skill auto-fires the CORRECT category for a representative headline of that category
(grounded in app/skill_routing.ROUTING), and each skill's real scripts/build_alert.py renders its real
branded templates/ci-alert-template.docx into a valid .docx from a spec. The only step not exercised is
run_skill's LLM spec generation (needs a model/key) — proven separately at the stub seam
(test_b2_llm_integration). Read-only against the shipped skills; renders to a temp dir.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_skill_pipeline_real.py
"""
from __future__ import annotations

import io
import sys
import zipfile

from app import skills_runtime as SR

FAILURES: list[str] = []

# representative, category-distinctive headlines (keywords drawn from app/skill_routing.ROUTING) →
# the skill that must win. Indication-scoped to MASH (the shipped skills' scope).
_CASES = [
    ("mash-earnings-alert",
     "Madrigal reports Q3 2025 earnings: net revenue up, raises full-year revenue guidance on its earnings call"),
    ("mash-partnerships-alert",
     "Novo Nordisk to acquire a MASH biotech in a licensing and collaboration deal with an upfront payment"),
    ("mash-pipeline-alert",
     "89bio announces positive topline phase 3 readout, met the primary endpoint in its pivotal trial"),
    ("mash-regulatory-alert",
     "FDA grants accelerated approval; CHMP adopts a positive opinion on marketing authorisation"),
    ("mash-guidelines-alert",
     "AASLD updates its clinical practice guideline with a new consensus statement on standard of care"),
    ("mash-market-access-alert",
     "NICE issues a reimbursement recommendation; payer formulary coverage and HTA cost-effectiveness reviewed"),
]

_SPEC = {
    "date": "6th May 2026", "headline": "Test alert headline for the render contract",
    "reference_label": "Reference",
    "sections": [
        {"label": "Summary", "blocks": [{"runs": [{"t": "A factual one-line summary."}]}]},
        {"label": "Insights", "blocks": [{"bullet": 0, "runs": [{"t": "Lead-in: ", "b": True},
                                                                {"t": "an insight."}]}]},
    ],
    "references": [{"text": "Source release", "url": "https://example.org/release"}],
}


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _valid_docx(data: bytes | None) -> bool:
    if not data or data[:2] != b"PK":
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return "word/document.xml" in z.namelist()
    except Exception:  # noqa: BLE001
        return False


def main() -> int:
    all_skills = SR.load_skills(force=True)
    # SKILLS_DIR now also holds other skill families (the Stemline breast-cancer alerts — a different
    # engine: blocks spec, build_newsflash.py, no template; covered by test_stemline_newsflash). This
    # test is about the six MASH category skills, so it asserts over THOSE, not over everything loaded.
    skills = {sid: sk for sid, sk in all_skills.items() if sid.startswith("mash-")}
    check("all six shipped category skills load", len(skills) == 6, f"{sorted(skills)}")

    # The disease acronym renders ALL-CAPS in the derived display label (the user-facing skill name):
    # the slug "mash-earnings-alert" → "MASH Earnings Alert", never "Mash …".
    labels = [sk.label for sk in skills.values()]
    check("derived skill labels keep MASH all-caps (never 'Mash')",
          all(lbl.startswith("MASH ") and "Mash" not in lbl for lbl in labels), str(sorted(labels)))
    for sid in [c[0] for c in _CASES]:
        sk = skills.get(sid)
        check(f"{sid}: parsed with a build script + template",
              sk is not None and sk.build_script.is_file() and sk.template_docx.is_file(), "")

    # ── routing: each category-distinctive headline auto-fires its OWN skill ──
    for expected, headline in _CASES:
        hit = SR.route_skill(headline, indications=["MASH"])
        check(f"routes to {expected}", hit is not None and hit.id == expected,
              hit.id if hit else "None")

    # ── P5-A genericization: these skills are indication-agnostic (indications=()) and auto-fire for ANY
    # indication, not just MASH — so a newly-onboarded indication (e.g. PBC) gets the right category.
    # (An indication that HAS its own house alerts scopes them to itself — `indications: [BC_HRP]` on the
    # Stemline skills — which is what makes them win that indication's dropdown over these generic six.) ──
    check("skills are category-generic (no single-indication lock)",
          all(s.indications == () for s in skills.values()), str({k: s.indications for k, s in skills.items()}))
    for expected, headline in _CASES:
        hit = SR.route_skill(headline, indications=["PBC"])   # a non-MASH indication
        check(f"auto-fires {expected} for a non-MASH indication (PBC)",
              hit is not None and hit.id == expected, hit.id if hit else "None")

    # ── render: each skill's REAL build_alert.py + REAL branded template → a valid .docx ──
    # _SPEC is the sections-engine spec, so this drives the sections skills only (each engine's
    # renderer is proven against its OWN spec shape — the blocks engine in test_stemline_newsflash).
    for sid, sk in sorted(skills.items()):
        data, _pdf = SR._render_docx(sk, _SPEC)
        check(f"{sid}: real build_alert.py renders a valid branded .docx",
              _valid_docx(data), f"{len(data) if data else 0} bytes")

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — the six REAL shipped category skills load, auto-route to the correct category, "
          "and render their real branded .docx end-to-end (only the LLM spec step is gated on a model/key, "
          "covered at the stub seam) (P5-A3/A4)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
