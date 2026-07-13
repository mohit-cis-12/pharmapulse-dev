"""Full-article fetch + extraction.

The RSS spider only captures the feed snippet (a title + a sentence or two).
This module fetches the REAL article page and runs the GenericParser
(trafilatura) to capture the WHOLE article body — falling back cleanly to the
snippet when a site blocks the fetch or paywalls the content.

Every outgoing HTTP request is paced through :mod:`crawler.pacing` so the
worker presents human-like timing to publishers and Google's RSS resolver.
"""
from __future__ import annotations

import hashlib
import logging
import re
from urllib.parse import parse_qs, urlparse

import redis

from app.config import settings
from crawler.pacing import human_pause, maybe_macro_pause
from crawler.parsers.generic_parser import GenericParser
from crawler.stealth_fetcher import stealth_fetch

logger = logging.getLogger(__name__)

# Below this many extracted words, treat an HTTP-tier fetch as a JS shell and
# re-fetch the article with the real browser.
_MIN_RENDER_WORDS = 90

_FETCH_TIMEOUT = 15.0
# Slightly longer timeout for the Google News decode hop — it's an internal
# Google batchexecute call that can be a few seconds under load.
_DECODE_TIMEOUT = 10

_parser = GenericParser()

# Redis-backed cross-worker cache for the Google News URL decoder.
# Key  : f"gnews:url:{sha1(url)}"
# Value: the resolved publisher URL, or "" for a previously-failed decode.
# TTL  : 30 days for successes, 1 hour for failures.
_GNEWS_CACHE_OK_TTL = 60 * 60 * 24 * 30
_GNEWS_CACHE_FAIL_TTL = 60 * 60

_redis_client: redis.Redis | None = None


def _redis() -> redis.Redis | None:
    """Return a process-wide Redis client, or None if Redis is unreachable.

    Lazy + best-effort: if Redis is down, the decoder falls back to making the
    Google call directly (still wrapped by retries / pacing), so a Redis
    outage degrades gracefully rather than killing the crawl.
    """
    global _redis_client
    if _redis_client is None:
        try:
            _redis_client = redis.Redis.from_url(
                settings.redis_url, socket_timeout=2, socket_connect_timeout=2
            )
            _redis_client.ping()
        except Exception as exc:  # noqa: BLE001
            logger.warning("fetcher: Redis unreachable (%s) — decoder cache disabled", exc)
            _redis_client = None
    return _redis_client


def _gnews_cache_key(url: str) -> str:
    return f"gnews:url:{hashlib.sha1(url.encode('utf-8')).hexdigest()}"


def _decode_google_news_url(url: str) -> str | None:
    """Resolve a ``news.google.com/rss/articles/...`` URL to the publisher URL.

    Google News' RSS Search feed wraps every link in an opaque base64 path that
    only Google's internal batchexecute endpoint can decode. The
    ``googlenewsdecoder`` library performs that call and returns the actual
    publisher URL. Returns ``None`` on any failure so callers can fall back to
    the original URL (and ultimately to the RSS snippet).

    Results are cached in Redis with a 30-day TTL (1 hour for failures), so a
    given redirect URL is only ever sent to Google's resolver ONCE across the
    whole worker fleet — both saves API hits and dramatically reduces the
    chance of triggering Google's automated-query block.
    """
    client = _redis()
    key = _gnews_cache_key(url)
    if client is not None:
        try:
            cached = client.get(key)
        except Exception as exc:  # noqa: BLE001
            logger.warning("fetcher: cache read failed (%s)", exc)
            cached = None
        if cached is not None:
            value = cached.decode() if isinstance(cached, bytes) else cached
            return value or None  # empty string = previously failed decode

    try:
        from googlenewsdecoder import gnewsdecoder
    except ImportError:
        logger.warning("googlenewsdecoder not installed — cannot resolve %s", url)
        return None

    # Pace before hitting Google's resolver — this endpoint is the single
    # biggest bot-trigger in our pipeline.
    human_pause()
    maybe_macro_pause(scope="google")

    try:
        result = gnewsdecoder(url, interval=1)
    except Exception as exc:  # noqa: BLE001
        logger.warning("googlenewsdecoder raised for %s: %s", url, exc)
        if client is not None:
            try:
                client.setex(key, _GNEWS_CACHE_FAIL_TTL, "")
            except Exception:  # noqa: BLE001
                pass
        return None

    if not isinstance(result, dict) or not result.get("status"):
        logger.info(
            "googlenewsdecoder could not resolve %s: %s",
            url,
            (result or {}).get("message") if isinstance(result, dict) else result,
        )
        if client is not None:
            try:
                client.setex(key, _GNEWS_CACHE_FAIL_TTL, "")
            except Exception:  # noqa: BLE001
                pass
        return None

    decoded = result.get("decoded_url")
    if not decoded or not isinstance(decoded, str) or not decoded.startswith("http"):
        if client is not None:
            try:
                client.setex(key, _GNEWS_CACHE_FAIL_TTL, "")
            except Exception:  # noqa: BLE001
                pass
        return None

    if client is not None:
        try:
            client.setex(key, _GNEWS_CACHE_OK_TTL, decoded)
        except Exception:  # noqa: BLE001
            pass
    return decoded


def resolve_url(url: str) -> str:
    """Unwrap Google redirect / Google News links to the real publisher URL.

    Two wrappers are handled:

    * ``https://www.google.com/url?...&url=<real>`` — Google Alerts style.
    * ``https://news.google.com/rss/articles/CBM...`` — Google News RSS,
      decoded via the batchexecute endpoint.
    """
    try:
        parsed = urlparse(url)
        host = parsed.netloc.lower()
        if host.endswith("google.com") and parsed.path == "/url":
            qs = parse_qs(parsed.query)
            target = qs.get("url") or qs.get("q")
            if target and target[0].startswith("http"):
                return target[0]
        if host == "news.google.com" and parsed.path.startswith(
            ("/rss/articles/", "/articles/")
        ):
            decoded = _decode_google_news_url(url)
            if decoded:
                return decoded
    except Exception:  # noqa: BLE001 - never let URL parsing kill a crawl
        pass
    return url


def _extract_pdf_text(body: bytes) -> tuple[str, int]:
    """Extract text from PDF bytes via pymupdf. Returns ``(text, word_count)``.

    Many regulator documents (FDA/EMA) and IR ``static-files`` are PDFs that the
    HTML parser can't read. Caps pages + length to bound cost. Returns
    ``("", 0)`` if pymupdf isn't installed or the bytes aren't a real PDF.
    """
    try:
        import fitz  # PyMuPDF
    except ImportError:
        logger.warning("pymupdf not installed — cannot extract PDF text")
        return "", 0
    try:
        doc = fitz.open(stream=body, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        logger.warning("pymupdf could not open PDF (%s)", exc)
        return "", 0
    parts: list[str] = []
    try:
        for i, page in enumerate(doc):
            if i >= 40:  # bound long regulatory PDFs
                break
            parts.append(page.get_text())
    finally:
        doc.close()
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(parts)).strip()[:40000]
    wc = len(text.split())
    # OCR fallback: a SCANNED / image-only PDF (some FDA signed approval letters, foreign-agency
    # documents) has no text layer, so pymupdf returns ~nothing. When the text layer is
    # essentially empty, re-run the pages through Tesseract (PyMuPDF's built-in OCR). Graceful
    # no-op if Tesseract isn't installed in the image — we keep the (empty) text-layer result.
    if wc < _PDF_MIN_WORDS:
        ocr_text, ocr_wc = _ocr_pdf_text(body)
        if ocr_wc > wc:
            logger.info("PDF OCR recovered %d words from a scanned document", ocr_wc)
            return ocr_text, ocr_wc
    return text, wc


# Below this the PDF text layer is treated as absent (scanned) and the OCR fallback runs.
_PDF_MIN_WORDS = 25
# OCR is far more expensive than a text-layer read — bound it harder.
_OCR_MAX_PAGES = 15
_ocr_unavailable = False  # log the "tesseract missing" warning once, then stay quiet


def _ocr_pdf_text(body: bytes) -> tuple[str, int]:
    """OCR a scanned / image-only PDF via PyMuPDF's Tesseract integration. Returns ``("", 0)``
    (logging once) when Tesseract isn't available, so the pipeline degrades to the empty
    text-layer result instead of failing. Bounded to the first pages to cap cost."""
    global _ocr_unavailable
    if _ocr_unavailable:
        return "", 0
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return "", 0
    try:
        doc = fitz.open(stream=body, filetype="pdf")
    except Exception:  # noqa: BLE001
        return "", 0
    parts: list[str] = []
    try:
        for i, page in enumerate(doc):
            if i >= _OCR_MAX_PAGES:
                break
            try:
                tp = page.get_textpage_ocr(flags=0, dpi=200, full=True)
                parts.append(page.get_text(textpage=tp) or "")
            except Exception as exc:  # noqa: BLE001 — tesseract missing / OCR error
                _ocr_unavailable = True
                logger.warning(
                    "PDF OCR unavailable (%s) — install tesseract-ocr to read scanned PDFs", exc
                )
                return "", 0
    finally:
        doc.close()
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(parts)).strip()[:40000]
    return text, len(text.split())


def _density_extract(html: str) -> tuple[str, str, int]:
    """Boilerplate-stripped, density-based body extraction. ``(title, text, wc)``.

    Fallback for pages trafilatura under-extracts — chiefly IR-platform SPAs
    (Q4 / Irwin / Drupal newsrooms used by Madrigal, Arrowhead, Viking, Corcept,
    Regeneron, …). Strips nav/header/footer/aside, then picks the element whose
    paragraph text is largest and isn't link-dominated (which would be a menu).
    """
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return "", "", 0
    soup = BeautifulSoup(html, "html.parser")
    title_el = soup.find("h1") or soup.find("title")
    title = title_el.get_text(" ", strip=True)[:300] if title_el else ""
    for tag in soup(
        ["nav", "header", "footer", "aside", "script", "style", "form",
         "button", "noscript", "svg"]
    ):
        tag.decompose()
    best_text, best_len = "", 0
    for el in soup.find_all(["div", "article", "section", "main"]):
        paras = el.find_all("p")
        if len(paras) < 2:
            continue
        # Skip link-dominated blocks (menus, related-article rails).
        if len(el.find_all("a")) > len(paras) * 2:
            continue
        txt = " ".join(p.get_text(" ", strip=True) for p in paras)
        if len(txt) > best_len:
            best_len, best_text = len(txt), txt
    best_text = re.sub(r"\s+", " ", best_text).strip()[:40000]
    return title, best_text, len(best_text.split())


def _is_google_news_article_url(url: str) -> bool:
    """True for unresolved ``news.google.com/rss/articles/...`` links."""
    try:
        parsed = urlparse(url)
        return parsed.netloc.lower() == "news.google.com" and parsed.path.startswith(
            ("/rss/articles/", "/articles/")
        )
    except Exception:  # noqa: BLE001
        return False


def fetch_and_extract(url: str, *, pace: bool = True) -> dict | None:
    """Fetch one article and extract its full text via the stealth fetcher.

    Returns a dict with keys ``text, title, method, quality, word_count,
    language, http_status, final_url`` — or ``None`` when the page cannot be
    reached at all. A reachable-but-blocked/paywalled page returns a dict with
    an empty body so the caller can fall back to the feed snippet.

    The fetch escalates HTTP → stealth browser → proxied browser inside
    :func:`crawler.stealth_fetcher.stealth_fetch`, so a spoofed Chrome
    fingerprint (and, when needed, a real JS-running browser) replaces the old
    bot-flagged ``httpx`` call.

    ``pace`` adds the human-pacing sleeps used by the background crawl. Set it
    ``False`` for an on-demand, user-triggered single fetch (no burst to hide,
    and the user is waiting) — the stealth fingerprint still protects us.
    """
    real_url = resolve_url(url)
    # A Google News link the decoder couldn't resolve needs a real browser to
    # follow its JS redirect to the publisher — skip the cheap HTTP tier.
    force_browser = _is_google_news_article_url(real_url)

    # Pace before the hit; count it under the matching macro-rate budget.
    if pace:
        human_pause()
        maybe_macro_pause(scope="google" if force_browser else "publisher")

    result = stealth_fetch(real_url, force_browser=force_browser)

    base = {
        "text": "",
        "title": "",
        "method": "failed",
        "quality": 0.0,
        "word_count": 0,
        "language": None,
        "http_status": result.status or None,
        "final_url": result.final_url or real_url,
    }

    # Never reached the server at all — let the caller keep the RSS snippet.
    if not result.status and not result.html and not result.body:
        logger.warning("article fetch failed for %s: %s", real_url, result.error)
        return None

    # PDF (regulator docs / IR static-files) — extract with pymupdf, no HTML parse.
    if result.is_pdf and result.body:
        text, wc = _extract_pdf_text(result.body)
        if wc >= _MIN_RENDER_WORDS:
            base.update(text=text, title="", method="pdf", quality=0.6, word_count=wc)
        return base

    parsed = _parser.extract(result.html, result.final_url or real_url) if result.ok else None

    # Thin HTTP extraction usually means a JS-rendered article: the HTTP tier got
    # a 200 shell with no body text, so trafilatura found nothing. Re-fetch with
    # the real browser so it sees the rendered DOM, and keep whichever is richer.
    if (
        (parsed is None or parsed.word_count < _MIN_RENDER_WORDS)
        and result.tier == "http"
        and not force_browser
    ):
        rendered = stealth_fetch(real_url, force_browser=True)
        if rendered.ok:
            rparsed = _parser.extract(rendered.html, rendered.final_url or real_url)
            if rparsed.word_count > (parsed.word_count if parsed else 0):
                result, parsed = rendered, rparsed
                base["http_status"] = result.status or None
                base["final_url"] = result.final_url or real_url

    # Density fallback for pages trafilatura under-extracts (IR-platform SPAs
    # like Q4 / Irwin / Drupal newsrooms). Only used when the parser is thin.
    cur_wc = parsed.word_count if parsed else 0
    if cur_wc < _MIN_RENDER_WORDS and result.html:
        d_title, d_text, d_wc = _density_extract(result.html)
        if d_wc > cur_wc and d_wc >= _MIN_RENDER_WORDS:
            base.update(
                text=d_text,
                title=(parsed.title if parsed else "") or d_title,
                method="density",
                quality=0.5,
                word_count=d_wc,
                language=(parsed.language if parsed else None),
                date=(parsed.date if parsed else None),
            )
            return base

    # Reachable but blocked / paywalled / unparseable — snippet fallback.
    if parsed is None:
        return base

    base.update(
        text=parsed.text,
        title=parsed.title,
        method=parsed.extraction_method,
        quality=parsed.quality_score,
        word_count=parsed.word_count,
        language=parsed.language,
        date=parsed.date,   # article-page published date (for recency verification)
    )
    return base
