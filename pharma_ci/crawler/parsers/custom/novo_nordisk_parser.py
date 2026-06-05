"""Custom parser for Novo Nordisk press releases (novonordisk.com)."""
from __future__ import annotations

import logging

from crawler.parsers.generic_parser import GenericParser, ParsedContent

logger = logging.getLogger(__name__)


class NovoNordiskParser(GenericParser):
    """Structure-aware parser for Novo Nordisk newsroom content."""

    source_name = "Novo Nordisk"
    company_mapping = "Novo Nordisk"

    def extract(self, html: str, url: str) -> ParsedContent:
        """Extract Novo Nordisk content, preferring known containers."""
        try:
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(html, "html.parser")
            body = None
            for selector in ("div.news-detail", "article", "main", "div.rich-text"):
                body = soup.select_one(selector)
                if body is not None:
                    break

            if body is not None:
                title_el = soup.select_one("h1")
                time_el = soup.select_one("time")
                text = body.get_text(separator="\n", strip=True)
                parsed = ParsedContent(
                    title=title_el.get_text(strip=True) if title_el else "",
                    text=text,
                    author="Novo Nordisk",
                    date=self._parse_date(
                        time_el.get("datetime") if time_el else None
                    ),
                    word_count=len(text.split()),
                    extraction_method="custom_parser:NovoNordiskParser",
                    language="en",
                    extra={"company_mapping": self.company_mapping},
                )
                parsed.quality_score = self.score_quality(parsed)
                if parsed.word_count >= 50:
                    return parsed
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "NovoNordiskParser fell back to generic for %s: %s", url, exc
            )

        return super().extract(html, url)
