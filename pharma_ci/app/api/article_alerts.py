"""On-demand alert generation for a single article.

Powers the Trigger Alert / Open Output / Humanize buttons on the article page.

Flow:
  1. ``GET  /alert-templates``                  — list category + humanization templates
  2. ``GET  /articles/{id}/alert``              — fetch any previously generated alert
  3. ``POST /articles/{id}/alert``              — generate / regenerate (auto-picks
                                                  template from event_type unless one
                                                  is specified)
  4. ``POST /articles/{id}/alert/humanize``     — re-apply a humanization style on
                                                  top of the current alert body
"""
from __future__ import annotations

import base64
import uuid
from datetime import date
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import (
    alert_templates,
    background_intel,
    claude_subscription,
    entity_intel,
    llm,
    skills_runtime,
)
from app.database import get_db
from app.dependencies import get_current_user, require_section
from app.entitlements import get_visible_indications
from app.models.alert import ArticleAlertOutput
from app.models.article import Article
from app.models.article_feed import ArticleFeed
from app.models.enrichment import ArticleAIAnalysis
from app.scope_gateway import scope_clause
from app.skill_alerts import run_and_store

# Router-level auth: the GET routes here had none, and with no global auth
# middleware in app.main that made them anonymously readable over the public
# tunnel. Write routes keep their stricter require_* dependency on top.
router = APIRouter(
    tags=["article-alerts"],
    # The /articles/{id}/alert* routes are News, but /alert-skills and /skills/{id}/run
    # are the Summarize hub's skill engine (src/App.tsx handleRunSkill). ANY-of, or a
    # Summarize-only member loses the feature the section exists for.
    dependencies=[Depends(require_section("news", "summarize")), Depends(get_current_user)],
)


def _skill_failure_status(error: str | None) -> int:
    """503 for a subscription-backend failure, 502 for a genuine skill failure.

    An exhausted 5-hour window, a revoked token or a missing CLI is operational —
    something the operator can act on (wait / re-run `claude setup-token` / rebuild)
    — whereas a 502 reads as "the skill is broken". Keyed off the stable
    ``claude_subscription[<kind>]`` prefix that ``SubscriptionError`` stamps into
    its ``str()``, because by here the exception has been flattened into
    ``SkillResult.error``. Sniffing for English phrases ("usage limit") missed the
    two most likely failures, cli_missing and auth, whose text contains none of them.
    """
    return 503 if claude_subscription.SubscriptionError.PREFIX in (error or "") else 502


# ── Schemas ─────────────────────────────────────────────────────────────────


class AlertTemplateRead(BaseModel):
    id: str
    label: str
    kind: str  # 'category' | 'humanization'
    order: int


class AlertTemplatesList(BaseModel):
    categories: list[AlertTemplateRead]
    humanizations: list[AlertTemplateRead]


class AlertSkillRead(BaseModel):
    id: str
    label: str
    description: str
    indications: list[str]


class ArticleAlertRead(BaseModel):
    article_id: uuid.UUID
    template_id: str
    template_label: Optional[str] = None
    skill_id: Optional[str] = None
    has_docx: bool = False
    docx_filename: Optional[str] = None
    has_pdf: bool = False
    pdf_filename: Optional[str] = None
    humanization_id: Optional[str] = None
    humanization_label: Optional[str] = None
    content: str
    base_content: Optional[str] = None
    matched_company: Optional[str] = None
    model_version: Optional[str] = None
    tokens_used: Optional[int] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    model_config = {"from_attributes": True}


class TriggerAlertBody(BaseModel):
    """Body for POST /articles/{id}/alert — empty = auto-detect template."""

    template_id: Optional[str] = None


class TriggerSkillBody(BaseModel):
    """Body for POST /articles/{id}/alert/skill — which skill to run."""

    skill_id: str


class SkillRunBody(BaseModel):
    """Body for POST /skills/{id}/run — run a skill on arbitrary pasted text."""

    text: str
    title: Optional[str] = None


class SkillRunResult(BaseModel):
    """Result of running a skill on pasted text (Summarize tab).

    The branded ``.docx`` is returned inline as base64 (the paste flow has no
    article to key MinIO storage on); the client decodes it to a download.
    """

    skill_id: str
    headline: str
    text: str
    matched_company: Optional[str] = None
    docx_base64: Optional[str] = None
    docx_filename: Optional[str] = None


class HumanizeBody(BaseModel):
    """Body for POST /articles/{id}/alert/humanize — humanization style id."""

    humanization_id: str


# ── Helpers ─────────────────────────────────────────────────────────────────


def _to_read(row: ArticleAlertOutput) -> ArticleAlertRead:
    """Convert an ORM row to the JSON-serialisable read schema."""
    return ArticleAlertRead(
        article_id=row.article_id,
        template_id=row.template_id,
        template_label=row.template_label,
        skill_id=row.skill_id,
        has_docx=bool(row.docx_object_key),
        docx_filename=row.docx_filename,
        has_pdf=bool(row.pdf_object_key),
        pdf_filename=row.pdf_filename,
        humanization_id=row.humanization_id,
        humanization_label=row.humanization_label,
        content=row.content or "",
        base_content=row.base_content,
        matched_company=row.matched_company,
        model_version=row.model_version,
        tokens_used=row.tokens_used,
        created_at=row.created_at.isoformat() if row.created_at else None,
        updated_at=row.updated_at.isoformat() if row.updated_at else None,
    )


def _load_article_with_body(db: Session, article_id: uuid.UUID) -> Article:
    """Fetch the article, 404 if missing, 422 if no body to feed the LLM."""
    article = db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")
    if not (article.cleaned_text or "").strip():
        raise HTTPException(
            status_code=422,
            detail=(
                "Article has no text body yet. Wait for the fetch / extract step "
                "to finish, or run a fresh fetch on this feed."
            ),
        )
    return article


def _article_indications(db: Session, article: Article) -> list[str]:
    """Every indication this article belongs to — the basis for which skills may run on it.

    Three sources, unioned, because any one of them alone leaves a hole that a MASH
    skill leaks through on a breast-cancer article:
      * the AI analysis's assigned ``indications`` — empty until the article is enriched;
      * ``article_feeds`` — the AUTHORITATIVE membership plane (an article can sit in the
        BC feed via a keyword rule with no analysis row at all);
      * the article's own ``feed_key`` — the feed it was crawled for.
    """
    out: set[str] = set()
    rows = db.execute(
        select(ArticleAIAnalysis.indications).where(
            ArticleAIAnalysis.article_id == article.id
        )
    ).scalar_one_or_none()
    for i in rows or []:
        if i:
            out.add(str(i).upper())
    for (feed_key,) in db.execute(
        select(ArticleFeed.feed_key).where(ArticleFeed.article_id == article.id)
    ).all():
        if feed_key:
            out.add(str(feed_key).upper())
    if getattr(article, "feed_key", None):
        out.add(str(article.feed_key).upper())
    return sorted(out)


def _detect_event_type(db: Session, article_id: uuid.UUID) -> str | None:
    """Look up the AI-classified event_type used to auto-pick a template.

    Safe to read unscoped: every caller first passes through
    ``_require_article_visible``, so by here the article is known-entitled."""
    return db.execute(
        select(ArticleAIAnalysis.event_type).where(
            ArticleAIAnalysis.article_id == article_id
        )
    ).scalar_one_or_none()


def _require_article_visible(db: Session, article_id: uuid.UUID, visible) -> None:
    """404 a tenant acting on an article outside its entitlement (mechanism #1).

    The article is visible iff its AI analysis's content_indications overlaps
    ``visible`` (the gateway's article rule). No-op for platform-internal/admin
    (``visible is ALL`` → ``scope_clause`` returns None). An un-enriched article
    (no analysis row) is not visible to a tenant — fail-closed."""
    clause = scope_clause("ArticleAIAnalysis", visible)
    if clause is None:
        return
    ok = db.execute(
        select(ArticleAIAnalysis.article_id).where(
            ArticleAIAnalysis.article_id == article_id, clause
        )
    ).first()
    if ok is None:
        raise HTTPException(status_code=404, detail="Article not found")


# ── Endpoints ───────────────────────────────────────────────────────────────


@router.get("/alert-templates", response_model=AlertTemplatesList)
def list_alert_templates() -> AlertTemplatesList:
    """Return every category + humanization template the UI can offer."""
    return AlertTemplatesList(
        categories=[
            AlertTemplateRead(id=t.id, label=t.label, kind=t.kind, order=t.order)
            for t in alert_templates.list_category_templates()
        ],
        humanizations=[
            AlertTemplateRead(id=t.id, label=t.label, kind=t.kind, order=t.order)
            for t in alert_templates.list_humanization_templates()
        ],
    )


def _skill_read(s) -> AlertSkillRead:
    return AlertSkillRead(
        id=s.id,
        label=s.label,
        description=s.description,
        indications=list(s.indications),
    )


@router.get("/alert-skills", response_model=list[AlertSkillRead])
def list_alert_skills() -> list[AlertSkillRead]:
    """Every loaded skill (the Summarize tab's catalogue — it has no article to scope by).

    The article page must NOT use this: see the article-scoped route below.
    """
    return [_skill_read(s) for s in skills_runtime.list_skills()]


@router.get("/articles/{article_id}/alert-skills", response_model=list[AlertSkillRead])
def list_article_alert_skills(
    article_id: uuid.UUID,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> list[AlertSkillRead]:
    """The skills that may run on THIS article — the article page's dropdown.

    Scoped server-side rather than in the browser: an indication with its own house
    alert family (breast cancer → the Stemline alerts) is served ONLY by that family,
    never by the category-generic MASH alerts.
    """
    _require_article_visible(db, article_id, visible)
    article = db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")
    inds = _article_indications(db, article)
    return [_skill_read(s) for s in skills_runtime.skills_for(inds)]


@router.post("/skills/{skill_id}/run", response_model=SkillRunResult)
def run_skill_on_text(
    skill_id: str, body: SkillRunBody, db: Session = Depends(get_db)
) -> SkillRunResult:
    """Run a skill on pasted text (no article) → alert text + branded ``.docx``.

    Powers the Summarize tab: paste an earnings/regulatory/deal release, pick
    the matching skill, get the firm's exact branded alert. The skill matches a
    company from its own closed corpus, asks the alert LLM for the build spec,
    and renders the branded ``.docx`` (returned inline as base64).
    """
    skill = skills_runtime.get_skill(skill_id)
    if skill is None:
        raise HTTPException(status_code=422, detail=f"Unknown skill: {skill_id}")

    text = (body.text or "").strip()
    if len(text) < 40:
        raise HTTPException(
            status_code=422,
            detail="Paste the article / press-release text (at least a paragraph).",
        )

    # Feed accumulated intel from past client alerts back into generation so
    # each new Summarize alert is smarter about the entities it mentions.
    extra_bg = entity_intel.intel_context_from_text(db, f"{body.title or ''}\n{text}")
    # A person clicked Generate → the document profile may use the Claude
    # subscription backend if that's how it's configured. Celery never opens this
    # lane, so background auto-alerts stay on the API provider.
    with claude_subscription.allow():
        result = skills_runtime.run_skill(
            skill, title=(body.title or "").strip(), body=text, companies=[],
            extra_background=extra_bg, db=db,  # P5-A1: enables the live-graph context path when flagged
        )
    if not result.ok:
        raise HTTPException(
            status_code=_skill_failure_status(result.error),
            detail=f"Skill '{skill.id}' could not generate an alert: {result.error}",
        )

    docx_b64 = (
        base64.b64encode(result.docx_bytes).decode("ascii")
        if result.docx_bytes else None
    )
    filename = f"{skill.id}-{date.today():%Y%m%d}.docx" if docx_b64 else None
    return SkillRunResult(
        skill_id=skill.id,
        headline=result.headline,
        text=result.text,
        matched_company=result.company,
        docx_base64=docx_b64,
        docx_filename=filename,
    )


@router.get("/articles/{article_id}/alert", response_model=Optional[ArticleAlertRead])
def get_article_alert(
    article_id: uuid.UUID,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> ArticleAlertRead | None:
    """Return the saved alert output for one article, or ``null`` if none yet."""
    _require_article_visible(db, article_id, visible)
    row = db.execute(
        select(ArticleAlertOutput).where(ArticleAlertOutput.article_id == article_id)
    ).scalar_one_or_none()
    return _to_read(row) if row is not None else None


@router.post("/articles/{article_id}/alert/skill", response_model=ArticleAlertRead)
def trigger_article_alert_skill(
    article_id: uuid.UUID,
    body: TriggerSkillBody,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> ArticleAlertRead:
    """Run a named skill on one article → flattened text + branded ``.docx``.

    This is the manual override: the reviewer picks the category skill
    explicitly (e.g. ``mash-earnings-alert``). The skill matches a company from
    its own closed corpus, asks the alert LLM for the build spec, and renders
    the branded ``.docx`` (stored in MinIO; download via the ``/docx`` route).
    """
    _require_article_visible(db, article_id, visible)
    article = _load_article_with_body(db, article_id)

    skill = skills_runtime.get_skill(body.skill_id)
    if skill is None:
        raise HTTPException(
            status_code=422, detail=f"Unknown skill: {body.skill_id}"
        )

    # The dropdown already scopes the choice, but that is a UI guard only: a stale tab,
    # a replayed request or a script could still ask for a MASH alert on a breast-cancer
    # article. Enforce the same rule here, where it cannot be bypassed.
    inds = _article_indications(db, article)
    if not skills_runtime.serves(skill, inds):
        offered = ", ".join(s.id for s in skills_runtime.skills_for(inds)) or "none"
        raise HTTPException(
            status_code=422,
            detail=(
                f"Skill '{skill.id}' does not serve this article's indication(s) "
                f"({', '.join(inds) or 'none'}). Available here: {offered}."
            ),
        )

    with claude_subscription.allow():  # human-triggered — see run_skill_on_text
        row, result = run_and_store(db, article, skill)
    if row is None:
        raise HTTPException(
            status_code=_skill_failure_status(result.error),
            detail=f"Skill '{skill.id}' could not generate an alert: {result.error}",
        )
    db.commit()
    db.refresh(row)
    return _to_read(row)


_DOCX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)


def _stream_alert_file(
    db: Session, article_id: uuid.UUID, visible, kind: str,
) -> Response:
    """Stream one half of an article's branded deliverable (``docx`` or ``pdf``).

    Both formats are stored the same way — an ``s3://`` key on the alert row — so
    they differ only in which column to read and which media type to send.
    """
    _require_article_visible(db, article_id, visible)
    row = db.execute(
        select(ArticleAlertOutput).where(ArticleAlertOutput.article_id == article_id)
    ).scalar_one_or_none()
    key = getattr(row, f"{kind}_object_key", None) if row is not None else None
    if not key:
        raise HTTPException(
            status_code=404, detail=f"No branded .{kind} for this article yet."
        )
    try:
        from storage.s3_client import S3Client

        data = S3Client().download_bytes(key)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=502, detail=f"Could not fetch .{kind}: {exc}"
        ) from exc

    filename = (
        getattr(row, f"{kind}_filename", None)
        or f"{row.skill_id or 'alert'}.{kind}"
    )
    return Response(
        content=data,
        media_type=_DOCX_MEDIA_TYPE if kind == "docx" else "application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/articles/{article_id}/alert/docx")
def download_article_alert_docx(
    article_id: uuid.UUID,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> Response:
    """Stream the branded ``.docx`` for an article's current skill alert."""
    return _stream_alert_file(db, article_id, visible, "docx")


@router.get("/articles/{article_id}/alert/pdf")
def download_article_alert_pdf(
    article_id: uuid.UUID,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> Response:
    """Stream the branded ``.pdf`` for an article's current skill alert."""
    return _stream_alert_file(db, article_id, visible, "pdf")


@router.post("/articles/{article_id}/alert", response_model=ArticleAlertRead)
def trigger_article_alert(
    article_id: uuid.UUID,
    body: TriggerAlertBody = Body(default_factory=TriggerAlertBody),
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> ArticleAlertRead:
    """Generate (or regenerate) the alert for one article and persist it.

    When ``template_id`` is omitted the article's classified ``event_type`` is
    used to auto-pick the category template. The article body — and ONLY the
    article body — is the user-message input.
    """
    _require_article_visible(db, article_id, visible)
    article = _load_article_with_body(db, article_id)

    template = None
    if body.template_id:
        template = alert_templates.get_template(body.template_id)
        if template is None or template.kind != "category":
            raise HTTPException(
                status_code=422,
                detail=f"Unknown category template: {body.template_id}",
            )
    else:
        event_type = _detect_event_type(db, article_id)
        template = alert_templates.template_for_event_type(event_type)
        if template is None:
            raise HTTPException(
                status_code=500,
                detail="No category templates are loaded on the server.",
            )

    # Auto-match the article body against the 37 company background profiles.
    bg_match = background_intel.find_matching_company(article.cleaned_text or "")
    bg_content = bg_match[1] if bg_match else None
    matched_company_name = bg_match[0] if bg_match else None

    result = llm.run_template(
        template.system_prompt,
        article.cleaned_text or "",
        background_intel=bg_content,
    )
    content = result["content"]

    row = db.execute(
        select(ArticleAlertOutput).where(ArticleAlertOutput.article_id == article_id)
    ).scalar_one_or_none()
    if row is None:
        row = ArticleAlertOutput(article_id=article_id)
        db.add(row)
    # Re-trigger always overwrites — and clears any humanization layer.
    row.template_id = template.id
    row.template_label = template.label
    row.content = content
    row.base_content = content
    row.humanization_id = None
    row.humanization_label = None
    row.matched_company = matched_company_name
    row.model_version = result.get("model")
    row.tokens_used = result.get("tokens_used")
    db.commit()
    db.refresh(row)
    return _to_read(row)


@router.post(
    "/articles/{article_id}/alert/humanize", response_model=ArticleAlertRead,
)
def humanize_article_alert(
    article_id: uuid.UUID,
    body: HumanizeBody,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> ArticleAlertRead:
    """Apply a humanization style template on top of the existing alert.

    Humanization always operates on ``base_content`` (the pre-humanization
    output) so re-applying a different style doesn't double-transform.
    """
    _require_article_visible(db, article_id, visible)
    row = db.execute(
        select(ArticleAlertOutput).where(ArticleAlertOutput.article_id == article_id)
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(
            status_code=409,
            detail="No alert exists for this article yet — trigger one first.",
        )

    template = alert_templates.get_template(body.humanization_id)
    if template is None or template.kind != "humanization":
        raise HTTPException(
            status_code=422,
            detail=f"Unknown humanization template: {body.humanization_id}",
        )

    base = row.base_content or row.content or ""
    if not base.strip():
        raise HTTPException(
            status_code=409,
            detail="Existing alert is empty; regenerate it before humanizing.",
        )

    result = llm.humanize_text(template.system_prompt, base)
    row.humanization_id = template.id
    row.humanization_label = template.label
    row.content = result["content"]
    row.model_version = result.get("model")
    row.tokens_used = result.get("tokens_used")
    db.commit()
    db.refresh(row)
    return _to_read(row)
