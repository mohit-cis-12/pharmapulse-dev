"""Fleet-operation coordinator — the §8 mechanism-#2 seam (P0-E1).

The single seam every corpus-wide ("fleet") rewrite calls. It provides:
  - ``PLANE_LOCK``        — one advisory-lock int per fleet membership plane, in a
                            namespace disjoint from the per-key G17 onboarding/delete
                            locks (so a fleet rewrite can never starve or be starved
                            by a per-indication onboard).
  - ``register_rewrite``  — record a ``corpus_rewrite_runs`` row (the registry the
                            coordinator serializes on).
  - ``acquire_planes``    — a context manager that takes the advisory lock for EVERY
                            plane a run writes, in a fixed total order (sorted) so two
                            runs can never deadlock; conflicting plane-sets serialize,
                            disjoint ones run concurrently.
  - ``assert_holds_plane``— the guard called at the top of every BULK plane-write
                            function; raises unless THIS connection holds the plane's
                            lock (i.e. unless it runs inside an ``acquire_planes``
                            context for a registered run). Per-article ingest writes
                            are exempt by construction (they are not fleet rewrites).

**Phase 0 ships the seam (schema + lock primitives), importable and usable.** The
maintenance-window orchestrator + admission pacing (windowing/yield discipline)
land in P4-B12′ on top of this. The PROPOSE->PROMOTE->DERIVE plane authority that
makes ``article_feeds`` the sole membership arbiter and ``content_indications[]`` a
pure derived cache is enforced by the bulk-write functions calling
``assert_holds_plane`` (built in P1/P2).

Source of truth: r4-fleet-coordinator.md §2b/§2c / MASTER-SCHEMA.md (corpus_rewrite_runs).
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field

from sqlalchemy import text

# 'FLET' high word — disjoint from G17's per-key lock class, so fleet rewrites and
# per-indication onboard/delete locks live in non-overlapping advisory-lock spaces.
FLEET_LOCK_CLASS = 0x464C4554

# One (classid, objid) advisory-lock pair per fleet plane. The coordinator
# serializes any two runs whose plane-sets intersect; disjoint sets run in parallel.
PLANE_LOCK: dict[str, tuple[int, int]] = {
    "plane1_array":    (FLEET_LOCK_CLASS, 1),   # content_indications[] (DERIVED cache)
    "plane2_feeds":    (FLEET_LOCK_CLASS, 2),   # article_feeds membership (AUTHORITATIVE)
    "plane3_trials":   (FLEET_LOCK_CLASS, 3),   # trial_indications
    "embedding_space": (FLEET_LOCK_CLASS, 4),   # article_embeddings model space
    "kg_edges":        (FLEET_LOCK_CLASS, 5),   # graph edges
    "registry_bridge": (FLEET_LOCK_CLASS, 6),   # therapy_areas.ontology_term_id
}


@dataclass
class RewriteRun:
    """A lightweight handle to a ``corpus_rewrite_runs`` row (no ORM model required
    in Phase 0). ``planes`` drives which advisory locks ``acquire_planes`` takes."""

    kind: str
    planes: list[str]
    scope_keys: list[str] | None = None
    id: str | None = None
    requested_by: str | None = None
    _extra: dict = field(default_factory=dict)


def _validate_planes(planes) -> list[str]:
    unknown = [p for p in planes if p not in PLANE_LOCK]
    if unknown:
        raise ValueError(f"unknown fleet plane(s): {unknown}; valid: {sorted(PLANE_LOCK)}")
    if not planes:
        raise ValueError("a fleet rewrite must declare at least one plane")
    return list(planes)


def register_rewrite(db, kind: str, planes, *, scope_keys=None, requested_by=None) -> RewriteRun:
    """Insert a ``corpus_rewrite_runs`` row in state 'queued' and return its handle.
    ``lock_key`` is recorded as the lowest plane lock int (the run actually holds the
    full set via ``acquire_planes``)."""
    planes = _validate_planes(planes)
    lock_key = min(PLANE_LOCK[p][1] for p in planes)
    rid = db.execute(
        text(
            "INSERT INTO corpus_rewrite_runs (kind, planes, scope_keys, lock_key, requested_by, state) "
            "VALUES (:kind, :planes, :scope, :lk, :rb, 'queued') RETURNING id"
        ),
        {"kind": kind, "planes": planes, "scope": scope_keys, "lk": lock_key, "rb": requested_by},
    ).scalar()
    db.commit()
    return RewriteRun(kind=kind, planes=planes, scope_keys=scope_keys, id=str(rid), requested_by=requested_by)


@contextmanager
def acquire_planes(db, run):
    """Acquire the advisory lock for EVERY plane ``run`` writes, in a fixed total
    order (sorted by lock int) so two runs can never deadlock. Blocks until all are
    free, so a conflicting run waits rather than corrupting. Marks the run 'running'
    on entry and releases the locks (in reverse order) on exit.

    ``run`` may be a :class:`RewriteRun` handle or any object exposing ``.planes``
    (and optionally ``.id``).

    Connection discipline (important): PostgreSQL session advisory locks live on ONE
    backend connection, so this pins the Session's connection for the whole context
    and does NOT commit inside it — a commit can return the connection to the pool
    and silently drop the locks. Every guarded plane-write in the body therefore runs
    on this same connection (the same ``pg_backend_pid()`` :func:`assert_holds_plane`
    checks). The caller commits its writes after the context exits; the run is left
    'running' here (the caller marks it 'done'/'failed'). The maintenance-window
    orchestrator + batched-commit lock-continuity land in P4-B12′."""
    planes = _validate_planes(getattr(run, "planes", run))
    locks = sorted(PLANE_LOCK[p] for p in planes)   # fixed order => no deadlock
    conn = db.connection()                          # pin one backend for locks + guarded writes
    for hi, lo in locks:
        conn.execute(text("SELECT pg_advisory_lock(:hi, :lo)"), {"hi": hi, "lo": lo})
    rid = getattr(run, "id", None)
    if rid is not None:
        conn.execute(
            text("UPDATE corpus_rewrite_runs SET state='running', started_at=now() WHERE id=:id"),
            {"id": rid},
        )
    try:
        yield run
    finally:
        for hi, lo in reversed(locks):
            conn.execute(text("SELECT pg_advisory_unlock(:hi, :lo)"), {"hi": hi, "lo": lo})


def assert_holds_plane(db, plane: str) -> None:
    """Guard at the top of EVERY bulk plane-write function (the link-union sweep,
    ``run_retag`` PROMOTE, the reconciler repair, merge-reconcile, the trial-graph
    batch). Raises unless THIS connection holds ``plane``'s advisory lock — i.e.
    unless it runs inside an ``acquire_planes`` context for a registered run. A
    single-row ingest write is NOT a fleet plane write and does not call this."""
    if plane not in PLANE_LOCK:
        raise ValueError(f"unknown fleet plane: {plane}")
    hi, lo = PLANE_LOCK[plane]
    held = db.execute(
        text(
            "SELECT count(*) FROM pg_locks WHERE locktype='advisory' "
            "AND classid=:hi AND objid=:lo AND pid=pg_backend_pid()"
        ),
        {"hi": hi, "lo": lo},
    ).scalar()
    if not held:
        raise RuntimeError(f"plane {plane} written outside a coordinator run (K3.01 guard)")
