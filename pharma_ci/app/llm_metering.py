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
}
_DEFAULT_PRICE = (0.0005, 0.0015)


def estimate_cost(model: str | None, prompt_tokens: int, completion_tokens: int) -> float:
    """Approximate USD cost for a call (prompt + completion tokens × the model's per-1K rate)."""
    p, c = _PRICE_PER_1K.get((model or "").lower(), _DEFAULT_PRICE)
    return round((prompt_tokens / 1000.0) * p + (completion_tokens / 1000.0) * c, 6)


def record_llm_usage(
    db: Session,
    workload: str,
    *,
    model: str | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    est_cost_usd: float | None = None,
    indication: str | None = None,
    article_id=None,
    tenant_id=None,
) -> None:
    """Append one row to ``llm_usage`` (best-effort; never raises). ``est_cost_usd`` is computed from
    the price table when not supplied."""
    from app.models.llm_usage import LlmUsage

    if est_cost_usd is None:
        est_cost_usd = estimate_cost(model, prompt_tokens, completion_tokens)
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
