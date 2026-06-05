"""Custom parser for European Medicines Agency (ema.europa.eu) news pages."""
from __future__ import annotations

import logging

from crawler.parsers.generic_parser import GenericParser, ParsedContent

logger = logging.getLogger(__name__)


class EMAParser(GenericParser):
    """Structure-aware parser for EMA news content."""

    source_name = "EMA"
    CONTENT_SELECTORS = ("div.ecl-page-header", "article", "div.node__content")

    def extract(self, html: str, url: str) -> ParsedContent:
        """Extract EMA content, preferring known containers over the generic path."""
        try:
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(html, "html.parser")
            body = None
            for selector in ("article", "div.node__content", "main"):
                body = soup.select_one(selector)
                if body is not None:
                    break

            if body is not None:
                title_el = soup.select_one("h1")
                text = body.get_text(separator="\n", strip=True)
                parsed = ParsedContent(
                    title=title_el.get_text(strip=True) if title_el else "",
                    text=text,
                    author="European Medicines Agency",
                    word_count=len(text.split()),
                    extraction_method="custom_parser:EMAParser",
                    language="en",
                )
                parsed.quality_score = self.score_quality(parsed)
                if parsed.word_count >= 50:
                    return parsed
        except Exception as exc:  # noqa: BLE001
            logger.warning("EMAParser fell back to generic for %s: %s", url, exc)

        return super().extract(html, url)
