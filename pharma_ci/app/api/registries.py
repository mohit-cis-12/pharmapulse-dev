"""Multi-registry coverage API (slice 4.1 — D11 P075-S001 MVP).

* GET  /trials/{nct}/registries — the secondary-registry records (CTIS / ICTRP)
  cross-ref-linked to one canonical CT.gov trial, each with a public deep link.
* GET  /registries/summary      — per-registry totals + linked counts + last sync.
* POST /registries/sync         — run the CTIS + ICTRP sync now (admin).

Registry-only records (``linked=False``) are intentionally absent from the trial
page: the MVP surfaces a registry entry against an NCT only on an explicit
cross-ref, never by similarity, so nothing here can inflate a landscape count.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_admin, require_section
from app.models.registry_refs import TrialRegistryRef
from app.models.user import User

router = APIRouter(tags=["registries"], dependencies=[Depends(require_section("intelligence"))])

# Public deep-link templates per registry. ``{id}`` is the registry's own id.
_PUBLIC_URL = {
    "ctis": "https://euclinicaltrials.eu/ctis-public/view/{id}",
    "ictrp": "https://trialsearch.who.int/Trial2.aspx?TrialID={id}",
}


def _public_url(registry: str, registry_id: str) -> str | None:
    tmpl = _PUBLIC_URL.get(registry)
    return tmpl.format(id=registry_id) if tmpl and registry_id else None


class RegistryRefOut(BaseModel):
    registry: str
    registry_id: str
    title: str | None = None
    status: str | None = None
    sponsor: str | None = None
    url: str | None = None
    fetched_at: str | None = None


class RegistryCounts(BaseModel):
    total: int
    linked: int


class RegistrySummaryOut(BaseModel):
    by_registry: dict[str, RegistryCounts]
    last_sync: str | None = None


@router.get("/trials/{nct}/registries", response_model=list[RegistryRefOut])
def trial_registries(
    nct: str,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[RegistryRefOut]:
    """Secondary-registry records cross-ref-linked to one CT.gov trial.

    Returns ``[]`` for an NCT with no linked registry records (and for unknown
    NCTs — this is a coverage panel, not a trial-existence check).
    """
    nct = nct.upper()
    rows = db.execute(
        select(TrialRegistryRef)
        .where(TrialRegistryRef.nct_id == nct, TrialRegistryRef.linked.is_(True))
        .order_by(TrialRegistryRef.registry.asc(), TrialRegistryRef.registry_id.asc())
    ).scalars().all()
    return [
        RegistryRefOut(
            registry=r.registry,
            registry_id=r.registry_id,
            title=r.title,
            status=r.status,
            sponsor=r.sponsor,
            url=_public_url(r.registry, r.registry_id),
            fetched_at=r.fetched_at.isoformat() if r.fetched_at else None,
        )
        for r in rows
    ]


@router.get("/registries/summary", response_model=RegistrySummaryOut)
def registries_summary(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> RegistrySummaryOut:
    """Per-registry totals + linked counts + the most recent fetch timestamp."""
    rows = db.execute(
        select(
            TrialRegistryRef.registry,
            func.count().label("total"),
            func.count().filter(TrialRegistryRef.linked.is_(True)).label("linked"),
        ).group_by(TrialRegistryRef.registry)
    ).all()
    by_registry = {
        registry: RegistryCounts(total=int(total), linked=int(linked))
        for registry, total, linked in rows
    }
    # Always surface the two MVP registries, even before their first sync.
    for registry in ("ctis", "ictrp"):
        by_registry.setdefault(registry, RegistryCounts(total=0, linked=0))

    last_sync = db.execute(select(func.max(TrialRegistryRef.fetched_at))).scalar_one_or_none()
    return RegistrySummaryOut(
        by_registry=by_registry,
        last_sync=last_sync.isoformat() if last_sync else None,
    )


@router.post("/registries/sync")
def registries_sync(
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Run the EU CTIS + WHO ICTRP sync now (admin).

    Same code path as the weekly beat task. The adapters degrade to ``[]`` on
    any network/shape failure, so a registry being unreachable is a partial
    sync (per-adapter ``ok=False`` in the result), never a 500.
    """
    from workers.registry_tasks import run_registry_sync  # late: avoid celery import at startup

    return run_registry_sync(db)
