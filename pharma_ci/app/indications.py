"""The single registry accessor every module imports (P1-A2 + P1-A3).

ONE place that answers "what indications do we run, and what do we know about
each?" — collapsing the four divergent "read enabled keys, else fall back to a
literal" call-sites (``clinicaltrials_landscape.resolve_indication_queries``,
``enrich_tasks._indication_vocabulary``, ``registry_tasks._enabled_areas``,
``screening.model.FALLBACK_INDICATIONS``) into one cached read layer.

Cache (P1-A3): each plain-data accessor is wrapped in a process-local TTL cache
keyed by a ``registry_version`` integer held in Redis. A ``therapy_areas`` write
bumps the version (``INCR``) so every api/worker process drops stale reads within
~1s; the 30s TTL is the fail-open backstop when Redis is down (then it behaves
like a plain 30s cache — same availability as today, just a bounded lag). Reads
return plain lists/tuples/strings (JSON-safe, cheap to cache) — never live ORM
objects (which are session-bound and unsafe to cache across requests).

The literal maps (``INDICATION_QUERIES``, ``INDICATION_TERMS``) live here as the
**fallback only** — used when the table is absent/empty (fresh DB, or a failed
read). They are never on the hot path once the registry is seeded.
"""
from __future__ import annotations

import logging
import re
import time

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.models.therapy_area import TherapyArea

logger = logging.getLogger(__name__)

# ── Fallbacks (seed/fallback ONLY — never the hot read path once seeded) ──
# Mirrors of the historical literals; the registry supersedes them when present.
FALLBACK_QUERIES: dict[str, str] = {
    "MASH": 'MASH OR NASH OR "metabolic dysfunction-associated steatohepatitis" OR '
            '"nonalcoholic steatohepatitis"',
    "AUD": '"alcohol use disorder" OR "alcohol dependence" OR "alcohol abuse"',
    "ALD": '"alcoholic hepatitis" OR "alcohol-associated liver disease" OR '
           '"alcoholic liver disease"',
}
FALLBACK_TERMS: dict[str, tuple[str, ...]] = {
    "MASH": ("mash", "nash", "steatohepatitis", "masld", "nafld", "fatty liver",
             "hepatic steatosis", "liver fibrosis"),
    "AUD": ("alcohol use disorder", "alcohol dependence", "alcohol abuse", "alcoholism",
            "alcohol consumption", "heavy drinking", "risky drinking", "alcohol craving",
            "alcohol withdrawal", "drinking behavior"),
    "ALD": ("alcohol-associated liver", "alcohol associated liver", "alcoholic hepatitis",
            "alcoholic liver", "alcohol-related liver", "alcoholic cirrhosis",
            "alcohol-related cirrhosis"),
}

# ── Key validation (P1-A6) ──
_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,31}$")
# Reserved pseudo-keys a real indication may never collide with (UI aggregates /
# rollups). Extended by F5's rollup-key definitions when that lands.
RESERVED_KEYS: frozenset[str] = frozenset({"ALL", "FAVORITES", "NONE"})


def validate_key(raw: str) -> str:
    """Normalize + validate an indication key. Raises ValueError on violation
    (the API layer maps it to a 422). Uppercase, ``^[A-Z][A-Z0-9_]{0,31}$``, and
    not a reserved pseudo-key."""
    k = (raw or "").strip().upper()
    if not _KEY_RE.match(k):
        raise ValueError(
            f"invalid indication key {raw!r}: must match [A-Z][A-Z0-9_]{{0,31}} "
            "(uppercase, starts with a letter, no spaces/punctuation)"
        )
    if k in RESERVED_KEYS:
        raise ValueError(f"key {k!r} is reserved (a UI aggregate), not a real indication")
    return k


# ─────────────────────────── version-stamped TTL cache (P1-A3) ───────────────────────────
_TTL_S = 30.0
_REDIS_VERSION_KEY = "pharma:registry:version"
_CACHE: dict[str, tuple[object, float, int]] = {}   # cache_key -> (value, fetched_monotonic, seen_version)
_redis_client = None
_redis_init = False


def _redis():
    """Lazily build a Redis client; fail-open to None so the accessor degrades to
    TTL-only behaviour when Redis is unreachable (same discipline as the auth limiter)."""
    global _redis_client, _redis_init
    if not _redis_init:
        _redis_init = True
        try:
            import redis  # noqa: PLC0415
            _redis_client = redis.Redis.from_url(
                settings.redis_url, socket_timeout=2, socket_connect_timeout=2, decode_responses=True
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("indications cache: Redis unavailable (%s) — TTL-only mode", exc)
            _redis_client = None
    return _redis_client


def _registry_version() -> int:
    """Current registry version from Redis, or -1 if Redis is unreachable (TTL-only)."""
    r = _redis()
    if r is None:
        return -1
    try:
        v = r.get(_REDIS_VERSION_KEY)
        return int(v) if v is not None else 0
    except Exception:  # noqa: BLE001
        return -1


def bump_registry_version() -> None:
    """Called by every ``therapy_areas`` mutation so all processes drop stale reads."""
    r = _redis()
    if r is None:
        return
    try:
        r.incr(_REDIS_VERSION_KEY)
    except Exception:  # noqa: BLE001
        pass


def clear_cache() -> None:
    """Drop this process's cache (tests / explicit invalidation)."""
    _CACHE.clear()


def _cached(cache_key: str, fetch):
    now = time.monotonic()
    ver = _registry_version()
    ent = _CACHE.get(cache_key)
    if ent is not None:
        value, fetched_at, seen_ver = ent
        fresh_ttl = (now - fetched_at) <= _TTL_S
        if ver == -1:                       # Redis down: TTL-only
            if fresh_ttl:
                return value
        elif seen_ver == ver and fresh_ttl:  # version unchanged AND within TTL
            return value
    value = fetch()
    _CACHE[cache_key] = (value, now, ver)
    return value


# ─────────────────────────────── the read API ───────────────────────────────
def _safe_query(db: Session, fetch):
    """Run a registry read; on any DB error roll back (a failed SELECT aborts the
    txn — InFailedSqlTransaction) so the caller's session stays usable, and signal
    the caller to use its fallback by returning None."""
    try:
        return fetch()
    except Exception as exc:  # noqa: BLE001
        logger.warning("therapy-area registry unavailable (%s) — using fallback", exc)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None


def all_areas(db: Session, *, enabled_only: bool = False) -> list[TherapyArea]:
    """Live ORM rows ordered by position. NOT cached (ORM objects are session-bound)."""
    stmt = select(TherapyArea).order_by(TherapyArea.position.asc(), TherapyArea.key.asc())
    if enabled_only:
        stmt = stmt.where(TherapyArea.enabled.is_(True))
    return list(db.execute(stmt).scalars())


def get_enabled_keys(db: Session) -> list[str]:
    """Enabled indication keys, ordered by position. Cached; falls back to the
    seeded defaults if the table is empty/unreadable."""
    def fetch() -> list[str]:
        rows = _safe_query(db, lambda: db.execute(
            select(TherapyArea.key)
            # "live" = enabled AND not deprecated. The merge path disables a deprecated row, but a
            # standalone PATCH can set status='deprecated' while leaving enabled=True; a deprecated
            # indication is retired, so it must drop out of the canonical live-keys reader uniformly
            # (engine fan-out + is_valid_feed), not just the scheduler. No-op while nothing is deprecated.
            .where(TherapyArea.enabled.is_(True), TherapyArea.status != "deprecated")
            .order_by(TherapyArea.position.asc(), TherapyArea.key.asc())
        ).scalars().all())
        if rows:
            return list(rows)
        return list(FALLBACK_QUERIES.keys())   # fresh/empty DB only
    return _cached("enabled_keys", fetch)


def is_valid_feed(db: Session, key: str) -> bool:
    """Enabled-only membership — the replacement for every hardcoded VALID_FEEDS gate."""
    return (key or "").strip().upper() in set(get_enabled_keys(db))


def default_key(db: Session) -> str | None:
    """The registry's default indication (P1-C8): the ``is_default`` enabled key with
    the lowest position, else the first enabled key, else None. Replaces the hardcoded
    ``default='MASH'`` on the trial-report export and any other 'pick a default' site."""
    def fetch() -> str | None:
        row = _safe_query(db, lambda: db.execute(
            select(TherapyArea.key)
            # exclude deprecated (a seeded is_default row can be PATCH-deprecated while still enabled —
            # is_default DESC would otherwise surface it, and the caller's is_valid_feed check then 404s)
            .where(TherapyArea.enabled.is_(True), TherapyArea.status != "deprecated")
            .order_by(TherapyArea.is_default.desc(), TherapyArea.position.asc(), TherapyArea.key.asc())
        ).scalars().first())
        if row:
            return row
        keys = get_enabled_keys(db)
        return keys[0] if keys else None
    return _cached("default_key", fetch)


def ctgov_query_for(db: Session, key: str) -> str | None:
    """The CT.gov condition query for a key (registry value, else the fallback map)."""
    k = (key or "").strip().upper()

    def fetch() -> str | None:
        q = _safe_query(db, lambda: db.execute(
            select(TherapyArea.ct_gov_query).where(TherapyArea.key == k)
        ).scalar_one_or_none())
        q = (q or "").strip() if q is not None else ""
        return q or FALLBACK_QUERIES.get(k)
    return _cached(f"ctq:{k}", fetch)


def keyword_terms_for(db: Session, key: str) -> tuple[str, ...]:
    """The topical keyword vocabulary for a key (registry ``keyword_terms``, else
    the fallback ``INDICATION_TERMS``)."""
    k = (key or "").strip().upper()

    def fetch() -> tuple[str, ...]:
        terms = _safe_query(db, lambda: db.execute(
            select(TherapyArea.keyword_terms).where(TherapyArea.key == k)
        ).scalar_one_or_none())
        if terms:
            return tuple(terms)
        return FALLBACK_TERMS.get(k, ())
    return _cached(f"kw:{k}", fetch)


def live_glossary(db: Session, feed_keys, company: str | None, user_vocab: str | None,
                  asset_cap: int = 64, trial_cap: int = 48) -> str:
    """The ASR-biasing glossary string for a live event (→ transcription.prompt_with_vocab).

    Order = the analyst's typed "terms to watch" FIRST (they always win), then the event
    company name, then auto-seeded canonical asset + pivotal-trial names for the event's
    indication(s), pulled from ``keyword_rules``. Previously the glossary was ONLY the
    typed terms, so a call with the field left blank got no glossary at all and mis-heard
    drug names (Scemblix→"Zemblo", Vanrafia→"Venvrasia").

    HONEST LIMITATION: an earnings call spans the company's WHOLE portfolio, but the event
    is scoped to one indication (``feed_keys``), so this seeds that indication's assets
    (e.g. breast-cancer Kisqali) — not cross-indication ones (Kesimpta/Pluvicto). Typed
    terms still cover those. Capped to avoid over-biasing the model onto rare names.
    """
    user = (user_vocab or "").strip()

    def fetch() -> tuple[str, ...]:
        from app.models.feed_config import KeywordRule
        keys = [k for k in (feed_keys or []) if k]
        if not keys:
            return ()
        rows = _safe_query(db, lambda: db.execute(
            select(KeywordRule.tab, KeywordRule.terms, KeywordRule.priority)
            .where(KeywordRule.feed_key.in_(keys), KeywordRule.active.is_(True))
        ).all())
        if not rows:
            return ()
        prio = {"high": 0, "medium": 1, "low": 2}
        assets: list[str] = []
        trials: list[str] = []
        for tab, terms, priority in sorted(rows, key=lambda r: prio.get(r[2], 3)):
            terms = terms or {}
            if tab == "asset":
                names = terms.get("asset") or []
                if names:
                    assets.append(names[0])                 # canonical (first) alias only
            elif tab == "trial":
                trials.extend(terms.get("trial_acronym") or [])
        # Dedupe on an alphanumeric key so "SERENA-1"/"SERENA 1"/"SERENA1" collapse to the
        # first (canonical, usually hyphenated) form; keep priority order.
        out: list[str] = []
        seen: set[str] = set()
        for t in assets[:asset_cap] + trials:
            t = (t or "").strip()
            k = re.sub(r"[^a-z0-9]", "", t.lower())
            if k and k not in seen and len(t) <= 60:
                seen.add(k)
                out.append(t)
                if len(out) >= asset_cap + trial_cap:
                    break
        return tuple(out)

    auto = _cached(f"liveglossary:{','.join(sorted(k for k in (feed_keys or []) if k))}", fetch)
    parts: list[str] = []
    if user:
        parts.append(user)
    if (company or "").strip():
        parts.append(company.strip())
    if auto:
        parts.append(", ".join(auto))
    return "\n".join(parts).strip()


def ctgov_queries(db: Session) -> dict[str, str]:
    """All enabled key -> CT.gov query (the replacement for resolve_indication_queries)."""
    return {k: q for k in get_enabled_keys(db) if (q := ctgov_query_for(db, k))}


def llm_vocab_block(db: Session) -> str:
    """A rendered enum string for LLM prompts — the de-hardcoded replacement for the
    baked-in ``MASH/AUD/ALD`` enums in ``llm.py``/``rag.py`` (D-group). Built once
    per cache window, not per article."""
    def fetch() -> str:
        rows = _safe_query(db, lambda: db.execute(
            select(TherapyArea.key, TherapyArea.label)
            .where(TherapyArea.enabled.is_(True))
            .order_by(TherapyArea.position.asc(), TherapyArea.key.asc())
        ).all())
        if not rows:
            return "\n".join(f"- {k}" for k in FALLBACK_QUERIES)
        return "\n".join(f"- {k}: {label}" for k, label in rows)
    return _cached("llm_vocab", fetch)


def get_tree(db: Session) -> list[dict]:
    """Rollup groups for the UI selector (E7): enabled areas grouped by ``parent_key``
    (the class rollup), ungrouped last. Plain dicts (cacheable, JSON-safe)."""
    def fetch() -> list[dict]:
        rows = _safe_query(db, lambda: db.execute(
            select(TherapyArea.key, TherapyArea.label, TherapyArea.parent_key,
                   TherapyArea.activity_tier)
            .where(TherapyArea.enabled.is_(True))
            .order_by(TherapyArea.position.asc(), TherapyArea.key.asc())
        ).all())
        if not rows:
            return [{"group": None, "items": [{"key": k, "label": k} for k in FALLBACK_QUERIES]}]
        groups: dict[str | None, list[dict]] = {}
        for k, label, parent, tier in rows:
            groups.setdefault(parent, []).append({"key": k, "label": label, "tier": tier})
        ordered = [g for g in groups if g is not None] + ([None] if None in groups else [])
        return [{"group": g, "items": groups[g]} for g in ordered]
    return _cached("tree", fetch)


def resolve_indication_key(db: Session, key: str) -> str:
    """Map a (possibly aliased/renamed) key to the surviving registry key via the
    ``therapy_area_aliases`` table (P0-A9 / G4). Returns the input (uppercased) when
    it is already a live key or has no alias — so callers can always join on the
    result. Never raises on a read error (falls back to the normalized input)."""
    k = (key or "").strip().upper()
    if not k:
        return k
    row = _safe_query(db, lambda: db.execute(
        text("SELECT ta.key FROM therapy_area_aliases a "
             "JOIN therapy_areas ta ON ta.id = a.therapy_area_id "
             "WHERE a.alias_key = :k"),
        {"k": k},
    ).scalar())
    return row or k
