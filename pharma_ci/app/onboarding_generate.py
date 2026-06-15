"""Onboarding config generators (P5-B2/B4) — turn a disease name into DRAFT config.

Two generators behind the Wizard's "generate" step. Everything they produce is persisted via
``app.config_drafts.add_draft`` as ``status='draft'`` — NOTHING reaches a live feed until the analyst
approves it (B5). Generation runs ONCE at onboarding (not per cycle), so it never touches the P4
steady-state cost guardrail.

* **B4 ``build_ct_gov_query``** — DETERMINISTIC (no LLM): a boolean-OR CT.gov query over the
  indication's keyword vocabulary (registry ``keyword_terms`` / fallback). Reviewable; the Wizard can
  preview its live hit-count before activation.
* **B2 ``draft_config``** — ONE LLM call (the ``classify`` seam, injectable → testable + mockable, and
  it gracefully returns empties when the LLM profile is disabled) drafts synonyms / starter keyword
  rules / competitor names, grounded by the disease label (+ its MONDO term/synonyms when available).
  Real generation is a config flip once the MONDO data is ingested + LLM keys are set; the plumbing +
  draft persistence are complete and proven here.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

_SCHEMA_HINT = (
    '{"synonyms": ["..."], '
    '"keyword_rules": [{"tab": "asset", "terms": {"indication": ["..."]}, "priority": "medium"}], '
    '"competitors": ["Company A", "Company B"]}'
)


def build_ct_gov_query(db: Session, indication: str) -> str:
    """B4 — a boolean-OR CT.gov condition query from the indication's keyword vocabulary. Multi-word
    terms are quoted. Returns ``""`` when no vocabulary is known (analyst then types one)."""
    from app import indications

    seen: set[str] = set()
    parts: list[str] = []
    for term in indications.keyword_terms_for(db, indication):
        t = (term or "").strip()
        if not t or t.lower() in seen:
            continue
        seen.add(t.lower())
        parts.append(f'"{t}"' if " " in t else t)
    return "(" + " OR ".join(parts) + ")" if parts else ""


def _default_classify(system: str, user: str) -> dict:
    from app.llm import classify_json
    return classify_json(system, user)


def draft_config(db: Session, indication: str, *, mondo_term: str | None = None, classify=None) -> dict:
    """B2 — one LLM call → ``{synonyms, keyword_rules, competitors}`` draft for the disease, grounded
    by its label (+ MONDO term when given). ``classify(system, user) -> dict`` is injectable (defaults
    to app.llm.classify_json); a disabled/failed LLM yields empty lists (no draft, never raises)."""
    classify = classify or _default_classify
    label = mondo_term or indication
    system = ("You draft pharma competitive-intelligence configuration for one disease indication. "
              "Be precise and on-topic; return ONLY a JSON object, no prose.")
    user = (f"Disease indication: {label}.\nDraft, as JSON exactly matching this schema "
            f"{_SCHEMA_HINT}: a synonym list (disease names + abbreviations), 3-5 starter keyword_rules "
            f"(Google-News query rows; tab is 'asset'), and a first-pass list of competitor company "
            f"names active in this indication. Ground strictly in well-established facts.")
    data = classify(system, user) or {}
    return {
        "synonyms": [str(s) for s in (data.get("synonyms") or []) if str(s).strip()],
        "keyword_rules": [r for r in (data.get("keyword_rules") or []) if isinstance(r, dict)],
        "competitors": [str(c) for c in (data.get("competitors") or []) if str(c).strip()],
    }


def persist_drafts(db: Session, indication: str, drafted: dict, *, provenance: str = "llm") -> dict:
    """Persist a ``draft_config`` result as review-able config_drafts (synonyms, keyword_rules, and a
    competition_groups 'Key competitors' draft from the competitor list). Returns the new draft ids by
    kind. Caller commits."""
    from app import config_drafts

    out: dict[str, str] = {}
    if drafted.get("synonyms"):
        out["synonyms"] = str(config_drafts.add_draft(
            db, indication, "synonyms", drafted["synonyms"], provenance=provenance))
    if drafted.get("keyword_rules"):
        out["keyword_rules"] = str(config_drafts.add_draft(
            db, indication, "keyword_rules", drafted["keyword_rules"], provenance=provenance))
    if drafted.get("competitors"):
        groups = [{"group_no": 1, "name": f"Key {indication} competitors", "members": drafted["competitors"]}]
        out["competition_groups"] = str(config_drafts.add_draft(
            db, indication, "competition_groups", groups, provenance=provenance))
    return out
