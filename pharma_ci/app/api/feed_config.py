"""Per-feed configuration API — recipients, keyword rules, alert criteria.

Feeds are keyed by indication (MASH / AUD / ALD). Every endpoint here is
scoped to one feed.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_permission, require_section
from app.entitlements import require_entitled_feed_path
from app.indications import is_valid_feed
from app.models.article import Article, ArticleStatus
from app.models.feed_config import (
    AlertTopic,
    FeedAlertCriterion,
    FeedAlertFilter,
    FeedCompetitionGroup,
    FeedRecipient,
    KeywordRule,
)
from app.models.feed_filter import FeedFilterConfig
from app.schemas.feed_config import (
    AlertCriteriaSave,
    AlertCriteriaState,
    AlertTopicCreate,
    AlertTopicRead,
    CompetitionGroup,
    CRITERIA_BANDS,
    CriterionCell,
    KeywordRuleInput,
    KeywordRuleRead,
    KeywordRulesBulkSave,
    KeywordRulesList,
    RecipientCreate,
    RecipientRead,
)

# Router-level auth: the write routes here are permission-gated, but the GET
# reads were left open — same forgotten-auth gap as /sources. With the backend on
# a public tunnel and no global auth middleware, that exposed feed config, keyword
# rules, filters, trial-change data and recipient emails to anyone. Every one of
# these is called by the authed frontend (request() sends the bearer), and the
# sibling /trials/{nct} page already requires auth, so gating the whole router is
# correct and non-breaking.
# Every route here is keyed by {feed_key}, so entitlement is enforced ONCE at the router
# rather than per-endpoint -- a route added later is covered automatically. An un-entitled
# feed 404s with the same message as an unknown one (see require_entitled_feed_path).
router = APIRouter(
    prefix="/feeds",
    tags=["feed-config"],
    dependencies=[Depends(require_section("news")), Depends(get_current_user), Depends(require_entitled_feed_path("feed_key"))],
)

VALID_TABS = {"asset", "company", "trial_id"}


def _feed(db: Session, feed_key: str) -> str:
    """Normalise + validate a feed key against the live registry (P1-C1).

    Was a hardcoded ``{MASH,AUD,ALD}`` set; now tracks the registry exactly, so a
    newly-enabled indication's config pages work within the cache window and a
    disabled one's 404 — both with no deploy."""
    key = feed_key.upper()
    if not is_valid_feed(db, key):
        raise HTTPException(status_code=404, detail=f"Unknown feed: {feed_key}")
    return key


# ── Recipients ──────────────────────────────────────────────────────────────


@router.get("/{feed_key}/recipients", response_model=list[RecipientRead])
def list_recipients(feed_key: str, db: Session = Depends(get_db)) -> list[RecipientRead]:
    key = _feed(db, feed_key)
    rows = db.execute(
        select(FeedRecipient)
        .where(FeedRecipient.feed_key == key)
        .order_by(FeedRecipient.created_at.asc())
    ).scalars().all()
    return [RecipientRead.model_validate(r) for r in rows]


@router.post(
    "/{feed_key}/recipients",
    response_model=RecipientRead,
    dependencies=[Depends(require_permission("config.recipients"))],
)
def add_recipient(
    feed_key: str, payload: RecipientCreate, db: Session = Depends(get_db),
) -> RecipientRead:
    key = _feed(db, feed_key)
    email = payload.email.strip().lower()
    if not email or "@" not in email:
        raise HTTPException(status_code=422, detail="A valid email is required")
    exists = db.execute(
        select(FeedRecipient).where(
            FeedRecipient.feed_key == key, FeedRecipient.email == email
        )
    ).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status_code=409, detail="Recipient already added")
    row = FeedRecipient(
        feed_key=key, email=email, role=payload.role, hidden=payload.hidden,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return RecipientRead.model_validate(row)


@router.delete(
    "/{feed_key}/recipients/{recipient_id}",
    dependencies=[Depends(require_permission("config.recipients"))],
)
def delete_recipient(
    feed_key: str, recipient_id: uuid.UUID, db: Session = Depends(get_db),
) -> dict:
    key = _feed(db, feed_key)
    row = db.get(FeedRecipient, recipient_id)
    if row is None or row.feed_key != key:
        raise HTTPException(status_code=404, detail="Recipient not found")
    db.delete(row)
    db.commit()
    return {"deleted": True}


# ── Keyword rules ───────────────────────────────────────────────────────────


@router.get("/{feed_key}/keyword-rules", response_model=KeywordRulesList)
def list_keyword_rules(
    feed_key: str,
    tab: str = Query(default="asset"),
    db: Session = Depends(get_db),
) -> KeywordRulesList:
    key = _feed(db, feed_key)
    if tab not in VALID_TABS:
        raise HTTPException(status_code=422, detail=f"Unknown tab: {tab}")
    rows = db.execute(
        select(KeywordRule)
        .where(KeywordRule.feed_key == key, KeywordRule.tab == tab)
        .order_by(KeywordRule.position.asc())
    ).scalars().all()
    return KeywordRulesList(
        feed_key=key, tab=tab,
        rules=[KeywordRuleRead.model_validate(r) for r in rows],
    )


def _mint_slug(tab: str, terms: dict) -> str:
    """A deterministic, collision-free slug derived from a rule's own TERMS.

    Content-derived, not position-derived. `scripts/seed_keyword_rules._pin_slugs` assigns
    `{tab}-{position}`, which is unstable under exactly the operation an analyst performs most —
    reordering rows — so the same slug moves to a different rule and any per-slug attribute
    follows it onto the wrong one. Hashing the terms means a rule keeps its identity wherever it
    sits in the list, and two different rules can never collide on a truncated base.

    Same SHAPE as `scripts/load_keyword_rules_from_assets._slugify` (`{prefix}-{base}-{md5[:6]}`)
    but deliberately NOT the same value, and it must not be mistaken for it: the loader hashes the
    workbook's ASSET NAME, which this function never sees — it has only the terms dict, and the
    display name is not always the first term. So minting can never reproduce a pack's slug.

    That is precisely why this is a LAST RESORT, reached only by a row that arrived with no slug —
    a genuinely new row. Any existing row must round-trip the one it already has. If a client ever
    stops sending `slug`, this function will happily re-slug every pack-owned rule in the tab and
    the pack silently loses ownership of its own rows.
    """
    import hashlib
    import re as _re
    parts = []
    for col in sorted(terms or {}):
        vals = terms.get(col) or []
        if isinstance(vals, (list, tuple)):
            kept = "|".join(str(v).strip() for v in vals if str(v).strip())
            if kept:
                parts.append(f"{col}:{kept}")
    payload = ";".join(parts) or "empty"
    base = _re.sub(r"[^a-z0-9]+", "-", payload.lower()).strip("-")[:40] or "x"
    return f"{tab}-{base}-{hashlib.md5(payload.encode('utf-8')).hexdigest()[:6]}"


@router.put(
    "/{feed_key}/keyword-rules",
    response_model=KeywordRulesList,
    dependencies=[Depends(require_permission("config.keywords"))],
)
def save_keyword_rules(
    feed_key: str,
    payload: KeywordRulesBulkSave,
    tab: str = Query(default="asset"),
    db: Session = Depends(get_db),
) -> KeywordRulesList:
    """Full replace of one tab's keyword rules — the 'Save changes' action."""
    key = _feed(db, feed_key)
    if tab not in VALID_TABS:
        raise HTTPException(status_code=422, detail=f"Unknown tab: {tab}")
    # PRESERVE THE SLUG. This is still a full replace of the tab — the UI sends the complete list
    # and rows the analyst deleted must go — but every surviving row keeps its identity.
    #
    # Before this, the re-insert below omitted `slug=` entirely, so every "Save changes" nulled
    # every slug in the tab. That matters far more than it looks: `slug` is the merge key the
    # config resolver is built on (`config_resolver.MERGE_SPEC` merges keyword_rules by slug) and
    # the key an indication pack owns its rows by. Worse, `_pin_slugs` then re-derives
    # `{tab}-{position}` — so after an analyst REORDERED the rows, the same slug landed on a
    # DIFFERENT rule, silently transplanting any per-slug attribute onto the wrong one.
    #
    # A row arriving without a slug is genuinely new (added in the UI), so it gets a
    # content-derived one: deterministic from its own terms, stable across re-saves, and
    # collision-free via a hash — the same scheme the asset loader uses, so a UI-created rule and a
    # pack-created rule are indistinguishable downstream.
    # This save is a full DELETE-then-INSERT of the tab, so anything the UI does not send is
    # DESTROYED, not merely left alone. `active` / `owned_by_pack` / `deactivated_by_run` are
    # server-owned — the analyst screen has no concept of a pack lineage — so they are captured by
    # slug here and carried across the rebuild. Without this, one unrelated "Save changes" would
    # resurrect every rule an indication pack had retired AND orphan the whole tab from its pack,
    # making it permanently ineligible for deactivation. The comment below records the same class
    # of bug already happening once, to `discovery_eligible`.
    carried = {
        r.slug: (r.active, r.owned_by_pack, r.deactivated_by_run)
        for r in db.execute(
            select(KeywordRule).where(KeywordRule.feed_key == key, KeywordRule.tab == tab)
        ).scalars().all()
        if r.slug
    }
    db.execute(
        delete(KeywordRule).where(
            KeywordRule.feed_key == key, KeywordRule.tab == tab
        )
    )
    seen_slugs: set[str] = set()
    for i, rule in enumerate(payload.rules):
        slug = (rule.slug or "").strip() or _mint_slug(tab, rule.terms or {})
        # A duplicate slug would make the merge key ambiguous, so disambiguate rather than reject —
        # the analyst is mid-edit and losing their work to a 422 is the worse outcome.
        if slug in seen_slugs:
            slug = f"{slug}-{i}"
        seen_slugs.add(slug)
        prev_active, prev_owner, prev_run = carried.get(slug, (True, None, None))
        # An analyst explicitly toggling `active` OWNS that decision: clearing `deactivated_by_run`
        # marks the row human-disabled, which is what stops a later pack apply re-enabling it
        # behind their back.
        if rule.active is not None and rule.active != prev_active:
            new_active, new_run = rule.active, None
        else:
            new_active, new_run = prev_active, prev_run
        db.add(KeywordRule(
            feed_key=key, tab=tab, terms=rule.terms or {},
            priority=rule.priority or "medium",
            group_no=rule.group_no or 1, position=i, slug=slug,
            active=new_active, owned_by_pack=prev_owner, deactivated_by_run=new_run,
            # Round-tripped for exactly the reason `slug` is. A full-replace save that omits a
            # column resets it to the model default on every row — so an analyst who narrowed a
            # 1,600-rule roster's discovery set would find the whole roster sweeping Google again
            # after any unrelated edit to the tab. Absent (an older client that does not send the
            # field) means TRUE, which is the behaviour-neutral default.
            discovery_eligible=True if rule.discovery_eligible is None else rule.discovery_eligible,
        ))
    db.commit()
    # Drop the cached rules_by_feed read (app.keyword_rules) fleet-wide so string-routing picks up
    # the edit within ~1s; keyword-rule writes don't otherwise bump the registry version.
    from app.indications import bump_registry_version
    bump_registry_version()
    return list_keyword_rules(feed_key, tab, db)


# ── Alert criteria ──────────────────────────────────────────────────────────


@router.get("/{feed_key}/alert-criteria", response_model=AlertCriteriaState)
def get_alert_criteria(feed_key: str, db: Session = Depends(get_db)) -> AlertCriteriaState:
    key = _feed(db, feed_key)
    topics = db.execute(
        select(AlertTopic).order_by(AlertTopic.position.asc())
    ).scalars().all()
    selections = db.execute(
        select(FeedAlertCriterion).where(FeedAlertCriterion.feed_key == key)
    ).scalars().all()
    filt = db.execute(
        select(FeedAlertFilter).where(FeedAlertFilter.feed_key == key)
    ).scalar_one_or_none()
    # Competition Groups (matrix columns) — always return all 4, filling any the
    # user hasn't defined yet with empty defaults so the UI can render them.
    grows = {
        g.group_no: g
        for g in db.execute(
            select(FeedCompetitionGroup).where(FeedCompetitionGroup.feed_key == key)
        ).scalars().all()
    }
    groups = [
        CompetitionGroup(
            group_no=n,
            name=(grows[n].name if n in grows else None),
            companies=list(grows[n].companies or []) if n in grows else [],
        )
        for n in (1, 2, 3, 4)
    ]
    return AlertCriteriaState(
        topics=[AlertTopicRead.model_validate(t) for t in topics],
        # band IS NULL == a legacy Competition-Group cell. Not returned: the screen would render
        # it as a tick in a column that no longer exists, and the next save would delete it.
        selections=[
            CriterionCell(topic_id=s.topic_id, band=str(s.band).lower())
            for s in selections if s.band
        ],
        filters=(filt.filters if filt else {}),
        bands=list(CRITERIA_BANDS),
        groups=groups,
    )


@router.put(
    "/{feed_key}/alert-criteria",
    response_model=AlertCriteriaState,
    dependencies=[Depends(require_permission("config.alert_criteria"))],
)
def save_alert_criteria(
    feed_key: str, payload: AlertCriteriaSave, db: Session = Depends(get_db),
) -> AlertCriteriaState:
    """Replace a feed's checked criteria cells and its additional filters."""
    key = _feed(db, feed_key)
    # Replace only the band-keyed cells. Legacy group-keyed rows (band NULL) are left alone —
    # a save from the new screen must not quietly delete ticks it never showed the analyst.
    db.execute(delete(FeedAlertCriterion).where(
        FeedAlertCriterion.feed_key == key,
        FeedAlertCriterion.band.isnot(None),
    ))
    seen: set[tuple[uuid.UUID, str]] = set()
    for cell in payload.selections:
        band = str(cell.band).lower()
        sig = (cell.topic_id, band)
        if sig in seen:
            continue
        seen.add(sig)
        db.add(FeedAlertCriterion(feed_key=key, topic_id=cell.topic_id, band=band))
    filt = db.execute(
        select(FeedAlertFilter).where(FeedAlertFilter.feed_key == key)
    ).scalar_one_or_none()
    if filt is None:
        db.add(FeedAlertFilter(feed_key=key, filters=payload.filters or {}))
    else:
        filt.filters = payload.filters or {}

    # Upsert the Competition Group definitions (name + member companies).
    existing = {
        g.group_no: g
        for g in db.execute(
            select(FeedCompetitionGroup).where(FeedCompetitionGroup.feed_key == key)
        ).scalars().all()
    }
    for grp in payload.groups:
        companies = [c.strip() for c in (grp.companies or []) if c and c.strip()]
        if grp.group_no in existing:
            row = existing[grp.group_no]
            row.name = grp.name
            row.companies = companies
        else:
            db.add(FeedCompetitionGroup(
                feed_key=key, group_no=grp.group_no, name=grp.name,
                companies=companies,
            ))
    db.commit()
    return get_alert_criteria(feed_key, db)


# ── Feed pipeline stats ─────────────────────────────────────────────────────


@router.get("/{feed_key}/stats")
def feed_stats(feed_key: str, db: Session = Depends(get_db)) -> dict:
    """Pipeline health for one feed — what got fetched / kept / filtered.

    Powers the visibility panel above the Manage-Keywords table so the user
    can see the relevance gate working without digging into the DB.
    """
    key = _feed(db, feed_key)
    counts = dict(
        db.execute(
            select(Article.status, func.count())
            .where(Article.feed_key == key)
            .group_by(Article.status)
        ).all()
    )
    kept = counts.get(ArticleStatus.processed, 0)
    filtered = counts.get(ArticleStatus.filtered_out, 0)
    processing = counts.get(ArticleStatus.processing, 0) + counts.get(
        ArticleStatus.new, 0
    )
    failed = counts.get(ArticleStatus.failed, 0)
    total = kept + filtered + processing + failed
    # The most recent fetch attempt — written by both ingestion tasks at the
    # end of every run, so this reflects worker activity every cron tick even
    # when nothing was ingested (e.g. matched=0 due to narrow keyword rules).
    # Falls back to the last successful ingest time if the column is empty
    # (older deployments that haven't recorded any attempts yet).
    cfg = db.get(FeedFilterConfig, key)
    last_fetch = cfg.last_fetch_at if cfg else None
    if last_fetch is None:
        last_fetch = db.execute(
            select(func.max(Article.scraped_at)).where(Article.feed_key == key)
        ).scalar_one_or_none()
    return {
        "feed_key": key,
        "fetched": total,
        "kept": kept,
        "filtered": filtered,
        "processing": processing,
        "failed": failed,
        "last_fetch_at": last_fetch.isoformat() if last_fetch else None,
    }


# ── Trigger feed fetch ──────────────────────────────────────────────────────


@router.post(
    "/{feed_key}/fetch",
    dependencies=[Depends(require_permission("config.sources"))],
)
def trigger_fetch(feed_key: str, db: Session = Depends(get_db)) -> dict:
    """Enqueue an on-demand fetch for one feed — the 'Update feed' action.

    Requires ``config.sources``: this queues two crawl tasks per call with no rate
    limit, and was the one write on this router with no permission at all.

    Queues **both** ingestion paths: the Google News RSS sweep
    (``fetch_feed``) and the FreshRSS unread-stream pull
    (``fetch_publisher_feed``). The UI only fires one button so it has to
    cover both — otherwise the FreshRSS publisher feeds would only be
    consumed by the periodic Beat schedule, never on demand.
    """
    key = _feed(db, feed_key)
    from workers.feed_fetch_tasks import fetch_feed
    from workers.freshrss_fetch_tasks import fetch_publisher_feed

    gn = fetch_feed.delay(key)
    fr = fetch_publisher_feed.delay(key)
    return {
        "queued": True,
        "feed_key": key,
        "task_id": gn.id,                       # back-compat: primary task id
        "google_news_task_id": gn.id,
        "freshrss_task_id": fr.id,
    }


@router.post(
    "/{feed_key}/alert-topics",
    response_model=AlertTopicRead,
    dependencies=[Depends(require_permission("config.alert_criteria"))],
)
def add_alert_topic(
    feed_key: str, payload: AlertTopicCreate, db: Session = Depends(get_db),
) -> AlertTopicRead:
    """Add a custom Key-Intelligence-Topic ('Add Topic and Question')."""
    _feed(db, feed_key)
    label = payload.label.strip()
    section = payload.section.strip() or "Custom"
    if not label:
        raise HTTPException(status_code=422, detail="Topic label is required")
    max_pos = db.execute(select(AlertTopic.position)).scalars().all()
    topic = AlertTopic(
        section=section, label=label,
        position=(max(max_pos) + 1 if max_pos else 0), is_custom=True,
    )
    db.add(topic)
    db.commit()
    db.refresh(topic)
    return AlertTopicRead.model_validate(topic)
