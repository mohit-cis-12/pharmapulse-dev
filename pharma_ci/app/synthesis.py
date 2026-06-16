"""Grounded "So What?" synthesis (Plan.txt v3.0 roadmap step A1).

The platform reports facts well; this turns facts into an *implication*. For a
chosen scope — one competitor entity, or a whole indication over the last N days
— it produces a cited analyst brief with three sections:

    ## Key Developments     — what actually happened (every claim cited [n])
    ## Implications for Us   — what it means relative to MY ASSETS
    ## Recommended Actions   — concrete CI next steps

GROUNDED OR SILENT (Plan.txt §V3.0.C). The model may use ONLY the numbered
SOURCES we retrieve; every claim carries a [n] citation; when the window holds no
material signal it must say "Insufficient signal" rather than invent. The system
prompt also forbids attributing one company's asset to another — the same
grounding rule that the battlecard regression (step A4) enforces.

Retrieval is scope-based (not the semantic Q&A of app.rag), but the numbered
source context + [n] mapping is built with ``app.rag.build_numbered_context`` so
citations resolve identically to the chat answers.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.entitlements import ALL
from app.llm import run_template
from app.models.article import Article, ArticleEntity, EntityType
from app.models.enrichment import ArticleAIAnalysis
from app.rag import HIDDEN_STATUSES, PRIORITY_WEIGHT, build_numbered_context
from app.scope_gateway import scope_clause

logger = logging.getLogger(__name__)

# Scope kinds.
SCOPE_ENTITY = "entity"
SCOPE_INDICATION = "indication"

# How many recent articles to pull before scoring, and how many to keep as cited
# sources in the brief.
_RETRIEVE_K = 60
_CONTEXT_K = 14
# Recency decays to zero over this horizon when ranking which sources to cite.
_RECENCY_DAYS = 90.0

_SYNTHESIS_SYSTEM = """\
You are a senior pharmaceutical competitive-intelligence analyst writing a
grounded "So What?" brief for leadership.

You are given numbered SOURCES (recent coverage) and a list of MY ASSETS (the
reader's own programs). Use ONLY the numbered sources — never outside knowledge.

Write scannable Markdown with EXACTLY these three sections, in this order:
## Key Developments
## Implications for Us
## Recommended Actions

Rules:
- Cite every factual claim with the source number(s) in square brackets, e.g.
  [2][5]. In "Key Developments", a bullet with no citation is not allowed.
- Attribute each development to the CORRECT company / asset. Never assign one
  company's asset, molecule or trial to another company. If a rival is only
  mentioned in passing inside the subject's coverage, do NOT present it as the
  subject's own pipeline.
- "Implications for Us" must reason relative to MY ASSETS. If no assets are
  given, frame implications for a pharmaceutical competitive-intelligence team.
- "Recommended Actions" are concrete CI next steps (e.g. monitor a named
  readout, brief leadership on a specific risk, refresh a battlecard).
- Be specific and data-dense: drug / molecule names, mechanisms, trial names and
  phases, dates, endpoints, deal terms. Use bullet points.
- If the sources contain no material development for this scope, reply with
  EXACTLY this line and nothing else:
  **Insufficient signal** in the selected window.
- No preamble, no sign-off.
"""

_INSUFFICIENT = "**Insufficient signal** in the selected window."


def _parse_entity_type(value: str | None) -> EntityType:
    """Map a string to an EntityType, defaulting to company."""
    if not value:
        return EntityType.company
    try:
        return EntityType(value.strip().lower())
    except ValueError:
        return EntityType.company


def _scope_label(scope_type: str, scope_value: str, et: EntityType | None) -> str:
    if scope_type == SCOPE_INDICATION:
        return f"the {scope_value} indication"
    kind = et.value if et else "company"
    return f"{scope_value} ({kind})"


def _retrieve(
    db: Session,
    *,
    scope_type: str,
    scope_value: str,
    et: EntityType,
    days: int,
    visible=ALL,
) -> list[tuple]:
    """Recent, scope-matching articles scored by priority + recency.

    Returns ``[(rank, Article, ArticleAIAnalysis|None, score)]`` — the tuple
    shape ``app.rag.build_numbered_context`` consumes. Tenant-scoped (K5.01): only
    the caller's entitled content feeds the brief. No-op for ALL.
    """
    cutoff = datetime.now(timezone.utc).timestamp() - days * 86400

    filters = [Article.status.notin_(HIDDEN_STATUSES)]
    _art_clause = scope_clause("ArticleAIAnalysis", visible)
    if _art_clause is not None:
        filters.append(_art_clause)
    if scope_type == SCOPE_ENTITY:
        art_ids = (
            select(ArticleEntity.article_id)
            .where(
                ArticleEntity.entity_type == et,
                ArticleEntity.normalized_value == scope_value,
            )
            .distinct()
            .subquery()
        )
        filters.append(Article.id.in_(select(art_ids.c.article_id)))
    elif scope_type == SCOPE_INDICATION:
        filters.append(ArticleAIAnalysis.indications.any(scope_value))
    else:
        return []

    rows = db.execute(
        select(Article, ArticleAIAnalysis)
        .outerjoin(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(*filters)
        .order_by(Article.scraped_at.desc())
        .limit(_RETRIEVE_K)
    ).all()

    now_ts = datetime.now(timezone.utc).timestamp()
    scored: list[tuple] = []
    for article, analysis in rows:
        when = article.published_at or article.scraped_at
        when_ts = when.timestamp() if when else 0.0
        if when_ts and when_ts < cutoff:
            continue
        age_days = max(0.0, (now_ts - when_ts) / 86400) if when_ts else _RECENCY_DAYS
        recency = max(0.0, 1.0 - age_days / _RECENCY_DAYS)
        pri = PRIORITY_WEIGHT.get(analysis.priority, 0.5) if analysis else 0.5
        # Priority dominates (high-impact events lead the brief); recency breaks ties.
        score = pri * 0.7 + recency * 0.3
        scored.append((score, article, analysis, round(score, 4)))

    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:_CONTEXT_K]


def synthesize(
    db: Session,
    *,
    scope_type: str,
    scope_value: str,
    entity_type: str | None = None,
    days: int = 30,
    my_assets: list[str] | None = None,
    visible=ALL,
) -> dict:
    """Generate a grounded "So What?" brief for one scope.

    ``scope_type`` is ``"entity"`` (one competitor — needs ``entity_type``) or
    ``"indication"`` (e.g. MASH). Returns a dict carrying the Markdown brief, the
    numbered sources, the model used and the article count. When the window has
    no material coverage, ``markdown`` is the "Insufficient signal" line and no
    LLM call is made.
    """
    scope_type = (scope_type or "").strip().lower()
    scope_value = (scope_value or "").strip()
    days = max(1, min(int(days or 30), 365))
    assets = [a.strip() for a in (my_assets or []) if a and a.strip()]
    et = _parse_entity_type(entity_type) if scope_type == SCOPE_ENTITY else None
    label = _scope_label(scope_type, scope_value, et)

    base = {
        "scope_type": scope_type,
        "scope_value": scope_value,
        "entity_type": et.value if et else None,
        "days": days,
        "my_assets": assets,
        "scope_label": label,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

    if not scope_value or scope_type not in (SCOPE_ENTITY, SCOPE_INDICATION):
        return {**base, "markdown": _INSUFFICIENT, "sources": [], "model": None, "article_count": 0}

    reranked = _retrieve(
        db, scope_type=scope_type, scope_value=scope_value, et=et or EntityType.company,
        days=days, visible=visible,
    )
    if not reranked:
        return {**base, "markdown": _INSUFFICIENT, "sources": [], "model": None, "article_count": 0}

    context, sources = build_numbered_context(reranked)
    assets_line = ", ".join(assets) if assets else "none specified"
    user = (
        f"SCOPE: {label}  (coverage from the last {days} days)\n\n"
        f"MY ASSETS: {assets_line}\n\n"
        f"SOURCES:\n{context}\n\n"
        'Write the "So What?" brief for this scope using only the sources above, '
        "citing every claim with [N]."
    )
    result = run_template(_SYNTHESIS_SYSTEM, user)
    return {
        **base,
        "markdown": (result.get("content") or "").strip() or _INSUFFICIENT,
        "sources": sources,
        "model": result.get("model"),
        "article_count": len(sources),
    }
