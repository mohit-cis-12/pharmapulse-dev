"""Scrapy project settings for the Pharma CI distributed crawlers."""
from __future__ import annotations

from app.config import settings as app_settings

BOT_NAME = "pharma_ci"

SPIDER_MODULES = ["crawler.spiders"]
NEWSPIDER_MODULE = "crawler.spiders"

# Politeness — robots.txt obedience is per-source, this is the global default.
ROBOTSTXT_OBEY = app_settings.respect_robots_txt
USER_AGENT = "PharmaCI-Crawler/1.0 (+https://pharma-ci.example.com/bot)"

# Concurrency — tuned for distributed crawl workers.
CONCURRENT_REQUESTS = app_settings.default_crawl_concurrency
CONCURRENT_REQUESTS_PER_DOMAIN = 4
DOWNLOAD_TIMEOUT = app_settings.default_request_timeout
DOWNLOAD_DELAY = 0.5

# Retry policy.
RETRY_ENABLED = True
RETRY_TIMES = app_settings.default_retry_attempts
RETRY_HTTP_CODES = [429, 500, 502, 503, 504, 522, 524, 408]

# AutoThrottle smooths load on top of the per-domain rate-limit middleware.
AUTOTHROTTLE_ENABLED = True
AUTOTHROTTLE_START_DELAY = 1.0
AUTOTHROTTLE_MAX_DELAY = 30.0
AUTOTHROTTLE_TARGET_CONCURRENCY = 2.0

# HTTP cache helps avoid re-fetching unchanged listing pages.
HTTPCACHE_ENABLED = False

# Custom downloader middlewares — rate limiting runs before proxy assignment.
DOWNLOADER_MIDDLEWARES = {
    "crawler.middleware.ratelimit_middleware.RateLimitMiddleware": 350,
    "crawler.middleware.proxy_middleware.ProxyMiddleware": 360,
}

# Modern Scrapy defaults.
REQUEST_FINGERPRINTER_IMPLEMENTATION = "2.7"
TWISTED_REACTOR = "twisted.internet.asyncioreactor.AsyncioSelectorReactor"
FEED_EXPORT_ENCODING = "utf-8"
LOG_LEVEL = "INFO"
