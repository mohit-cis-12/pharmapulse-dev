"""RAG pipeline — retrieval-augmented Q&A over the article archive.

Flow (Plan.txt §4.12, MVP form):

    question
      → embed (app.embeddings)
        → pgvector cosine retrieve top-N candidates
          → lightweight rerank (similarity + recency)
            → build a numbered source context
              → LLM answer with [N] citations (app.llm, alert profile)

Single-turn: each question is answered independently. Multi-step agentic
querying (LangGraph) is deliberately deferred.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, any_, func, or_, select
from sqlalchemy.orm import Session

from app.embeddings import embed_text
from app.entitlements import ALL
from app.llm import classify_json, run_template
from app.models.article import Article, ArticleEntity, ArticleStatus
from app.models.enrichment import ArticleAIAnalysis, ArticleEmbedding, Priority
from app.scope_gateway import scope_clause

logger = logging.getLogger(__name__)


def _scope_arts(visible) -> list:
    """The ArticleAIAnalysis tenant-scope clause for ``visible`` as a splat-able list
    ([] for ALL). Threaded into every RAG retrieval/structured read so the assistant
    answers only from the caller's entitled corpus (mechanism #1 / K5.01 service-egress)."""
    clause = scope_clause("ArticleAIAnalysis", visible)
    return [] if clause is None else [clause]

# Candidates pulled from pgvector before reranking, and kept after.
_RETRIEVE_K = 30
_CONTEXT_K = 12
# Per-source text cap in the context block.
_SOURCE_CHARS = 600
# Articles in these states are never retrieved.
_HIDDEN_STATUSES = [ArticleStatus.filtered_out, ArticleStatus.duplicate]
# Event types with no competitive value — kept out of the assistant's evidence
# (e.g. an equity-grant filing should never be cited as a "MASH development").
_EXCLUDED_EVENT_TYPES = ("administrative",)


def _not_excluded_event():
    """Filter excluding non-CI event types while keeping rows with no analysis."""
    return or_(
        ArticleAIAnalysis.event_type.is_(None),
        ArticleAIAnalysis.event_type.notin_(_EXCLUDED_EVENT_TYPES),
    )

_SYSTEM_PROMPT = """\
You are a pharmaceutical competitive-intelligence analyst assistant. You
answer questions using ONLY the numbered SOURCES provided — never outside
knowledge.

Rules:
- Cite every claim with the source number in square brackets, e.g. [3].
- Be concise and factual; lead with the direct answer.
- If the sources do not contain the answer, say so plainly — do not guess.
- When sources conflict or are dated, note it.
"""


def _retrieve(db: Session, question: str, visible=ALL) -> list[tuple]:
    """Return ``[(Article, ArticleAIAnalysis|None, similarity)]`` for a query."""
    vec = embed_text(question)
    if vec is None:
        return []
    rows = db.execute(
        select(
            Article,
            ArticleAIAnalysis,
            ArticleEmbedding.embedding.cosine_distance(vec).label("dist"),
        )
        .join(ArticleEmbedding, ArticleEmbedding.article_id == Article.id)
        .outerjoin(
            ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id
        )
        # Exclude off-topic items (subject_match=False) and non-CI administrative
        # filings so the assistant never cites e.g. a Nasdaq inducement-award
        # filing as a "MASH development". The N4.04 ANN scope: entitled content only.
        .where(
            Article.status.notin_(_HIDDEN_STATUSES),
            ArticleAIAnalysis.subject_match.isnot(False),
            _not_excluded_event(),
            *_scope_arts(visible),
        )
        .order_by("dist")
        .limit(_RETRIEVE_K)
    ).all()
    return [(a, an, 1.0 - float(dist)) for a, an, dist in rows]


def _retrieve_keyword(db: Session, question: str, visible=ALL) -> list[tuple]:
    """Full-text keyword fallback when no embeddings are available.

    DeepSeek (and other non-OpenAI providers) expose no embeddings API, so the
    pgvector path in ``_retrieve`` returns nothing. Rather than disable the
    assistant, fall back to Postgres full-text search over title + AI summary +
    cleaned body — the Agent still answers with cited sources, lexically rather
    than semantically. Returns the same ``(Article, analysis, score)`` shape so
    ``_rerank`` / ``_build_context`` work unchanged.
    """
    tsquery = func.websearch_to_tsquery("english", question)
    haystack = func.to_tsvector(
        "english",
        func.coalesce(Article.title, "")
        + " "
        + func.coalesce(ArticleAIAnalysis.summary, "")
        + " "
        + func.coalesce(Article.cleaned_text, ""),
    )
    rank = func.ts_rank(haystack, tsquery)
    rows = db.execute(
        select(Article, ArticleAIAnalysis, rank.label("rank"))
        .outerjoin(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(
            Article.status.notin_(_HIDDEN_STATUSES),
            ArticleAIAnalysis.subject_match.isnot(False),
            _not_excluded_event(),
            haystack.op("@@")(tsquery),
            *_scope_arts(visible),
        )
        .order_by(rank.desc())
        .limit(_RETRIEVE_K)
    ).all()
    return [(a, an, float(r)) for a, an, r in rows]


_PRIORITY_WEIGHT = {Priority.high: 1.0, Priority.medium: 0.6, Priority.low: 0.3}


def _rerank(candidates: list[tuple]) -> list[tuple]:
    """Re-score candidates: cosine similarity + recency + CI priority.

    Semantic relevance dominates (0.7); recency (0.15, decaying over ~60 days)
    surfaces newer intel; a priority term (0.15) floats high-impact events
    (approvals, readouts) above routine matches.
    """
    now = datetime.now(timezone.utc)
    scored: list[tuple] = []
    for article, analysis, similarity in candidates:
        when = article.published_at or article.scraped_at
        if when is not None:
            age_days = max(0, (now - when).days)
            recency = max(0.0, 1.0 - age_days / 60.0)
        else:
            recency = 0.0
        pri = _PRIORITY_WEIGHT.get(analysis.priority, 0.5) if analysis else 0.5
        rank = similarity * 0.7 + recency * 0.15 + pri * 0.15
        scored.append((rank, article, analysis, similarity))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:_CONTEXT_K]


def _build_context(reranked: list[tuple]) -> tuple[str, list[dict]]:
    """Return the numbered context block and the parallel sources list."""
    blocks: list[str] = []
    sources: list[dict] = []
    for n, (_rank, article, analysis, similarity) in enumerate(reranked, 1):
        title = (analysis.headline if analysis and analysis.headline else None) or article.title
        summary = (analysis.summary if analysis else None) or (
            article.cleaned_text or ""
        )
        facts = ""
        if analysis and isinstance(analysis.key_facts, list) and analysis.key_facts:
            facts = " Key facts: " + "; ".join(
                str(f) for f in analysis.key_facts[:4]
            )
        when = article.published_at or article.scraped_at
        date_str = when.strftime("%Y-%m-%d") if when else "unknown date"
        body = (summary + facts).strip()[:_SOURCE_CHARS]
        blocks.append(f"[{n}] {title} ({date_str})\n{body}")
        sources.append(
            {
                "n": n,
                "title": title,
                "url": article.canonical_url or article.url,
                "article_id": str(article.id),
                "feed_key": article.feed_key,
                "similarity": round(similarity, 4),
            }
        )
    return "\n\n".join(blocks), sources


# Public alias — reused by app.synthesis so the "So What?" brief shares the exact
# same numbered-source + [N] citation format as the chat RAG answers. Both feed
# it ``(rank, article, analysis, similarity)`` tuples.
build_numbered_context = _build_context

# Reused by app.synthesis for scope-based retrieval (kept here so the priority
# weighting that floats high-impact events stays in one place).
HIDDEN_STATUSES = _HIDDEN_STATUSES
PRIORITY_WEIGHT = _PRIORITY_WEIGHT


_PLAN_SYSTEM = (
    "You convert a pharma competitive-intelligence question into a structured "
    "query plan. Reply with a single JSON object and nothing else."
)


def _plan(question: str) -> dict:
    """Ask the LLM to classify the question into a structured query plan."""
    user = (
        f'Question: "{question}"\n\n'
        'Return JSON with keys:\n'
        '  "mode": "count" | "list" | "narrative"\n'
        '  "entity": a company or drug name in the question, else ""\n'
        '  "event_type": one of regulatory_approval, regulatory_action, '
        'clinical_readout, trial_update, pipeline_update, ma_licensing, '
        'commercial_launch, safety_signal, or ""\n'
        '  "indication": the disease/condition name in the question, else ""\n'
        '  "days": integer lookback (0 = all; "this year" ~= 365, "this quarter" ~= 90)\n'
        'Use "count" for "how many"/"number of", "list" for "which"/"list"/"show all" '
        'with a concrete filter, otherwise "narrative".'
    )
    return classify_json(_PLAN_SYSTEM, user)


def _structured_answer(db: Session, plan: dict, visible=ALL) -> dict | None:
    """Answer count/list questions straight from the structured DB."""
    mode = (plan.get("mode") or "").lower()
    if mode not in ("count", "list"):
        return None
    entity = (plan.get("entity") or "").strip()
    event_type = (plan.get("event_type") or "").strip()
    indication = (plan.get("indication") or "").strip()
    try:
        days = int(plan.get("days") or 0)
    except (TypeError, ValueError):
        days = 0
    if not (entity or event_type or indication):
        return None  # too vague for a structured query — let RAG handle it

    filters = [
        Article.status.notin_(_HIDDEN_STATUSES),
        ArticleAIAnalysis.subject_match.isnot(False),
        _not_excluded_event(),
        *_scope_arts(visible),   # tenant scope (K5.01): entitled content only
    ]
    if event_type:
        filters.append(ArticleAIAnalysis.event_type == event_type)
    if indication:
        # P1-D3: the planner emits a free-text disease name; resolve it to the enabled
        # registry keys via the ontology (synonym-aware) before filtering. Match on
        # the content indication, falling back to the feed-stamped value only when it
        # is NULL. Unresolvable/disabled -> no indication filter (graceful — never
        # silently returns zero just because the name didn't map to a key).
        from app import indications as _ind
        from app import ontology
        try:
            resolved = [k for k in ontology.indication_keys_for(db, [indication])
                        if _ind.is_valid_feed(db, k)]
        except Exception:  # noqa: BLE001 - ontology optional
            db.rollback()
            resolved = []
        if not resolved and _ind.is_valid_feed(db, indication.upper()):
            resolved = [indication.upper()]
        if resolved:
            # About-ness (B4-pre2): match the CONTENT membership (article_feeds.is_content) when the
            # article is classified, falling back to the feed-stamped indications only when NULL.
            # Behavior-neutral pre-expansion (is_content == content_indications); post-expansion it
            # stops retrieving articles that merely SURFACED in the indication's feed but aren't about it.
            from app import membership
            filters.append(or_(
                and_(ArticleAIAnalysis.content_indications.isnot(None),
                     Article.id.in_(membership.content_member_subquery(resolved))),
                and_(ArticleAIAnalysis.content_indications.is_(None),
                     or_(*[k == any_(ArticleAIAnalysis.indications) for k in resolved])),
            ))
    if days > 0:
        filters.append(Article.scraped_at >= datetime.now(timezone.utc) - timedelta(days=days))
    if entity:
        ent_ids = (
            select(ArticleEntity.article_id)
            .where(ArticleEntity.normalized_value.ilike(f"%{entity}%"))
            .distinct().subquery()
        )
        filters.append(Article.id.in_(select(ent_ids.c.article_id)))

    base = (
        select(Article, ArticleAIAnalysis)
        .outerjoin(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(*filters)
    )
    total = db.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = db.execute(base.order_by(Article.scraped_at.desc()).limit(8)).all()

    bits = []
    if event_type:
        bits.append(event_type.replace("_", " "))
    if indication:
        bits.append(f"in {indication}")
    if entity:
        bits.append(f"mentioning {entity}")
    if days > 0:
        bits.append(f"in the last {days} days")
    desc = " ".join(bits) or "matching"

    sources, lines = [], []
    for n, (art, an) in enumerate(rows, 1):
        title = (an.headline if an and an.headline else None) or art.title
        when = art.published_at or art.scraped_at
        lines.append(f"[{n}] {title} ({when.strftime('%Y-%m-%d') if when else 'n/a'})")
        sources.append({
            "n": n, "title": title, "url": art.canonical_url or art.url,
            "article_id": str(art.id), "feed_key": art.feed_key,
        })

    answer = f"**{total}** article(s) {desc}."
    if lines:
        answer += "\n\nMost recent:\n" + "\n".join(lines)
    return {"answer": answer, "sources": sources, "model": "structured-query"}


def answer_question(db: Session, question: str, visible=ALL) -> dict:
    """Answer a question from the archive. Returns ``{answer, sources, model}``.

    ``visible`` (set | ALL) scopes every retrieval + structured read to the caller's
    entitlement (K5.01 service-egress) so the assistant can only cite entitled content.
    No-op for ALL (platform-internal/admin — today's behavior)."""
    question = (question or "").strip()
    if not question:
        return {"answer": "Please ask a question.", "sources": [], "model": None}

    # Agentic step: count/list questions are answered from the structured DB.
    plan = _plan(question)
    if plan:
        structured = _structured_answer(db, plan, visible)
        if structured is not None:
            return structured

    candidates = _retrieve(db, question, visible)
    if not candidates:
        # No semantic vectors (e.g. provider has no embeddings API) — fall back
        # to lexical full-text search so the assistant still works.
        candidates = _retrieve_keyword(db, question, visible)
    if not candidates:
        return {
            "answer": (
                "I couldn't find anything in the archive matching that "
                "question. Try rephrasing with a company, drug, or topic name."
            ),
            "sources": [],
            "model": None,
        }

    reranked = _rerank(candidates)
    context, sources = _build_context(reranked)

    user = (
        f"SOURCES:\n{context}\n\n"
        f"QUESTION: {question}\n\n"
        "Answer the question using only the sources above, citing with [N]."
    )
    result = run_template(_SYSTEM_PROMPT, user)
    return {
        "answer": result.get("content") or "",
        "sources": sources,
        "model": result.get("model"),
    }
