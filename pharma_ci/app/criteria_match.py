"""The AI criteria match — does this article satisfy any topic the analyst ticked?

This replaces ``alert_criteria.map_event_to_topic``, a hand-written Python switch over the LLM's
``event_type`` that could return **17 literal topic strings** against **47 seeded topics**. Thirty
topics could never fire, and the "Add Topic and Question" button produced cells that were silent
no-ops — the analyst ticked a box and nothing on earth could ever match it. Worse, the matcher
compared by exact string equality against labels a seed script owns, so rewording a topic broke it
silently.

The replacement asks a model the question the screen actually poses: *here is an article, here are
the criteria this analyst subscribed to — which, if any, does it satisfy?* Only the labels ticked
**at this article's band** are offered, so the prompt stays short and the model is never asked to
consider a cell that could not fire anyway.

Design notes:

* **Closed-set answer.** The model may only return labels it was given; anything else is dropped.
  A hallucinated topic must not be able to raise an alert.
* **Fail closed.** Any provider error returns "no match, and say so" rather than defaulting to
  alert. An LLM outage must not produce a burst of client-facing alerts; it must produce silence
  plus a visible reason in the evaluation ledger.
* **Headline-only is recorded, never hidden.** When the full text was blocked or the fetch failed
  the model still decides, on the title and whatever the enrichment captured — but
  ``body_available=False`` rides along to the verdict so a thin call is auditable.
"""
from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)

#: Below this many characters the stored body is a snippet, not an article. Google-News RSS
#: descriptions land around 200-400 chars; a real scraped body is thousands.
_BODY_MIN_CHARS = 600

_SYSTEM = (
    "You are a competitive-intelligence analyst. You are given one news article and a list of "
    "intelligence criteria a specific analyst subscribed to. Decide which criteria, if any, the "
    "article genuinely satisfies.\n"
    "Rules:\n"
    "- Answer ONLY with criteria copied verbatim from the supplied list.\n"
    "- An article satisfies a criterion when the criterion is what the article is ABOUT, not "
    "merely something it mentions in passing.\n"
    "- Most articles satisfy nothing. An empty list is the correct and expected answer; do not "
    "reach for a loose match.\n"
    "- If the text is only a headline, judge on the headline and say so in your reasoning."
)


def _article_block(article, analysis) -> tuple[str, bool]:
    """(prompt text, body_available). Uses the enrichment's own fields — the same ones the card
    shows — so the matcher reads what the analyst reads."""
    body = getattr(article, "cleaned_text_en", None) or getattr(article, "cleaned_text", None) or ""
    body_available = len(body.strip()) >= _BODY_MIN_CHARS
    facts = getattr(analysis, "key_facts", None) or []
    if isinstance(facts, list):
        facts_txt = "\n".join(f"- {f}" for f in facts[:8])
    else:
        facts_txt = str(facts)
    parts = [
        f"HEADLINE: {getattr(analysis, 'headline', None) or getattr(article, 'title', '') or ''}",
        f"EVENT TYPE: {getattr(analysis, 'event_type', None) or 'unknown'}",
        f"COMPANIES: {', '.join(getattr(analysis, 'companies', None) or []) or 'none extracted'}",
        f"PRODUCTS: {', '.join(getattr(analysis, 'products', None) or []) or 'none extracted'}",
        f"SUMMARY: {getattr(analysis, 'summary', None) or ''}",
        f"KEY FACTS:\n{facts_txt}" if facts_txt else "",
        f"COMPETITIVE READ: {getattr(analysis, 'competitive_implications', None) or ''}",
    ]
    if body_available:
        parts.append(f"ARTICLE TEXT (truncated):\n{body[:4000]}")
    else:
        parts.append(
            "ARTICLE TEXT: unavailable — the full text could not be fetched (blocked or failed). "
            "Judge on the headline and the fields above."
        )
    return "\n".join(p for p in parts if p), body_available


def match_criteria(article, analysis, labels: list[str], triggers: dict | None = None) -> dict:
    """``{matched: [label, …], reasoning: str, body_available: bool}``.

    ``labels`` are the topic labels ticked at THIS article's band. Empty in, empty out — no LLM
    call is made, because there is nothing that could match.

    ``triggers`` maps a label to its agreed "what triggers an alert" sentence. Supplying it is
    what makes the match reproducible: "Supply chain updates" alone is a category a model will
    read however it likes, whereas "Disruption, shortage, recall or allocation affecting a
    tracked product" is a testable condition — and it is the wording the analyst and the client
    signed off on, so the model is applying their definition rather than inventing one.
    """
    labels = [str(x) for x in (labels or []) if str(x).strip()]
    if not labels:
        return {"matched": [], "reasoning": "no criteria ticked at this band", "body_available": None}

    text, body_available = _article_block(article, analysis)
    triggers = triggers or {}
    numbered = "\n".join(
        f"{i + 1}. {label}"
        + (f"\n   Triggers when: {triggers[label]}" if triggers.get(label) else "")
        for i, label in enumerate(labels)
    )
    user = (
        f"CRITERIA THIS ANALYST SUBSCRIBED TO:\n{numbered}\n\n"
        f"ARTICLE:\n{text}\n\n"
        'Reply as JSON: {"matched": ["<verbatim criterion>", …], "reasoning": "<one sentence>"}. '
        'Use an empty list when the article satisfies none of them.'
    )

    try:
        from app.llm import PROFILE_ALERT, classify_json
        raw = classify_json(_SYSTEM, user, profile=PROFILE_ALERT, max_tokens=512)
    except Exception as exc:  # noqa: BLE001 — fail CLOSED, never alert on an outage
        logger.warning("criteria_match: provider error, treating as no-match: %s", exc)
        return {"matched": [], "reasoning": f"matcher unavailable ({exc})",
                "body_available": body_available}

    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:  # noqa: BLE001
            logger.warning("criteria_match: unparseable response, treating as no-match")
            return {"matched": [], "reasoning": "matcher returned unparseable output",
                    "body_available": body_available}
    if not isinstance(raw, dict):
        return {"matched": [], "reasoning": "matcher returned no object",
                "body_available": body_available}
    # classify_json swallows provider failures and an unusable profile into `{}`, which is
    # otherwise indistinguishable from a real "satisfies nothing". Both are no-alert, but only
    # one of them means the matcher never ran — and a silent outage that reads as "nothing was
    # alert-worthy today" is exactly the failure an analyst cannot detect from the outside.
    if not raw:
        logger.warning("criteria_match: empty response (profile unusable or call failed)")
        return {"matched": [], "reasoning": "matcher did not run (no model configured or call failed)",
                "body_available": body_available}

    # Closed set: only labels we offered may come back. A model that invents a topic — or
    # returns a near-miss paraphrase — must not be able to raise an alert.
    allowed = {label.strip().lower(): label for label in labels}
    matched = [
        allowed[str(m).strip().lower()]
        for m in (raw.get("matched") or [])
        if str(m).strip().lower() in allowed
    ]
    return {
        "matched": list(dict.fromkeys(matched)),
        "reasoning": str(raw.get("reasoning") or "").strip()[:2000],
        "body_available": body_available,
    }
