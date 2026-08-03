"""Final-Alert Debrief API.

Paste a finished, client-shared alert; the system extracts durable background
intel for every company/asset and proposes it for review. On approval the
facts are saved as per-entity :class:`EntityIntel`, which surfaces on the
entity pages and is fed back into future generation.

  POST /debrief/analyze  — extract a proposal (nothing saved)
  POST /debrief/save     — persist the approved (edited) items
  GET  /debrief/recent   — recently saved intel (audit / confirmation)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import entity_intel
from app.database import get_db
from app.dependencies import get_current_user, require_permission, require_section
from app.models.entity_intel import EntityIntel
from app.models.user import User

# Alert Debrief is a Summarize-hub view (src/debrief/DebriefPanel.tsx, rendered only from
# App.tsx's Analysis Hub), so it belongs behind view.summarize alongside /generate.
router = APIRouter(
    prefix="/debrief",
    tags=["debrief"],
    dependencies=[Depends(require_section("summarize"))],
)


# --------------------------------------------------------------------------
# Schemas
# --------------------------------------------------------------------------
class AnalyzeBody(BaseModel):
    text: str = Field(..., description="The finished, client-shared alert text.")


class FactItem(BaseModel):
    fact: str
    category: str = "other"


class EntityProposal(BaseModel):
    entity_type: str
    entity_value: str  # canonical
    name: str = ""  # as written in the alert
    facts: list[FactItem] = []


class AnalyzeResult(BaseModel):
    entities: list[EntityProposal]
    entity_count: int
    fact_count: int


class SaveBody(BaseModel):
    items: list[EntityProposal]
    source_label: str | None = None


class SaveResult(BaseModel):
    saved: int


class IntelRow(BaseModel):
    id: str
    entity_type: str
    entity_value: str
    fact: str
    category: str | None = None
    source_label: str | None = None
    created_at: str


# --------------------------------------------------------------------------
# Endpoints
# --------------------------------------------------------------------------
@router.post("/analyze", response_model=AnalyzeResult)
def analyze(
    body: AnalyzeBody,
    db: Session = Depends(get_db),
    _user: User = Depends(require_permission("content.backgrounds")),
) -> AnalyzeResult:
    items = entity_intel.extract_intel(db, body.text)
    proposals = [
        EntityProposal(
            entity_type=it["entity_type"],
            entity_value=it["entity_value"],
            name=it.get("name", ""),
            facts=[FactItem(**f) for f in it["facts"]],
        )
        for it in items
    ]
    return AnalyzeResult(
        entities=proposals,
        entity_count=len(proposals),
        fact_count=sum(len(p.facts) for p in proposals),
    )


@router.post("/save", response_model=SaveResult)
def save(
    body: SaveBody,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("content.backgrounds")),
) -> SaveResult:
    items = [p.model_dump() for p in body.items]
    saved = entity_intel.save_items(
        db, items, source_label=body.source_label, created_by=user.id
    )
    return SaveResult(saved=saved)


@router.get("/recent", response_model=list[IntelRow])
def recent(
    limit: int = 50,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[IntelRow]:
    rows = list(
        db.execute(
            select(EntityIntel)
            .order_by(EntityIntel.created_at.desc())
            .limit(max(1, min(limit, 200)))
        ).scalars()
    )
    return [
        IntelRow(
            id=str(r.id),
            entity_type=r.entity_type,
            entity_value=r.entity_value,
            fact=r.fact,
            category=r.category,
            source_label=r.source_label,
            created_at=r.created_at.isoformat() if r.created_at else "",
        )
        for r in rows
    ]
