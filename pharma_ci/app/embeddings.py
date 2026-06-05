"""Text embeddings — for semantic search and Level-3 semantic dedup.

Uses OpenAI's ``text-embedding-3-small`` at **1024 dimensions** to match the
``article_embeddings.embedding`` ``vector(1024)`` column. The model is
env-configurable (``EMBEDDING_MODEL``).

DEGRADES GRACEFULLY. ``embed_text`` returns ``None`` on any failure (no key,
API error) — callers simply skip semantic dedup / search for that article;
the rest of the pipeline is unaffected.
"""
from __future__ import annotations

import logging

from app.config import settings

logger = logging.getLogger(__name__)

# Must equal the article_embeddings.embedding column dimension.
EMBED_DIM = 1024
# A real OpenAI key is far longer than this.
_MIN_KEY_LEN = 20
# Cap embedding input — titles + cleaned text are short, this just bounds cost.
_MAX_CHARS = 8000

_client = None


def embeddings_enabled() -> bool:
    """True only when a plausibly-real OpenAI key is configured."""
    return len((settings.openai_api_key or "").strip()) >= _MIN_KEY_LEN


def _get_client():
    """Lazily build the OpenAI client (import never required at module load)."""
    global _client
    if _client is None:
        from openai import OpenAI

        _client = OpenAI(api_key=settings.openai_api_key)
    return _client


def embed_text(text: str) -> list[float] | None:
    """Return a 1024-dim embedding for ``text``, or ``None`` on any failure."""
    if not embeddings_enabled():
        return None
    text = (text or "").strip()
    if not text:
        return None
    try:
        resp = _get_client().embeddings.create(
            model=settings.embedding_model,
            input=text[:_MAX_CHARS],
            dimensions=EMBED_DIM,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("embed_text failed: %s", exc)
        return None
    vector = list(resp.data[0].embedding)
    if len(vector) != EMBED_DIM:
        logger.warning(
            "embed_text: unexpected dimension %d (want %d) — dropping",
            len(vector), EMBED_DIM,
        )
        return None
    return vector
