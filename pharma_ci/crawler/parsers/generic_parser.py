"""Generic content extractor — the default parser for ~970 of 1000 sources.

trafilatura is the primary engine. newspaper3k is the fallback when trafilatura
returns nothing or a suspiciously short body. Only the top ~30 high-trust
sources get bespoke parsers (see crawler/parsers/custom/).
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

# Below this word count the trafilatura result is treated as a miss.
_MIN_TRAFILATURA_WORDS = 50


@dataclass
class ParsedContent:
    """Normalised output of a content-extraction pass."""

    title: str = ""
    text: str = ""
    date: datetime | None = None
    author: str | None = None
    word_count: int = 0
    quality_score: float = 0.0
    extraction_method: str = "trafilatura"
    language: str | None = None
    extra: dict = field(default_factory=dict)


class GenericParser:
    """Default HTML → ParsedContent extractor with a quality score."""

    def extract(self, html: str, url: str) -> ParsedContent:
        """Extract structured content from raw HTML.

        Tries trafilatura first; falls back to newspaper3k when trafilatura
        yields no usable body.
        """
        parsed = self._extract_trafilatura(html, url)
        if parsed is None or parsed.word_count < _MIN_TRAFILATURA_WORDS:
            fallback = self._extract_newspaper(html, url)
            if fallback is not None:
                parsed = fallback
        if parsed is None:
            parsed = ParsedContent(extraction_method="failed")

        parsed.quality_score = self.score_quality(parsed)
        return parsed

    # ------------------------------------------------------------------
    # Engines
    # ------------------------------------------------------------------
    def _extract_trafilatura(self, html: str, url: str) -> ParsedContent | None:
        """Primary extraction path using trafilatura."""
        try:
            import trafilatura

            raw = trafilatura.extract(
                html,
                url=url,
                output_format="json",
                with_metadata=True,
                favor_recall=True,
            )
            if not raw:
                return None
            data = json.loads(raw)
            text = data.get("text") or ""
            return ParsedContent(
                title=data.get("title") or "",
                text=text,
                date=self._parse_date(data.get("date")),
                author=data.get("author"),
                word_count=len(text.split()),
                extraction_method="trafilatura",
                language=data.get("language"),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("trafilatura extraction failed for %s: %s", url, exc)
            return None

    def _extract_newspaper(self, html: str, url: str) -> ParsedContent | None:
        """Fallback extraction path using newspaper3k."""
        try:
            from newspaper import Article as NPArticle

            article = NPArticle(url)
            article.set_html(html)
            article.parse()
            text = article.text or ""
            return ParsedContent(
                title=article.title or "",
                text=text,
                date=article.publish_date,
                author=", ".join(article.authors) if article.authors else None,
                word_count=len(text.split()),
                extraction_method="newspaper3k",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("newspaper3k extraction failed for %s: %s", url, exc)
            return None

    # ------------------------------------------------------------------
    # Quality scoring
    # ------------------------------------------------------------------
    def score_quality(self, parsed: ParsedContent) -> float:
        """Return a 0.0-1.0 extraction-quality score.

        word_count > 100        : +0.3
        has title               : +0.2
        has date                : +0.2
        no boilerplate detected : +0.2
        language is English     : +0.1
        """
        score = 0.0
        if parsed.word_count > 100:
            score += 0.3
        if parsed.title.strip():
            score += 0.2
        if parsed.date is not None:
            score += 0.2
        if not self._looks_like_boilerplate(parsed.text):
            score += 0.2
        if (parsed.language or "").lower().startswith("en"):
            score += 0.1
        return round(min(score, 1.0), 3)

    @staticmethod
    def _looks_like_boilerplate(text: str) -> bool:
        """Cheap boilerplate heuristic — cookie/subscribe walls and empty bodies."""
        if len(text.strip()) < 80:
            return True
        lowered = text.lower()
        markers = (
            "cookie policy",
            "subscribe to continue",
            "enable javascript",
            "all rights reserved",
        )
        hits = sum(1 for m in markers if m in lowered)
        return hits >= 2

    @staticmethod
    def _parse_date(value: str | None) -> datetime | None:
        """Parse a trafilatura date string (best effort).

        Rejects an implausible year or a FUTURE date: a real publish date is in the
        past and the modern era, so a page-body date that scans to the future (a
        PDUFA/target date) or an id parsed as ``M/D/Y`` is a parse artifact, not a
        publish date — and must not float the item to the top of the date-sorted feed."""
        if not value:
            return None
        for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            try:
                dt = datetime.strptime(value, fmt)
            except ValueError:
                continue
            now = datetime.now(timezone.utc)
            cmp = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
            if cmp.year < 2000 or cmp > now + timedelta(days=2):
                return None
            return dt
        return None
