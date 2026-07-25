"""P5-A3/A4 — category-skill loader + router + branded-docx renderer over a FIXTURE skill.

run_skill's spec step needs an LLM (covered separately at the stub seam), but the three on-disk
mechanisms around it are LLM-free and were untested end-to-end: (1) _parse_skill reads a SKILL.md
directory into a Skill (frontmatter name/description/triggers/indications + body instructions);
(2) route_skill auto-fires the right category skill for matching news, indication-scoped, above the
confidence floor; (3) _render_docx runs the skill's scripts/build_alert.py subprocess with
(spec, out, template) and returns valid .docx bytes. This builds a throwaway fixture skill (minimal
SKILL.md + a stdlib build_alert.py + a minimal-but-valid .docx template) and drives all three — proving
A3/A4 activate the moment the real 6 category SKILL.md + branded templates are dropped into SKILLS_DIR
(the closest analog to test_mondo_a6_integration). Self-cleaning tempdir; restores the module skill cache.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_skill_pipeline.py
"""
from __future__ import annotations

import io
import sys
import tempfile
import zipfile
from pathlib import Path

from app import skills_runtime as SR

FAILURES: list[str] = []

# ── a minimal but VALID OOXML wordprocessing document (stdlib zip; opens in Word) ──
_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.document.main+xml"/></Types>'
)
_DOTRELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/officeDocument" Target="word/document.xml"/></Relationships>'
)
_DOCUMENT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:body><w:p><w:r><w:t>CI Alert</w:t></w:r></w:p></w:body></w:document>'
)
# fixture build_alert.py: the real subprocess contract is (spec_path, out_path, template_path) → write
# the branded .docx. This stdlib stand-in proves it: consume the spec (require a headline) then emit the
# template as the alert (a real build script fills the template; here passthrough is enough to validate bytes).
_BUILD_ALERT = (
    "import json, shutil, sys\n"
    "spec = json.loads(open(sys.argv[1], encoding='utf-8').read())\n"
    "assert spec.get('headline'), 'spec missing headline'\n"
    "shutil.copyfile(sys.argv[3], sys.argv[2])\n"
)
_SKILL_MD = (
    "---\n"
    "name: zz-mash-earnings\n"
    "description: ZZ fixture category skill. Triggers on quarterly results. Produces a branded .docx.\n"
    "triggers: [earnings, revenue, guidance]\n"
    "indications: [MASH]\n"
    "---\n"
    "You are a CI analyst. Summarize the triggering financial news into the alert spec.\n"
)


def _write_docx(path: Path) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CONTENT_TYPES)
        z.writestr("_rels/.rels", _DOTRELS)
        z.writestr("word/document.xml", _DOCUMENT)
    path.write_bytes(buf.getvalue())


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _is_valid_docx(data: bytes | None) -> bool:
    if not data or data[:2] != b"PK":
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return "word/document.xml" in z.namelist()
    except Exception:  # noqa: BLE001
        return False


def main() -> int:
    saved_cache = dict(SR._SKILLS)
    with tempfile.TemporaryDirectory() as tmp:
        sk_dir = Path(tmp) / "zz-mash-earnings"
        (sk_dir / "scripts").mkdir(parents=True)
        (sk_dir / "templates").mkdir(parents=True)
        (sk_dir / "SKILL.md").write_text(_SKILL_MD, encoding="utf-8")
        (sk_dir / "scripts" / "build_alert.py").write_text(_BUILD_ALERT, encoding="utf-8")
        _write_docx(sk_dir / "templates" / "ci-alert-template.docx")

        try:
            # ── (1) loader: SKILL.md dir → Skill ──
            skill = SR._parse_skill(sk_dir)
            check("loader parses the SKILL.md directory into a Skill", skill is not None, "")
            if skill is None:
                raise RuntimeError("parse failed")
            check("loader reads frontmatter name", skill.id == "zz-mash-earnings", skill.id)
            check("loader mines the trigger vocabulary", "earnings" in skill.triggers, str(skill.triggers))
            check("loader scopes the skill to its indication", "MASH" in skill.indications, str(skill.indications))
            check("loader keeps the body as instructions", "CI analyst" in skill.instructions, "")

            # ── (2) router: matching news → this skill, indication-scoped, above the floor ──
            SR._SKILLS.clear()
            SR._SKILLS[skill.id] = skill   # isolate routing to the fixture (no real skills interfere)
            hit = SR.route_skill("Q3 earnings beat on higher revenue and raised full-year guidance",
                                 indications=["MASH"])
            check("router auto-fires the category skill on matching news", hit is not None and hit.id == skill.id,
                  hit.id if hit else "None")
            off = SR.route_skill("Q3 earnings beat on higher revenue and raised guidance", indications=["AUD"])
            check("router respects indication scope (no fire for a different indication)", off is None,
                  off.id if off else "None")
            weak = SR.route_skill("the company issued a routine corporate update", indications=["MASH"])
            check("router stays silent below the confidence floor (no weak guess)", weak is None,
                  weak.id if weak else "None")

            # ── (3) renderer: build_alert.py subprocess (spec, out, template) → valid .docx bytes ──
            data, _pdf = SR._render_docx(skill, {"headline": "Q3 earnings beat", "segments": []})
            check("renderer runs build_alert.py and returns a valid branded .docx", _is_valid_docx(data),
                  f"{len(data) if data else 0} bytes")
            bad, _ = SR._render_docx(skill, {})   # no headline → build script exits non-zero
            check("renderer returns None when the build script fails (contract enforced)", bad is None, "")
        finally:
            SR._SKILLS.clear()
            SR._SKILLS.update(saved_cache)

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — category-skill loader + router + branded-docx renderer work over a fixture "
          "skill (SKILL.md→Skill, indication-scoped auto-route above the floor, build_alert.py→valid .docx); "
          "confirms A3/A4 activate the moment the real category skills are dropped into SKILLS_DIR (P5-A3/A4)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
