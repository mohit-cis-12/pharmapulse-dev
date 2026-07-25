"""Skill-alert orchestration — run a skill on an article, store its outputs.

Glue between the pure :mod:`app.skills_runtime` (registry + LLM + branded
``.docx`` renderer), MinIO object storage, and the ``article_alert_outputs``
table. Both the manual *Trigger Alert (skill)* endpoint and the auto-alert
worker call :func:`run_and_store`, so a skill-generated alert looks identical
however it was raised: the flattened text on the row (for email/Slack/review)
plus the branded ``.docx`` in MinIO (for download / email attachment).
"""
from __future__ import annotations

import logging
import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.alert import ArticleAlertOutput
from app.models.article import Article
from app.skills_runtime import Skill, SkillResult, run_skill

logger = logging.getLogger(__name__)


def _store_docx(article_id: uuid.UUID, skill: Skill, docx_bytes: bytes) -> str | None:
    """Upload the branded ``.docx`` to MinIO; return its ``s3://`` key or None."""
    try:
        from storage.s3_client import S3Client

        return S3Client().upload_alert_docx(str(article_id), skill.id, docx_bytes)
    except Exception:  # noqa: BLE001 — storage must never break alert generation
        logger.exception("skill_alerts: failed to store .docx for %s", skill.id)
        return None


def _store_pdf(article_id: uuid.UUID, skill: Skill, pdf_bytes: bytes) -> str | None:
    """Upload the branded ``.pdf`` to MinIO; return its ``s3://`` key or None."""
    try:
        from storage.s3_client import S3Client

        return S3Client().upload_alert_pdf(str(article_id), skill.id, pdf_bytes)
    except Exception:  # noqa: BLE001 — storage must never break alert generation
        logger.exception("skill_alerts: failed to store .pdf for %s", skill.id)
        return None


def run_and_store(
    db: Session,
    article: Article,
    skill: Skill,
    *,
    companies: list[str] | None = None,
) -> tuple[ArticleAlertOutput | None, SkillResult]:
    """Run ``skill`` on ``article``, persist the output row + ``.docx``.

    Returns ``(row, result)``. ``row`` is ``None`` (and ``result.ok`` False)
    when the skill could not produce a valid alert; the caller decides whether
    to fall back. Upserts one ``article_alert_outputs`` row per article (the
    same row the template flow uses), so re-triggering overwrites cleanly.
    """
    result = run_skill(
        skill,
        title=article.title or "",
        body=article.cleaned_text or "",
        companies=companies or [],
        db=db,  # P5-A1: live-graph context path when flagged
        indication=getattr(article, "feed_key", None),
    )
    if not result.ok:
        logger.warning(
            "skill_alerts: skill %s did not produce an alert for %s (%s)",
            skill.id, article.id, result.error,
        )
        return None, result

    docx_key = _store_docx(article.id, skill, result.docx_bytes) if result.docx_bytes else None
    docx_name = f"{skill.id}-{date.today():%Y%m%d}.docx" if docx_key else None
    pdf_key = _store_pdf(article.id, skill, result.pdf_bytes) if result.pdf_bytes else None
    pdf_name = f"{skill.id}-{date.today():%Y%m%d}.pdf" if pdf_key else None

    row = db.execute(
        select(ArticleAlertOutput).where(
            ArticleAlertOutput.article_id == article.id
        )
    ).scalar_one_or_none()
    if row is None:
        row = ArticleAlertOutput(article_id=article.id)
        db.add(row)

    # A skill run overwrites the article's alert output and clears any
    # humanization layer (a skill defines its own house voice).
    row.template_id = skill.id
    row.template_label = skill.label
    row.skill_id = skill.id
    row.content = result.text
    row.base_content = result.text
    row.humanization_id = None
    row.humanization_label = None
    row.matched_company = result.company
    row.docx_object_key = docx_key
    row.docx_filename = docx_name
    # Always reassign, never merge: a re-run (or a different skill on the same
    # article) must not leave the PREVIOUS run's .pdf hanging off the row. If this
    # run produced no PDF, these go back to NULL and the UI stops offering it.
    row.pdf_object_key = pdf_key
    row.pdf_filename = pdf_name
    return row, result
