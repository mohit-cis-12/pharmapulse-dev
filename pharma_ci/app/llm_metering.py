"""LLM metering (P4-D4) — record per-call token usage + estimated cost into the ``llm_usage`` ledger.

The single chokepoint LLM call sites write through so cost is provable per workload / indication /
cycle (the evidence behind the P4-D2 cost-flat guarantee). Best-effort by contract: a metering failure
must NEVER break the LLM work it measures, so callers wrap loosely and ``record_llm_usage`` swallows
its own commit errors.

Rough price table (USD per 1K tokens) for ``est_cost`` — approximate, for trend/budget visibility, not
billing. Unknown models fall back to a small default so spend is never silently zero.
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# (prompt_per_1k, completion_per_1k) USD. Approximate — for budget trend, not billing.
_PRICE_PER_1K: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.00015, 0.0006),
    "gpt-4o": (0.0025, 0.01),
    "text-embedding-3-small": (0.00002, 0.0),
    # DeepSeek — the collation profile's provider, i.e. the model that actually bills us
    # for every enriched article. It was missing entirely, so every enrich call would have
    # been priced at the _DEFAULT_PRICE placeholder (~2x the real input rate) had anything
    # been metering it at all.
    "deepseek-chat": (0.00027, 0.0011),
    "deepseek-reasoner": (0.00055, 0.00219),
    # Ollama runs on our own box — genuinely free, and must not inflate the ledger.
    "nomic-embed-text": (0.0, 0.0),
    "mxbai-embed-large": (0.0, 0.0),
}
_DEFAULT_PRICE = (0.0005, 0.0015)

# Per-1K price of a prompt token DeepSeek served from its context cache. Roughly a tenth
# of the fresh-input rate, which is why the enrich prompt's stable-prefix layout is worth
# money: the same tokens cost 0.00027/1K cold and 0.00007/1K warm.
_CACHE_HIT_PER_1K: dict[str, float] = {
    "deepseek-chat": 0.00007,
    "deepseek-reasoner": 0.00014,
}


def _normalise_model(model: str | None) -> str:
    """``"deepseek:deepseek-chat"`` -> ``"deepseek-chat"``.

    Call sites record the model as ``f"{provider}:{model}"`` (that string is what lands in
    ``ArticleAIAnalysis.model_version``), but the price table is keyed by bare model name.
    Without this every real model silently missed the table and got _DEFAULT_PRICE."""
    return (model or "").lower().rsplit(":", 1)[-1].strip()


def estimate_cost(model: str | None, prompt_tokens: int, completion_tokens: int,
                  cache_hit_tokens: int = 0) -> float:
    """Approximate USD cost for a call (prompt + completion tokens × the model's per-1K rate).

    ``cache_hit_tokens`` is the subset of ``prompt_tokens`` the provider served from its
    context cache; those are re-priced at the cache rate rather than the fresh-input rate.
    Passing 0 (the default) reproduces the previous all-cold arithmetic exactly."""
    key = _normalise_model(model)
    p, c = _PRICE_PER_1K.get(key, _DEFAULT_PRICE)
    hits = max(0, min(int(cache_hit_tokens or 0), int(prompt_tokens or 0)))
    cold = int(prompt_tokens or 0) - hits
    hit_rate = _CACHE_HIT_PER_1K.get(key, p)
    return round(
        (cold / 1000.0) * p + (hits / 1000.0) * hit_rate + (completion_tokens / 1000.0) * c,
        6,
    )


def record_llm_usage(
    db: Session,
    workload: str,
    *,
    model: str | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    est_cost_usd: float | None = None,
    cache_hit_tokens: int = 0,
    indication: str | None = None,
    article_id=None,
    tenant_id=None,
) -> None:
    """Append one row to ``llm_usage`` (best-effort; never raises). ``est_cost_usd`` is computed from
    the price table when not supplied.

    ``cache_hit_tokens`` only refines the cost estimate — the ledger has no column for it,
    deliberately: adding one would mean a schema migration on a hypertable for a number that
    is fully expressed in the price it produces."""
    from app.models.llm_usage import LlmUsage

    if est_cost_usd is None:
        est_cost_usd = estimate_cost(model, prompt_tokens, completion_tokens, cache_hit_tokens)
    try:
        db.add(LlmUsage(
            workload=workload, model=model, prompt_tokens=prompt_tokens or 0,
            completion_tokens=completion_tokens or 0, est_cost_usd=est_cost_usd,
            indication=indication, article_id=article_id, tenant_id=tenant_id,
        ))
        db.commit()
    except Exception:  # noqa: BLE001 — metering must never break the measured work
        logger.warning("record_llm_usage failed for workload=%s", workload, exc_info=True)
        db.rollback()
