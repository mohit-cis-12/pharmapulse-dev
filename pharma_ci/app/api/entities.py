"""Entities API — competitor / asset intelligence pages.

Aggregates the normalized entities written by ``app.entities`` (companies,
products, molecules, regulators on ``article_entities.normalized_value``) into:

* ``GET /entities``                       — ranked list of entities of a type.
* ``GET /entities/{type}/{name}``         — one entity: recent news, the
  event-type / indication breakdown, known aliases.

Read-only; any signed-in user. This is the "all news on Madrigal / resmetirom"
view the architecture spec calls an Entity page.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import func, or_, select, update

from app import membership
from sqlalchemy.orm import Session

from app.background_intel import find_matching_company
from app.database import get_db
from app.dependencies import get_current_user, require_admin, require_section
from app.entitlements import ALL, get_visible_indications, scope_trials
from app.entity_intel import intel_context, intel_for_entity
from app.llm import run_template
from app.models.article import Article, ArticleEntity, EntityType
from app.models.enrichment import ArticleAIAnalysis, Priority
from app.models.intelligence import Catalyst, LandscapeTrial, Signal, TrialStatusHistory
from app.models.source import Source
from app.models.user import AliasEntityType, EntityAlias
from app.scope_gateway import scope_clause
from app.sponsor_class import is_noncommercial
from app.schemas.entity import (
    EntityArticleItem,
    EntityDetail,
    EntityIntelItem,
    EntityListItem,
    EntityStat,
)

router = APIRouter(
    prefix="/entities", tags=["entities"], dependencies=[Depends(require_section("competitors")), Depends(get_current_user)]
)

_STATS_SAMPLE = 500  # cap rows pulled for the breakdown/recent list


def _parse_type(value: str) -> EntityType:
    try:
        return EntityType(value)
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown entity type: {value!r} (use company/product/molecule/regulator).",
        )


# Article EntityType → the alias-table type used to record a merge.
_ALIAS_TYPE_FOR: dict[EntityType, AliasEntityType] = {
    EntityType.company: AliasEntityType.company,
    EntityType.product: AliasEntityType.product,
    EntityType.molecule: AliasEntityType.molecule,
}


class MergeRequest(BaseModel):
    from_value: str
    into_value: str


@router.post("/{entity_type}/merge")
def merge_entities(
    entity_type: str,
    payload: MergeRequest,
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Merge one entity variant into another (Plan.txt A6, admin).

    Unifies fragmented names ("Madrigal" vs "Madrigal Pharmaceuticals, Inc."):
    records ``from_value`` as an alias of ``into_value`` (so future enrichment
    normalizes it) AND re-points every existing ``article_entities`` row, so the
    two collapse into one entity across counts, feeds and synthesis immediately.
    """
    et = _parse_type(entity_type)
    src = payload.from_value.strip()
    dst = payload.into_value.strip()
    if not src or not dst:
        raise HTTPException(status_code=422, detail="from_value and into_value are required.")
    if src.lower() == dst.lower():
        raise HTTPException(status_code=422, detail="Cannot merge an entity into itself.")

    alias_created = False
    alias_type = _ALIAS_TYPE_FOR.get(et)
    if alias_type is not None:
        existing = db.execute(
            select(EntityAlias).where(
                EntityAlias.alias == src, EntityAlias.entity_type == alias_type
            )
        ).scalar_one_or_none()
        if existing is None:
            db.add(EntityAlias(alias=src, canonical_name=dst, entity_type=alias_type))
            alias_created = True
        else:
            existing.canonical_name = dst  # re-point an existing alias

    res = db.execute(
        update(ArticleEntity)
        .where(ArticleEntity.entity_type == et, ArticleEntity.normalized_value == src)
        .values(normalized_value=dst)
    )
    db.commit()
    from app.audit import record
    record(db, _admin, "entity.merge", target=f"{src} -> {dst}", detail=f"{res.rowcount or 0} article links")
    return {
        "from": src,
        "into": dst,
        "entity_type": et.value,
        "merged_articles": res.rowcount or 0,
        "alias_created": alias_created,
    }


def _to_item(
    art: Article, an: ArticleAIAnalysis | None, source_name: str | None, visible,
    content_keys=None,
) -> EntityArticleItem:
    # About-ness (B4-pre2): the article's CONTENT membership (is_content) when classified, falling
    # back to the feed-stamped indications only when NULL. Behavior-neutral pre-expansion.
    if content_keys is not None and an is not None and an.content_indications is not None:
        raw_inds = content_keys
    elif an:
        raw_inds = (an.content_indications if an.content_indications is not None else an.indications) or []
    else:
        raw_inds = []
    return EntityArticleItem(
        id=str(art.id),
        title=art.title,
        url=art.url,
        # Prefer the article's own outlet (true provenance) over the monitored
        # source that surfaced it — a link-out is attributed to its real domain.
        source_name=art.publisher or source_name,
        published_at=art.published_at,
        created_at=art.created_at,
        priority=(an.priority.value if (an and isinstance(an.priority, Priority)) else None),
        event_type=(an.event_type if an else None),
        # Value-scoped: drop a co-occurring unentitled indication (mechanism #1).
        indications=[i for i in raw_inds if visible is ALL or i in visible],
        summary=(an.summary if an else None),
    )


# Obvious non-entities that pollute every entity surface (the prior director
# review flagged "Colorado" as a tracked company, "Placebo" as an asset). These
# are hidden by default; the UI exposes a "Show unreviewed" toggle.
JUNK_ENTITY_NAMES = frozenset({
    'placebo', 'n/a', 'na', 'none', 'unknown', 'standard of care', 'soc',
    'prep', 'tbd', 'various', 'other', 'control', 'comparator', 'sham',
})
US_STATES = frozenset({
    'alabama', 'alaska', 'arizona', 'arkansas', 'california', 'colorado',
    'connecticut', 'delaware', 'florida', 'georgia', 'hawaii', 'idaho',
    'illinois', 'indiana', 'iowa', 'kansas', 'kentucky', 'louisiana', 'maine',
    'maryland', 'massachusetts', 'michigan', 'minnesota', 'mississippi',
    'missouri', 'montana', 'nebraska', 'nevada', 'new hampshire', 'new jersey',
    'new mexico', 'new york', 'north carolina', 'north dakota', 'ohio',
    'oklahoma', 'oregon', 'pennsylvania', 'rhode island', 'south carolina',
    'south dakota', 'tennessee', 'texas', 'utah', 'vermont', 'virginia',
    'washington', 'west virginia', 'wisconsin', 'wyoming',
})


def is_junk_entity(name: str | None, et: EntityType) -> bool:
    """An obvious non-entity that should not surface as a tracked competitor/asset."""
    n = (name or '').strip().lower()
    if not n or n in JUNK_ENTITY_NAMES:
        return True
    if et == EntityType.company and n in US_STATES:
        return True
    return False


@router.get("", response_model=list[EntityListItem])
def list_entities(
    response: Response,
    type: str = Query(default="company"),
    q: str | None = Query(default=None, description="Case-insensitive name filter"),
    limit: int = Query(default=60, ge=1, le=200),
    include_noncommercial: bool = Query(
        default=False,
        description="Include academic / government / financial orgs in the company list",
    ),
    include_unreviewed: bool = Query(
        default=False,
        description="Include obvious junk entities (US states, 'placebo', 'N/A'). "
                    "Hidden by default; the count is returned in X-Unreviewed-Count.",
    ),
    db: Session = Depends(get_db),
) -> list[EntityListItem]:
    """Entities of a type, ranked by how many articles mention them.

    For ``company`` the academic / government / hospital / financial sponsors
    (NIH institutes, NHS trusts, universities, banks/conference hosts) are hidden
    by default — they pollute the competitor view. ``include_noncommercial=true``
    shows the unfiltered list. Obvious junk entities (US states as "companies",
    "placebo"/"N/A" as assets) are also hidden unless ``include_unreviewed=true``;
    how many were hidden is reported in the ``X-Unreviewed-Count`` header.
    Filtering happens in Python (regex), so we over-fetch then truncate.
    """
    et = _parse_type(type)
    filter_noncommercial = et == EntityType.company and not include_noncommercial
    filter_junk = not include_unreviewed
    over_fetch = filter_noncommercial or filter_junk
    conds = [ArticleEntity.entity_type == et, ArticleEntity.normalized_value.isnot(None)]
    if q:
        conds.append(ArticleEntity.normalized_value.ilike(f"%{q}%"))

    cnt = func.count(func.distinct(ArticleEntity.article_id))
    stmt = (
        select(ArticleEntity.normalized_value, cnt, func.max(Article.created_at))
        .join(Article, Article.id == ArticleEntity.article_id)
        .where(*conds)
        .group_by(ArticleEntity.normalized_value)
        .order_by(cnt.desc())
        .limit(min(limit * 4, 200) if over_fetch else limit)
    )
    rows = db.execute(stmt).all()
    items = [
        EntityListItem(entity_type=et.value, name=r[0], article_count=r[1], last_seen=r[2])
        for r in rows
    ]
    if filter_noncommercial:
        items = [it for it in items if not is_noncommercial(it.name)]
    unreviewed = 0
    if filter_junk:
        kept = [it for it in items if not is_junk_entity(it.name, et)]
        unreviewed = len(items) - len(kept)
        items = kept
    response.headers["X-Unreviewed-Count"] = str(unreviewed)
    response.headers["Access-Control-Expose-Headers"] = "X-Unreviewed-Count"
    return items[:limit]


# NOTE: declared BEFORE entity_detail — that route's greedy ``{entity_value:path}``
# would otherwise swallow the trailing ``/synthesis`` and shadow this one.
@router.get("/{entity_type}/{entity_value:path}/synthesis")
def entity_synthesis(
    entity_type: str,
    entity_value: str,
    days: int = Query(default=30, ge=1, le=365),
    my_assets: str | None = Query(
        default=None, description="Comma-separated 'my assets' to frame implications against"
    ),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Grounded "So What?" brief for one entity (step A2).

    Convenience GET mirroring ``POST /synthesis`` with ``scope_type=entity``, so
    entity pages can render the brief without composing a request body. When no
    ``my_assets`` are passed, the caller's saved "My Assets" list is used (A5).
    Tenant-scoped (K5.01): generated only from entitled coverage.
    """
    from app.api.watchlist import get_user_assets
    from app.synthesis import synthesize

    et = _parse_type(entity_type)
    assets = [a.strip() for a in (my_assets or "").split(",") if a.strip()]
    if not assets:
        assets = get_user_assets(db, user.id)
    return synthesize(
        db,
        scope_type="entity",
        scope_value=entity_value.strip(),
        entity_type=et.value,
        days=days,
        my_assets=assets,
        visible=visible,
    )


# NOTE: also before entity_detail — see the synthesis route note above.
@router.get("/{entity_type}/{entity_value:path}/latest-signal")
def entity_latest_signal(
    entity_type: str,
    entity_value: str,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """Latest change-signal for an entity (Plan.txt F84) — drives battlecard refresh."""
    et = _parse_type(entity_type)
    name = entity_value.strip()
    rows = list(
        db.execute(
            select(Signal)
            .where(Signal.entity_value == name)
            .order_by(Signal.detected_at.desc())
            .limit(1)
        ).scalars()
    )
    count = db.execute(
        select(func.count()).select_from(Signal).where(Signal.entity_value == name)
    ).scalar_one()
    latest = rows[0] if rows else None
    return {
        "entity_type": et.value,
        "name": name,
        "signal_count": int(count),
        "latest_signal_at": latest.detected_at.isoformat() if latest and latest.detected_at else None,
        "latest_title": latest.title if latest else None,
        "latest_type": latest.signal_type if latest else None,
    }


@router.get("/{entity_type}/{entity_value:path}/asset-profile")
def asset_profile(
    entity_type: str,
    entity_value: str,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Asset/molecule profile (Plan.txt A7): trials + catalysts + competitive set.

    Joins the Tier-2 landscape (ClinicalTrials.gov spine) and catalyst calendar
    for one asset, so a molecule/product page shows where it is in development,
    what's coming, and which same-mechanism rivals it competes with.

    Tenant-scoped (mechanism #1): the asset's trials and the same-MoA competitive
    set are filtered to the caller's entitled indications (scope_trials). No-op for ALL."""
    et = _parse_type(entity_type)
    name = entity_value.strip()
    like = f"%{name}%"

    trials = list(
        db.execute(
            scope_trials(
                select(LandscapeTrial)
                .where(or_(LandscapeTrial.asset_norm.ilike(like), LandscapeTrial.asset.ilike(like))),
                visible,
            )
            .order_by(
                LandscapeTrial.phase_rank.desc().nullslast(),
                LandscapeTrial.primary_completion_date.asc().nullslast(),
            )
            .limit(40)
        ).scalars()
    )
    moa = next((t.moa_class for t in trials if t.moa_class), None)
    sponsors = sorted({t.sponsor_norm for t in trials if t.sponsor_norm})

    competitive_set: list[dict] = []
    if moa:
        rows = db.execute(
            scope_trials(
                select(
                    LandscapeTrial.asset,
                    func.max(LandscapeTrial.phase_rank),
                    func.max(LandscapeTrial.sponsor_norm),
                )
                .where(LandscapeTrial.moa_class == moa, LandscapeTrial.asset.isnot(None)),
                visible,
            )
            .group_by(LandscapeTrial.asset)
            .order_by(func.max(LandscapeTrial.phase_rank).desc().nullslast())
        ).all()
        for asset_name, prank, spon in rows:
            if asset_name and name.lower() not in asset_name.lower():
                competitive_set.append(
                    {"asset": asset_name, "phase_rank": prank, "sponsor": spon}
                )
        competitive_set = competitive_set[:15]

    catalysts = list(
        db.execute(
            select(Catalyst)
            .where(Catalyst.asset.ilike(like), Catalyst.event_date >= date.today())
            .order_by(Catalyst.event_date.asc())
            .limit(20)
        ).scalars()
    )

    # Status-history timeline per trial (A10).
    nct_ids = [t.nct_id for t in trials if t.nct_id]
    history: dict[str, list[dict]] = {}
    if nct_ids:
        for h in db.execute(
            select(TrialStatusHistory)
            .where(TrialStatusHistory.nct_id.in_(nct_ids))
            .order_by(TrialStatusHistory.recorded_at.asc())
        ).scalars():
            history.setdefault(h.nct_id, []).append(
                {"status": h.status, "recorded_at": h.recorded_at.isoformat() if h.recorded_at else None}
            )

    return {
        "asset": name,
        "entity_type": et.value,
        "moa_class": moa,
        "developers": sponsors,
        "trial_count": len(trials),
        "trials": [
            {
                "nct_id": t.nct_id,
                "phase": t.phase,
                "phase_rank": t.phase_rank,
                "status": t.status,
                "sponsor": t.sponsor_norm or t.sponsor_raw,
                "indication": t.indication,
                "primary_completion_date": (
                    t.primary_completion_date.isoformat() if t.primary_completion_date else None
                ),
                "url": t.url,
                "status_history": history.get(t.nct_id, []),
            }
            for t in trials
        ],
        "catalysts": [
            {
                "event_date": c.event_date.isoformat() if c.event_date else None,
                "date_precision": c.date_precision,
                "catalyst_type": c.catalyst_type,
                "title": c.title,
                "url": c.url,
            }
            for c in catalysts
        ],
        "competitive_set": competitive_set,
    }


@router.get("/{entity_type}/{entity_value:path}", response_model=EntityDetail)
def entity_detail(
    entity_type: str,
    entity_value: str,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> EntityDetail:
    """One entity: recent news + event-type/indication breakdown + aliases.

    Tenant-scoped (mechanism #1): the recent-coverage rows, the total article count
    and the by-indication breakdown are filtered to the caller's entitlement (the
    article's analysis content_indications ∩ visible). No-op for ALL."""
    et = _parse_type(entity_type)
    name = entity_value.strip()
    base = [ArticleEntity.entity_type == et, ArticleEntity.normalized_value == name]
    art_clause = scope_clause("ArticleAIAnalysis", visible)

    total_stmt = select(func.count(func.distinct(ArticleEntity.article_id))).where(*base)
    if art_clause is not None:
        total_stmt = total_stmt.join(
            ArticleAIAnalysis, ArticleAIAnalysis.article_id == ArticleEntity.article_id
        ).where(art_clause)
    total = db.execute(total_stmt).scalar_one()

    aliases = sorted(
        {
            a
            for a in db.execute(
                select(EntityAlias.alias).where(EntityAlias.canonical_name == name)
            ).scalars().all()
            if a
        }
    )

    rows: list = []
    if total:
        art_ids = select(ArticleEntity.article_id).where(*base).distinct().subquery()
        rows_where = [Article.id.in_(select(art_ids.c.article_id))]
        if art_clause is not None:
            rows_where.append(art_clause)
        rows = db.execute(
            select(Article, ArticleAIAnalysis, Source.name)
            .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id, isouter=True)
            .join(Source, Source.id == Article.source_id, isouter=True)
            .where(*rows_where)
            .order_by(Article.created_at.desc())
            .limit(_STATS_SAMPLE)
        ).all()

    ev: Counter = Counter()
    ind: Counter = Counter()
    # About-ness (B4-pre2): batch the CONTENT membership (is_content) for all sampled articles, so
    # the indication tally counts what each article is ABOUT, not the surfacing feeds it landed in.
    _content_by_id = membership.content_feed_keys_bulk(db, [a.id for a, _an, _src in rows])
    for _art, an, _src in rows:
        if an and an.event_type:
            ev[an.event_type] += 1
        if an:
            # Content membership when classified; fall back to the feed-stamped value only when
            # NULL. An empty list means "off-topic" -> counts toward nothing. Value-scoped.
            if an.content_indications is not None:
                eff = _content_by_id.get(str(_art.id), [])
            else:
                eff = an.indications
            for i in (eff or []):
                if visible is ALL or i in visible:
                    ind[i] += 1

    intel_rows = intel_for_entity(db, et.value, name)

    return EntityDetail(
        entity_type=et.value,
        name=name,
        article_count=total,
        last_seen=(rows[0][0].created_at if rows else None),
        aliases=aliases,
        by_event_type=[EntityStat(label=k, count=v) for k, v in ev.most_common()],
        by_indication=[EntityStat(label=k, count=v) for k, v in ind.most_common()],
        recent_articles=[
            _to_item(a, an, src, visible, _content_by_id.get(str(a.id), []))
            for (a, an, src) in rows[:25]
        ],
        intel=[
            EntityIntelItem(
                id=str(r.id),
                fact=r.fact,
                category=r.category,
                source_label=r.source_label,
                created_at=r.created_at,
            )
            for r in intel_rows
        ],
    )


_BATTLECARD_SYSTEM = """You are a pharmaceutical competitive-intelligence analyst writing a \
concise COMPETITOR BATTLECARD for internal use.

Use ONLY the provided context (recent coverage + any company background). Never \
invent facts. If the context lacks something, omit that section.

GROUNDING — attribute correctly (NON-NEGOTIABLE):
- The SUBJECT of this battlecard is the ENTITY named at the top of the context.
  The coverage was retrieved because it mentions the SUBJECT, but much of it also
  discusses RIVAL companies — those rivals are listed explicitly in the context.
- Pipeline & Key Assets must list ONLY the SUBJECT's OWN products, molecules and
  trials. NEVER list a rival's asset, molecule or trial (e.g. a competitor's
  named Phase 3 study) as if it belonged to the SUBJECT.
- Do NOT name any RIVAL's specific molecule, drug or trial ANYWHERE in the card —
  not in Pipeline, not in Competitive Positioning, not in Watch-outs. Refer to
  rivals only by company name or in general terms ("a competing FGF21 programme").
- If you are not certain an asset belongs to the SUBJECT, leave it out.

Output scannable Markdown with these sections (drop any with no content):
## Snapshot
## Pipeline & Key Assets
## Recent Developments
## Strengths
## Watch-outs & Risks
## Competitive Positioning

Be specific and data-dense: drug/molecule names, mechanisms, trial names and \
phases, dates, endpoints, deal terms. Use bullet points. No preamble or sign-off."""


def _ai_company_names(value) -> list[str]:
    """Company names from ArticleAIAnalysis.companies (list of {name,..} or str)."""
    out: list[str] = []
    for c in value or []:
        n = c.get("name") if isinstance(c, dict) else c
        if isinstance(n, str) and n.strip():
            out.append(n.strip())
    return out


def _ai_asset_names(an: ArticleAIAnalysis | None) -> list[str]:
    """Drug/molecule/affected-asset names from one article's enrichment."""
    if an is None:
        return []
    out: list[str] = []
    for field in (an.molecules, an.products, an.affected_assets):
        for x in field or []:
            if isinstance(x, str) and x.strip():
                out.append(x.strip())
    return out


def _scrub_rival_assets(markdown: str, rival_assets: set[str]) -> str:
    """Deterministic grounding net (A4): drop any line naming a rival asset.

    The prompt already forbids attributing a rival's molecule/trial to the
    subject; this is the belt-and-suspenders guarantee. ``rival_assets`` are
    co-occurring drug/molecule/trial names confirmed NOT to be the subject's
    (absent from its closed-corpus profile), so removing lines that name them
    cannot strip the subject's own pipeline.
    """
    if not rival_assets or not markdown:
        return markdown
    patterns = [
        re.compile(rf"(?<!\w){re.escape(a)}(?!\w)", re.IGNORECASE)
        for a in rival_assets
        if len(a) >= 4
    ]
    if not patterns:
        return markdown
    kept = [
        line for line in markdown.splitlines()
        if not any(p.search(line) for p in patterns)
    ]
    return "\n".join(kept)


@router.post("/{entity_type}/{entity_value:path}/battlecard")
def battlecard(
    entity_type: str,
    entity_value: str,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> dict:
    """Generate a competitor battlecard (Markdown) from this entity's coverage.

    Tenant-scoped (mechanism #1): the coverage feeding the card is restricted to the
    caller's entitled indications (the article's analysis content_indications ∩ visible).
    Rival-company grounding is over company entities (not gateway-scoped). No-op for ALL."""
    et = _parse_type(entity_type)
    name = entity_value.strip()
    base = [ArticleEntity.entity_type == et, ArticleEntity.normalized_value == name]
    art_ids = select(ArticleEntity.article_id).where(*base).distinct().subquery()
    rows_where = [Article.id.in_(select(art_ids.c.article_id))]
    art_clause = scope_clause("ArticleAIAnalysis", visible)
    if art_clause is not None:
        rows_where.append(art_clause)
    rows = db.execute(
        select(Article, ArticleAIAnalysis)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id, isouter=True)
        .where(*rows_where)
        .order_by(Article.created_at.desc())
        .limit(25)
    ).all()

    lines = [
        f"SUBJECT (this battlecard is ONLY about this entity): {name} ({et.value})",
        "",
    ]
    rival_assets: set[str] = set()
    if et == EntityType.company:
        match = find_matching_company(name)
        profile_text = (match[1] or "").lower() if match else ""
        if match:
            lines += ["COMPANY BACKGROUND (closed corpus):", match[1][:4000], ""]

        # Grounding (Plan.txt B4/A4): the subject's coverage co-mentions rivals;
        # name them explicitly so the model never attributes a rival's asset to
        # the subject. Other companies tagged in these same articles = rivals.
        subj_aliases = {name.lower()} | {
            a.lower()
            for a in db.execute(
                select(EntityAlias.alias).where(EntityAlias.canonical_name == name)
            ).scalars()
            if a
        }
        rival_rows = db.execute(
            select(ArticleEntity.normalized_value, func.count())
            .where(
                ArticleEntity.article_id.in_(select(art_ids.c.article_id)),
                ArticleEntity.entity_type == EntityType.company,
                ArticleEntity.normalized_value.isnot(None),
            )
            .group_by(ArticleEntity.normalized_value)
            .order_by(func.count().desc())
        ).all()
        rivals = [v for (v, _c) in rival_rows if v and v.lower() not in subj_aliases][:12]
        if rivals:
            lines += [
                "RIVAL COMPANIES also mentioned in this coverage — they are NOT "
                f"{name}. Do NOT list their drugs/molecules/trials as {name}'s, and "
                "do not name any of their specific assets anywhere in the card:",
                ", ".join(rivals),
                "",
            ]

        # Build the rival-asset denylist for the deterministic post-scrub. The
        # coverage was retrieved because it mentions the subject, but much of it
        # is *about* rivals (entity extraction is often too sparse to catch this,
        # so we lean on the per-article enrichment we already fetched).
        #
        # An asset is the SUBJECT's own if it appears in an article whose
        # enrichment names the subject as a company; an asset that only ever
        # co-occurs with OTHER companies is a rival asset and gets scrubbed. The
        # closed-corpus profile (when present) is a second "is the subject's"
        # guard, so a real pipeline asset is never stripped.
        subject_owned: set[str] = set()
        rival_candidates: set[str] = set()
        for _art, an in rows:
            comps_joined = " | ".join(_ai_company_names(an.companies if an else None)).lower()
            subj_here = any(a in comps_joined for a in subj_aliases)
            for asset in _ai_asset_names(an):
                (subject_owned if subj_here else rival_candidates).add(asset.lower())
        for a in rival_candidates:
            if (
                len(a) >= 4
                and a not in subject_owned
                and a not in subj_aliases
                and (not profile_text or a not in profile_text)
            ):
                rival_assets.add(a)
    # Feed accumulated intel from past client alerts back into generation.
    intel = intel_context(db, [name])
    if intel:
        lines += [intel, ""]
    lines.append("RECENT COVERAGE:")
    for art, an in rows:
        when = art.created_at.date().isoformat() if art.created_at else ""
        ev = (an.event_type if an else "") or ""
        summ = ((an.summary if an else "") or "")[:300]
        lines.append(f"- [{when}] ({ev}) {art.title}\n  {summ}")
    context = "\n".join(lines)[:16000]

    result = run_template(_BATTLECARD_SYSTEM, context)
    markdown = _scrub_rival_assets(result["content"], rival_assets)
    return {
        "name": name,
        "entity_type": et.value,
        "markdown": markdown,
        "model": result["model"],
        "article_count": len(rows),
    }
