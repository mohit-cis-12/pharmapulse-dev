"""Onboarding state machine (P5-C3) — guarded ``therapy_areas.onboarding_status`` transitions + rollback.

Activation does several things (publish config, enable feeds, kick the landscape backfill); if one
fails midway the indication must NOT be left half-live. This is the isolation/recoverability guarantee
for onboarding at bulk scale — a failed indication in a 1,000-batch rolls back to ``draft`` and retries
without contaminating the other 999.

The ``onboarding_status`` axis (onboarding lifecycle) is ORTHOGONAL to the ``status`` axis
(deprecate/reinstate), per r9 §3 D2 — this module owns only the former. Valid states + edges:

    draft ──▶ activating ──▶ backfilling ──▶ live ──▶ paused ──▶ live
      │            │              │           │  └────────────▶ archived
      │            ▼              ▼           └──────────────▶ archived
      └▶ archived  failed ◀───────┘   (failed ──▶ draft = rollback, or ──▶ archived)
                     └──▶ draft

``transition`` enforces the edges (raises ``InvalidTransition`` otherwise); ``rollback`` is the
``failed → draft`` recovery. NOTE: full cleanup of config rows promoted during a failed activation is
deterministic only once B8 generation-provenance exists; until then ``rollback`` resets the STATE and
the caller (P5-C4 activate, wrapped in one txn) is what prevents partial live promotion in the first
place. Read-light; the caller owns the txn.
"""
from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.therapy_area import TherapyArea

ONBOARDING_STATES: frozenset[str] = frozenset(
    {"draft", "activating", "backfilling", "live", "failed", "paused", "archived"}
)

# Allowed forward edges per state (a same-state assignment is a no-op, not an error).
VALID_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"activating", "archived"},
    "activating": {"backfilling", "failed"},
    "backfilling": {"live", "failed"},
    "live": {"paused", "archived"},
    "paused": {"live", "archived"},
    "failed": {"draft", "archived"},      # rollback to draft, or discard
    "archived": {"draft"},                # reinstate as a fresh onboarding
}


class InvalidTransition(ValueError):
    """Raised when an onboarding_status edge is not allowed."""


class UnknownFeed(ValueError):
    """Raised when the feed_key has no therapy_areas row."""


def current_status(db: Session, key: str) -> str:
    status = db.execute(
        select(TherapyArea.onboarding_status).where(TherapyArea.key == key)
    ).scalar_one_or_none()
    if status is None:
        raise UnknownFeed(f"no therapy_area {key!r}")
    return status


def can_transition(frm: str, to: str) -> bool:
    """True if ``frm → to`` is allowed (a same-state no-op counts as allowed)."""
    if to not in ONBOARDING_STATES:
        return False
    if frm == to:
        return True
    return to in VALID_TRANSITIONS.get(frm, set())


def transition(db: Session, key: str, to_state: str) -> str:
    """Move ``key`` to ``to_state`` if the edge is valid; returns the new state. Raises
    ``UnknownFeed`` / ``InvalidTransition``. Same-state is an idempotent no-op. Caller commits."""
    if to_state not in ONBOARDING_STATES:
        raise InvalidTransition(f"unknown onboarding state {to_state!r}")
    frm = current_status(db, key)
    if frm == to_state:
        return to_state
    if not can_transition(frm, to_state):
        raise InvalidTransition(f"{key}: {frm!r} → {to_state!r} not allowed")
    db.execute(update(TherapyArea).where(TherapyArea.key == key)
               .values(onboarding_status=to_state))
    return to_state


def rollback(db: Session, key: str) -> str:
    """Recovery path: a ``failed`` (or ``archived``) onboarding returns cleanly to ``draft`` — no
    half-live state. (Deterministic config-row cleanup awaits B8 provenance; this resets the state.)
    Caller commits."""
    return transition(db, key, "draft")


def activate(db: Session, key: str, *, ct_gov_query: str | None = None) -> str:
    """P5-C4 — the 'go live' moment, atomic within the caller's txn: ``draft → activating``, enable
    the feed (+ set ``ct_gov_query`` if given), then ``activating → backfilling`` (the immediate
    landscape backfill is enqueued by the caller, P5-C5). Requires ``draft`` (retry a failed
    onboarding via ``rollback`` → ``draft`` → ``activate``). On any error the indication is left
    ``failed`` (never half-live) and the error re-raised.

    NOTE: promoting approved config_drafts to their live tables is the B-group (AI-seeding) half of
    activation; this function owns the enable + state-machine half so the flow is usable now and the
    wizard's draft-promotion wraps it."""
    frm = current_status(db, key)
    if frm != "draft":
        raise InvalidTransition(f"activate requires 'draft', got {frm!r}")
    try:
        transition(db, key, "activating")
        vals: dict = {"enabled": True}
        if ct_gov_query is not None:
            vals["ct_gov_query"] = ct_gov_query
        db.execute(update(TherapyArea).where(TherapyArea.key == key).values(**vals))
        transition(db, key, "backfilling")
        return "backfilling"
    except Exception:
        db.rollback()
        try:  # best-effort: never leave the indication half-live
            db.execute(update(TherapyArea).where(TherapyArea.key == key)
                       .values(onboarding_status="failed"))
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
        raise
