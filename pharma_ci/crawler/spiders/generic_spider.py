"""Generic HTML spider for sources without a usable feed.

Crawls a listing page, follows article links and runs each page through the
parser layer (a custom parser when ``Source.parser_class`` is set, otherwise
the GenericParser). Raw HTML is uploaded to S3; only the path is persisted.
"""
from __future__ import annotations

import logging

import scrapy

from crawler.parsers.custom import CUSTOM_PARSERS
from crawler.parsers.generic_parser import GenericParser
from crawler.spiders.base_spider import BaseSpider, content_hash, url_hash

logger = logging.getLogger(__name__)


class GenericSpider(BaseSpider):
    """Scrapy spider for non-feed HTML sources."""

    name = "generic"

    # Heuristic article-link patterns followed from a listing page.
    LINK_PATTERNS = ("news", "press", "release", "article", "media", "announcement")

    def __init__(self, source_row=None, *args, **kwargs) -> None:
        super().__init__(source_row=source_row, *args, **kwargs)
        self.parser = self._resolve_parser(source_row)

    @staticmethod
    def _resolve_parser(source_row):
        """Pick the custom parser named on the source, else the generic one."""
        if source_row is not None and source_row.parser_class:
            parser_cls = CUSTOM_PARSERS.get(source_row.parser_class)
            if parser_cls is not None:
                return parser_cls()
        return GenericParser()

    def parse(self, response, **kwargs):
        """Listing page — emit follow requests for candidate article links."""
        seen: set[str] = set()
        for href in response.css("a::attr(href)").getall():
            absolute = response.urljoin(href)
            if absolute in seen:
                continue
            if any(p in absolute.lower() for p in self.LINK_PATTERNS):
                seen.add(absolute)
                yield scrapy.Request(
                    absolute, callback=self.parse_article, priority=1
                )

    def parse_article(self, response):
        """Article page — extract content and emit a RawDocument-shaped item."""
        parsed = self.parser.extract(response.text, response.url)
        yield {
            "source_id": str(self.source_row.id) if self.source_row else None,
            "url": response.url,
            "url_hash": url_hash(response.url),
            "http_status": response.status,
            "title": parsed.title,
            "extracted_text": parsed.text,
            "content_hash": content_hash(parsed.text),
            "word_count": parsed.word_count,
            "language": parsed.language,
            "extraction_method": parsed.extraction_method,
            "extraction_quality_score": parsed.quality_score,
            # Raw HTML is handed to the pipeline, which offloads it to S3.
            "raw_html": response.text,
        }
