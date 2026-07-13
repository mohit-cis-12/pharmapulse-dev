"""Non-English → English translation for the ingestion pipeline.

The China / Japan / Korea (and any multilingual-newswire) sources carry articles whose title and
body are in the source language. Every downstream stage — the relevance gate, the structured
enrichment, and content routing (``materiality.content_indications`` / ``tag_indications``,
which keyword-match against English drug / disease vocabulary) — reads English, so a Korean or
Chinese article about a tracked breast-cancer drug matches nothing and is dropped.

``ensure_english`` sits in ``enrich_article`` just before the LLM calls: it detects the language,
and for a non-English article translates the title + body to English (via ``app.llm.translate``),
persisting ``articles.detected_lang`` + ``articles.cleaned_text_en`` so a re-enrich is free. It
returns the English ``(title, body)`` for enrichment + routing to use; the ORIGINAL ``title`` /
``cleaned_text`` are left untouched (provenance), and the feed shows the LLM's English headline.

Degrades gracefully: detection failure, an English article, too-short text, or an unavailable
translation profile all return the originals unchanged — never worse than today's behaviour.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# Below this the body is a nav fragment / snippet — not worth a translation call, and langdetect
# is unreliable on very short strings.
_MIN_TRANSLATE_CHARS = 40


def detect_language(text: str) -> str | None:
    """Best-effort ISO-639-1 language code of ``text`` (e.g. 'en', 'zh-cn', 'ja', 'ko').

    Deterministic (seeded). Returns ``None`` when detection is unreliable or langdetect is
    missing — callers treat ``None`` as "leave as-is"."""
    t = (text or "").strip()
    if len(t) < 12:
        return None
    try:
        from langdetect import DetectorFactory, detect
        DetectorFactory.seed = 0  # deterministic output for the same input
        return detect(t)
    except Exception:  # noqa: BLE001 — langdetect raises on no-features text
        return None


def _is_english(lang: str | None) -> bool:
    return bool(lang) and lang.lower().startswith("en")


def ensure_english(db, article) -> tuple[str, str]:
    """Return ``(title, body)`` in English for enrichment + routing.

    Non-English articles are translated (and ``detected_lang`` / ``cleaned_text_en`` persisted on
    ``article`` for the caller to commit); English / short / undetectable articles come back
    unchanged. Idempotent — a prior ``cleaned_text_en`` is reused, so re-enrich costs at most one
    short title translation. Never raises."""
    title = article.title or ""
    text = article.cleaned_text or ""
    try:
        if len(text) < _MIN_TRANSLATE_CHARS:
            return title, text

        lang = getattr(article, "detected_lang", None) or detect_language(f"{title}\n{text}")
        if not lang or _is_english(lang):
            if lang and not getattr(article, "detected_lang", None):
                article.detected_lang = lang
            return title, text

        # Non-English → translate (reuse a prior body translation if present).
        from app.llm import translate as _translate
        body_en = article.cleaned_text_en or _translate(text, source_lang=lang)
        if not body_en:
            # Translation profile unavailable / failed — fall back to the original, which is no
            # worse than the pre-translation pipeline. detected_lang is still recorded.
            article.detected_lang = lang
            return title, text

        title_en = (_translate(title, source_lang=lang) or title) if title else title
        article.detected_lang = lang
        article.cleaned_text_en = body_en
        logger.info("translated %s article %s (%d→%d chars)",
                    lang, getattr(article, "id", "?"), len(text), len(body_en))
        return title_en, body_en
    except Exception as exc:  # noqa: BLE001 — translation must never break enrichment
        logger.warning("ensure_english failed for %s: %s", getattr(article, "id", "?"), exc)
        return title, text
