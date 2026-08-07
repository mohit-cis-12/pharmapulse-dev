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

# Per-1K price of a prompt token DeepSeek served from its context cache. Roughly a quarter
# of the fresh-input rate, which is why the enrich prompt's stable-prefix layout is worth
# money: the same tokens cost 0.00027/1K cold and 0.00007/1K warm.
_CACHE_HIT_PER_1K: dict[str, float] = {
    "deepseek-chat": 0.00007,
    "deepseek-reasoner": 0.00014,
}

# ---------------------------------------------------------------------------
# Rates for a model we have not hard-coded, supplied WITHOUT a deploy.
#
# The collation profile currently runs `deepseek-v4-flash`, which is not in the table
# above and is not a model this file can honestly quote a rate for. Guessing one would be
# worse than defaulting, because a fabricated number READS as authoritative in the ledger.
# So: token counts are recorded exactly either way (they come from the provider), the
# price is flagged as an estimate, and the real rate can be pasted from the invoice into
#
#     LLM_PRICE_PER_1K=deepseek-v4-flash:0.00027:0.0011,other-model:0.0001:0.0004
#
# in the env file. Format is `model:prompt_per_1k:completion_per_1k`, comma-separated;
# an optional 4th field sets the cache-hit rate. Overrides WIN over the table above, so
# the same variable also corrects a rate that has since changed.
# ---------------------------------------------------------------------------
_ENV_PRICE_VAR = "LLM_PRICE_PER_1K"
_env_prices_cache: dict[str, tuple[float, float, float | None]] | None = None
_warned_unknown: set[str] = set()


def _env_prices() -> dict[str, tuple[float, float, float | None]]:
    """Parse (and memoise) ``LLM_PRICE_PER_1K``. A malformed entry is skipped with a warning
    rather than raising — a typo in a cost variable must not break the pipeline it measures."""
    global _env_prices_cache
    if _env_prices_cache is not None:
        return _env_prices_cache
    import os

    out: dict[str, tuple[float, float, float | None]] = {}
    for entry in (os.environ.get(_ENV_PRICE_VAR) or "").split(","):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split(":")
        try:
            name = parts[0].strip().lower()
            out[name] = (
                float(parts[1]), float(parts[2]),
                float(parts[3]) if len(parts) > 3 else None,
            )
        except (IndexError, ValueError):
            logger.warning("%s: ignoring malformed entry %r (want model:prompt:completion)",
                           _ENV_PRICE_VAR, entry)
    _env_prices_cache = out
    return out


def _rates(key: str) -> tuple[float, float, float]:
    """(prompt_per_1k, completion_per_1k, cache_hit_per_1k) for a normalised model name.

    Env override first, then the table, then the default — and an unknown model is WARNED
    exactly once, so a silently-mispriced ledger can never again be the reason a cost jump
    is invisible (which is precisely how 2026-08-07 happened)."""
    env = _env_prices().get(key)
    if env is not None:
        return env[0], env[1], env[2] if env[2] is not None else env[0]
    if key in _PRICE_PER_1K:
        p, c = _PRICE_PER_1K[key]
        return p, c, _CACHE_HIT_PER_1K.get(key, p)
    if key and key not in _warned_unknown:
        _warned_unknown.add(key)
        logger.warning(
            "llm_metering: no price for model %r — est_cost_usd is a PLACEHOLDER (%s/%s per 1K). "
            "Token counts are still exact. Set %s=%s:<prompt>:<completion> to price it properly.",
            key, _DEFAULT_PRICE[0], _DEFAULT_PRICE[1], _ENV_PRICE_VAR, key,
        )
    return _DEFAULT_PRICE[0], _DEFAULT_PRICE[1], _DEFAULT_PRICE[0]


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
    p, c, hit_rate = _rates(key)
    hits = max(0, min(int(cache_hit_tokens or 0), int(prompt_tokens or 0)))
    cold = int(prompt_tokens or 0) - hits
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
    cache_hit_tokens: int | None = None,
    cache_miss_tokens: int | None = None,
    indication: str | None = None,
    article_id=None,
    tenant_id=None,
) -> None:
    """Append one row to ``llm_usage`` (best-effort; never raises). ``est_cost_usd`` is computed from
    the price table when not supplied.

    The cached/uncached prompt split is STORED, not just folded into the cost, because the
    two rates are ~50x apart on the live model — so the split, not the token count, is what
    decides the bill, and a cost nobody can recompute is a number nobody can trust. Pass
    ``None`` (the default) when a provider does not report it: the column then stays NULL,
    meaning "not recorded", rather than 0, which would claim nothing was cached."""
    from app.models.llm_usage import LlmUsage

    if est_cost_usd is None:
        est_cost_usd = estimate_cost(model, prompt_tokens, completion_tokens,
                                     cache_hit_tokens or 0)
    try:
        db.add(LlmUsage(
            workload=workload, model=model, prompt_tokens=prompt_tokens or 0,
            completion_tokens=completion_tokens or 0, est_cost_usd=est_cost_usd,
            cache_hit_tokens=cache_hit_tokens, cache_miss_tokens=cache_miss_tokens,
            indication=indication, article_id=article_id, tenant_id=tenant_id,
        ))
        db.commit()
    except Exception:  # noqa: BLE001 — metering must never break the measured work
        logger.warning("record_llm_usage failed for workload=%s", workload, exc_info=True)
        db.rollback()
