"""Hybrid priority engine — rules + LLM signal + source trust.

`Plan.txt` §4.7: priority must never be decided by the LLM alone. This module
computes a 0–100 score by summing the weights of every priority rule an
article matches, then maps the score onto a High / Medium / Low / Ignore band.

The rule weights live in the ``priority_rule_weights`` table (seeded by
``scripts/seed_weights.py``) so they can be tuned without a code change. The
keyword-rule priority the user set on the surfacing feed acts as a *floor* —
an article never ranks below what the user explicitly asked for.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.alert import PriorityRuleWeight
from app.models.enrichment import Priority

# Score → band cutoffs (Plan.txt §4.7).
_BAND_HIGH = 75
_BAND_MEDIUM = 45
_BAND_LOW = 20

# Rank for comparing two Priority values (used for the keyword-priority floor).
_PRIORITY_RANK = {
    Priority.ignore: 0,
    Priority.low: 1,
    Priority.medium: 2,
    Priority.high: 3,
}


def load_weights(db: Session) -> dict[str, int]:
    """Return ``{rule_key: weight}`` for every active priority rule."""
    rows = (
        db.execute(
            select(PriorityRuleWeight).where(PriorityRuleWeight.is_active.is_(True))
        )
        .scalars()
        .all()
    )
    return {r.rule_key: (r.weight or 0) for r in rows}


def band_for_score(score: int) -> Priority:
    """Map a 0–100 score onto a coarse priority band."""
    if score >= _BAND_HIGH:
        return Priority.high
    if score >= _BAND_MEDIUM:
        return Priority.medium
    if score >= _BAND_LOW:
        return Priority.low
    return Priority.ignore


def max_priority(a: Priority | None, b: Priority | None) -> Priority:
    """Return the higher-ranked of two priorities (used for the floor)."""
    candidates = [p for p in (a, b) if p is not None]
    if not candidates:
        return Priority.ignore
    return max(candidates, key=lambda p: _PRIORITY_RANK.get(p, 0))


def _matched_rules(
    enrichment: dict, feed_topic: str | None
) -> list[str]:
    """Return the ``rule_key`` of every priority rule this article matches.

    Detection is conservative — it leans on the structured enrichment fields
    (``event_type``, ``geography``, ``regulatory_body`` …) and a keyword scan
    of the headline + summary + key facts for the event types the LLM's
    coarse ``event_type`` can't disambiguate (CRL vs warning letter, etc.).
    """
    rules: list[str] = []

    # Build a lowercase haystack from the text fields.
    parts: list[str] = [
        str(enrichment.get("headline") or ""),
        str(enrichment.get("summary") or ""),
        str(enrichment.get("competitive_implications") or ""),
    ]
    facts = enrichment.get("key_facts")
    if isinstance(facts, list):
        parts.extend(str(f) for f in facts)
    text = " ".join(parts).lower()

    event = (enrichment.get("event_type") or "").lower()

    # ── Regulatory ────────────────────────────────────────────────────────
    if event == "regulatory_approval":
        rules.append("fda_approval")
    if "complete response letter" in text or re.search(r"\bcrl\b", text):
        rules.append("crl")
    if "warning letter" in text:
        rules.append("warning_letter")
    if "form 483" in text or "483 observation" in text:
        rules.append("form_483")
    if "biosimilar" in text and "approv" in text:
        rules.append("biosimilar_approval")

    # ── Clinical ──────────────────────────────────────────────────────────
    phase = str(enrichment.get("trial_phase") or "").lower()
    if event in ("clinical_readout", "trial_update") and "3" in phase:
        # Only a genuine RESULT readout scores as a Phase 3 event — not a routine
        # "recruiting"/ongoing trial entry (most ClinicalTrials.gov registry items
        # are the latter, and would otherwise inflate every trial to HIGH).
        result_words = (
            "topline", "top-line", "primary endpoint", "met the", "readout",
            "results show", "results showed", "data show", "data showed",
            "demonstrated", "achieved", "statistically significant",
            "did not meet", "failed", "missed", "week 52", "week 48",
        )
        if any(w in text for w in result_words):
            negative = any(
                w in text
                for w in (
                    "did not meet", "failed", "failure", "missed",
                    "disappoint", "discontinu", "halt",
                )
            )
            rules.append("phase3_failure" if negative else "phase3_success")

    # ── M&A / licensing ───────────────────────────────────────────────────
    if event == "ma_licensing":
        if "billion" in text or re.search(r"\$\s?\d+(\.\d+)?\s?b\b", text):
            rules.append("major_ma_over_1b")

    # ── Patent litigation ─────────────────────────────────────────────────
    if "patent" in text and any(
        w in text for w in ("litigation", "lawsuit", "infringement", "court ruling")
    ):
        rules.append("patent_litigation")

    # ── Manufacturing ─────────────────────────────────────────────────────
    if any(
        w in text
        for w in (
            "manufacturing capacity", "cdmo", "production capacity",
            "plant expansion", "facility expansion", "new facility",
        )
    ):
        rules.append("manufacturing_expansion")

    # ── Entity / therapy / competitor ─────────────────────────────────────
    # Every article here came from a tracked indication feed.
    if feed_topic:
        rules.append("tracked_therapy_area")
    if enrichment.get("companies"):
        rules.append("tracked_competitor")

    # ── Geography ─────────────────────────────────────────────────────────
    geo = {str(g).upper() for g in (enrichment.get("geography") or [])}
    if geo & {"US", "USA", "UNITED STATES", "EU", "EUROPE", "EUROPEAN UNION"}:
        rules.append("us_eu_market")

    # ── Source trust ──────────────────────────────────────────────────────
    if enrichment.get("regulatory_body"):
        rules.append("official_source")

    # ── LLM signal ────────────────────────────────────────────────────────
    confidence = enrichment.get("confidence_score") or 0
    try:
        confidence = float(confidence)
    except (TypeError, ValueError):
        confidence = 0.0
    if (enrichment.get("llm_signal") or "").lower() == "high" and confidence >= 0.85:
        rules.append("llm_high_confidence")

    # ── Dampeners ─────────────────────────────────────────────────────────
    if 0 < confidence < 0.6:
        rules.append("low_confidence")

    return rules


def score_article(
    enrichment: dict,
    *,
    feed_topic: str | None,
    weights: dict[str, int],
) -> dict:
    """Score one article. Returns ``{score, priority, matched_rules}``.

    ``score`` is clamped to 0–100. ``duplicate_low_novelty`` and
    ``blog_opinion_only`` rules are not evaluated here — the first needs the
    semantic-dedup signal (Phase 3), the second a publisher classifier.
    """
    matched = _matched_rules(enrichment, feed_topic)
    raw = sum(weights.get(rule_key, 0) for rule_key in matched)
    score = max(0, min(100, raw))
    return {
        "score": score,
        "priority": band_for_score(score),
        "matched_rules": matched,
    }
