"""Runtime feature-flag overrides — let an admin toggle the scaling-plan flags from the UI.

Each scaling flag ships default-OFF in ``app/config.py`` and is normally flipped in ``.env`` (which is
``@lru_cache``'d per process → restart-required). This module adds a DB-override layer: ``flag(name)``
returns the ``feature_flags`` override when set (short-TTL cached) and falls back to the env default
otherwise. The override is read at request/task RUNTIME, so a UI toggle takes effect within seconds with
no restart — EXCEPT flags marked ``restart_required`` (read once at process/beat startup, e.g. the
dispatcher beat schedule), which still need a worker/beat restart to take full effect.

Backward-compatible with the test suite: tests set ``settings.<flag> = True`` directly; with no DB
override present, ``flag()`` reads that via the env fallback, so the existing flag-on tests still pass.
"""
from __future__ import annotations

import time

from app.config import settings

# The scaling flags an admin controls from the UI (Admin → Feature flags). Order = display order.
FLAG_REGISTRY: list[dict] = [
    {"key": "config_resolver_cache", "label": "Config resolver cache", "group": "Performance",
     "restart_required": False,
     "description": "Cache the merged config-template payload (byte-identical, perf at scale)."},
    {"key": "use_sync_chord", "label": "Parallel landscape sync", "group": "Scale-out",
     "restart_required": False,
     "description": "Run the landscape sync as a parallel chord across indications."},
    {"key": "use_feed_dispatchers", "label": "Registry feed dispatchers", "group": "Scale-out",
     "restart_required": True,
     "description": "Replace the hardcoded per-feed beats with 2 registry dispatchers (fan out by "
                    "tier). Read at beat startup — needs a celery_beat restart. Set tiers to hot first."},
    {"key": "tier_sweep_cadence", "label": "Tier sweep cadence", "group": "Scale UX",
     "restart_required": False,
     "description": "Gate alert-rule sweeps by the rule's tier cadence (standard rules ~3h)."},
    {"key": "tier_alert_cap", "label": "Tier alert cap", "group": "Scale UX",
     "restart_required": False,
     "description": "Cap immediate alerts per (indication, sweep) by tier; overflow rolls to digest."},
    {"key": "tier_monitor_cadence", "label": "Tier monitor cadence", "group": "Scale UX",
     "restart_required": False,
     "description": "Layer a per-tier re-run floor on monitor cadence (std ≥6h, longtail ≥24h)."},
    {"key": "tier_weighted_catalysts", "label": "Tier-weighted catalysts", "group": "Scale UX",
     "restart_required": False,
     "description": "The fixed catalyst LLM budget favours hot-indication articles first."},
    {"key": "cross_indication_dedup", "label": "Cross-indication dedup", "group": "Alerts",
     "restart_required": False,
     "description": "One event matched by N indications fires ONE immediate alert, not N."},
    {"key": "digest_rollup_by_indication", "label": "Digest rollup by indication", "group": "Alerts",
     "restart_required": False,
     "description": "Daily digest groups items by indication rather than by rule."},
    {"key": "recipients_from_assignments", "label": "Recipients from assignments", "group": "Alerts",
     "restart_required": False,
     "description": "Alert recipients additively union user_indication_assignment rows."},
    {"key": "live_graph_context", "label": "Live-graph alert context", "group": "Content",
     "restart_required": False,
     "description": "run_skill builds company background LIVE from the entity graph instead of the "
                    "frozen corpus (review alert quality before enabling globally)."},
    {"key": "auto_skill_alerts", "label": "Auto-run CI skills", "group": "Content",
     "restart_required": False,
     "description": "OFF (default): a CI skill runs only when someone presses Run Skill — no branded "
                    ".docx is generated in the background. ON: an auto-alert also auto-routes to a "
                    "skill, generates its .docx and uses its house voice as the alert body."},
    {"key": "admission_requires_keyword", "label": "Keyword match required for admission",
     "group": "Feed quality", "restart_required": False,
     "description": "An article whose FULL BODY was retrieved enters a feed only when one of that "
                    "feed's analyst keyword rows matched it. Where only the title is available the "
                    "rows are tried against the title first, then the relevance AI decides. OFF: "
                    "the body-wide vocabulary scan can admit an article with no analyst rule at "
                    "all, which is how 52%% of BC_HRP arrives today and why an article can appear "
                    "carrying no band. Turn ON per feed, and read what it excludes before trusting "
                    "it — afterwards a missing sheet row costs the STORY, not the band."},
]
_KEYS = {f["key"] for f in FLAG_REGISTRY}

_TTL_SECONDS = 15.0
_cache: dict = {"t": -1e9, "v": {}}


def _overrides() -> dict[str, bool]:
    """The current DB overrides ``{key: enabled}`` — refreshed at most every _TTL_SECONDS so a hot-path
    flag check (per article / per candidate) never hits the DB more than ~once / 15s."""
    now = time.monotonic()
    if now - _cache["t"] < _TTL_SECONDS:
        return _cache["v"]
    try:
        from sqlalchemy import text
        from app.database import SessionLocal
        with SessionLocal() as db:
            rows = db.execute(text("SELECT key, enabled FROM feature_flags")).all()
        _cache["v"] = {k: bool(e) for k, e in rows}
        _cache["t"] = now
    except Exception:  # noqa: BLE001 — table missing / DB hiccup → keep the last good (or empty) map
        _cache["t"] = now
    return _cache["v"]


def flag(name: str, default: bool | None = None) -> bool:
    """Effective value of a scaling flag: DB override if set, else the env/``settings`` default."""
    ov = _overrides().get(name)
    if ov is not None:
        return ov
    val = getattr(settings, name, None)
    return bool(val) if val is not None else bool(default)


def _invalidate() -> None:
    _cache["t"] = -1e9


def set_flag(db, name: str, enabled: bool, updated_by: str | None = None) -> None:
    """Upsert an override (admin toggle). Invalidates the cache so it takes effect on the next read."""
    if name not in _KEYS:
        raise ValueError(f"unknown feature flag {name!r}")
    from sqlalchemy import text
    db.execute(text(
        "INSERT INTO feature_flags (key, enabled, updated_by, updated_at) VALUES (:k, :e, :u, now()) "
        "ON CONFLICT (key) DO UPDATE SET enabled = :e, updated_by = :u, updated_at = now()"),
        {"k": name, "e": bool(enabled), "u": updated_by})
    db.commit()
    _invalidate()


def clear_flag(db, name: str) -> None:
    """Remove an override → the flag reverts to its env/``settings`` default."""
    from sqlalchemy import text
    db.execute(text("DELETE FROM feature_flags WHERE key = :k"), {"k": name})
    db.commit()
    _invalidate()


def effective_flags(db) -> list[dict]:
    """Every registered flag with its effective value + source (override vs env) for the admin UI."""
    from sqlalchemy import text
    ov = {k: (bool(e), ub, ua) for k, e, ub, ua in db.execute(text(
        "SELECT key, enabled, updated_by, updated_at FROM feature_flags")).all()}
    out: list[dict] = []
    for f in FLAG_REGISTRY:
        k = f["key"]
        env_default = bool(getattr(settings, k, False))
        if k in ov:
            enabled, ub, ua = ov[k]
            source = "override"
        else:
            enabled, ub, ua, source = env_default, None, None, "env"
        out.append({**f, "enabled": enabled, "env_default": env_default, "source": source,
                    "updated_by": ub, "updated_at": str(ua) if ua else None})
    return out

#: Per-feed opt-in key for the admission rule: ``admission_requires_keyword:BC_HRP``.
_ADMISSION_KEY = "admission_requires_keyword"


def admission_enabled(feed_key: str) -> bool:
    """Is admission-by-keyword on for THIS feed?

    Deliberately per feed, and deliberately opt-in, because a single global switch is destructive
    here. Measured on staging, keyword rules per feed:

        AML 372 · KRAS 361 · ES_SCLC 239 · BC_HRP 226 · ACC 64 · SCZ 53 · MYB 19
        MASH 3 · ALD 2 · AUD 2
        KRAS_NSCLC 0 · KRAS_CRC 0 · KRAS_PDAC 0

    The three KRAS child feeds have NO keyword rules at all — they are populated by the parent's
    rules plus the sibling broadcast — so a global switch would admit nothing and empty 586 live
    articles out of them. MASH/AUD/ALD carry 2-3 rules against 1,148 articles and would collapse
    to almost nothing. Only a feed whose sheet has actually been built can carry this rule, and
    only its owner knows when that is true.

    Requires BOTH: the master switch (a single kill-switch for every feed at once) and a per-feed
    row. Turning the master off disables everything instantly; turning one feed off leaves the
    rest running.
    """
    if not flag(_ADMISSION_KEY):
        return False
    return bool(_overrides().get(f"{_ADMISSION_KEY}:{(feed_key or '').upper()}"))
