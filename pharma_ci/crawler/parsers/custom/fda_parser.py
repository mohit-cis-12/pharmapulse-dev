"""Custom parser for FDA press announcements and drug-approval pages.

FDA pages have a stable DOM, so we target their content containers directly and
fall back to the generic extractor if the structure has drifted.
"""
from __future__ import annotations

import logging

from crawler.parsers.generic_parser import GenericParser, ParsedContent

logger = logging.getLogger(__name__)


class FDAParser(GenericParser):
    """Structure-aware parser for fda.gov newsroom content."""

    source_name = "FDA"
    # FDA wraps article bodies in these containers.
    CONTENT_SELECTORS = ("div.inset-column", "article", "div#main-content")

    def extract(self, html: str, url: str) -> ParsedContent:
        """Extract FDA content, preferring known containers over the generic path."""
        try:
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(html, "html.parser")
            node = None
            for selector in self.CONTENT_SELECTORS:
                node = soup.select_one(selector)
                if node is not None:
                    break

            if node is not None:
                title_el = soup.select_one("h1")
                text = node.get_text(separator="\n", strip=True)
                parsed = ParsedContent(
                    title=title_el.get_text(strip=True) if title_el else "",
                    text=text,
                    author="U.S. Food and Drug Administration",
                    word_count=len(text.split()),
                    extraction_method="custom_parser:FDAParser",
                    language="en",
                )
                parsed.quality_score = self.score_quality(parsed)
                if parsed.word_count >= 50:
                    return parsed
        except Exception as exc:  # noqa: BLE001
            logger.warning("FDAParser fell back to generic for %s: %s", url, exc)

        # DOM drifted or extraction thin — fall back to the generic engine.
        return super().extract(html, url)
