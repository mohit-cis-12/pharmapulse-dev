"""Text embeddings — for semantic search and Level-3 semantic dedup.

Provider is selectable from the AI Settings page (the ``embeddings`` profile in
``ai_model_configs``), or via ``EMBEDDING_PROVIDER``:

* **ollama** — local, keyless, offline. Serves ``bge-m3`` (BAAI, natively
  1024-dim, multilingual EN+ZH) over its OpenAI-compatible API at
  ``settings.ollama_base_url`` (the in-stack ``ollama`` container). No API key.
* **openai** — ``text-embedding-3-small`` at 1024 dims (``dimensions`` param).
* **voyage** — ``voyage-3`` over its REST API (no SDK), requests 1024 dims.

All three must output **1024 dimensions** to match the
``article_embeddings.embedding`` ``vector(1024)`` column; a model that returns a
different width is dropped by the dimension guard.

DEGRADES GRACEFULLY. ``embed_text`` returns ``None`` on any failure (no key,
API error, wrong dim, dead local server) — callers simply skip semantic dedup /
search for that article; the rest of the pipeline is unaffected.
"""
from __future__ import annotations

import json
import logging
import urllib.request

from app.config import settings

logger = logging.getLogger(__name__)

# Must equal the article_embeddings.embedding column dimension.
EMBED_DIM = 1024
# A real cloud key is far longer than this.
_MIN_KEY_LEN = 20
# Cap embedding input — titles + cleaned text are short, this just bounds cost.
_MAX_CHARS = 8000

_VOYAGE_URL = "https://api.voyageai.com/v1/embeddings"

# Cache OpenAI-SDK clients by (api-key, base_url) so a key/endpoint change (from
# the settings page) is picked up without a restart but we don't rebuild the
# client every call. The base_url varies (None for OpenAI, the Ollama URL for the
# local server), so it MUST be part of the cache key.
_openai_clients: dict[tuple, object] = {}


def _resolve() -> tuple[str, str, str, str]:
    """Return the active ``(provider, model, api_key, endpoint)`` for embeddings.

    Reads the ``embeddings`` profile (AI Settings page) live, falling back to
    the environment defaults and to the matching provider key/endpoint when the
    profile leaves them blank.
    """
    provider = (settings.embedding_provider or "openai").strip().lower()
    model, key, endpoint = "", "", ""
    try:
        from app.llm import resolve_profile

        cfg = resolve_profile("embeddings")
        provider = (cfg.get("provider") or provider or "openai").strip().lower()
        model = (cfg.get("model") or "").strip()
        key = (cfg.get("api_key") or "").strip()
        endpoint = (cfg.get("endpoint") or "").strip()
    except Exception as exc:  # noqa: BLE001 — never let config lookup break embedding
        logger.warning("embeddings: profile resolve failed (%s) — using env defaults", exc)

    # Provider-specific defaults for anything the profile left blank.
    if provider == "ollama":
        model = model or settings.ollama_embedding_model
        endpoint = endpoint or settings.ollama_base_url
        key = key or "ollama"  # local server needs no key; SDK wants a non-empty str
    elif provider == "voyage":
        model = model or settings.voyage_model
        key = key or settings.voyage_api_key or ""
    else:  # openai (and any OpenAI-compatible host via a custom endpoint)
        model = model or settings.embedding_model
        key = key or settings.openai_api_key or ""
    return provider, model, key.strip(), endpoint.strip()


def embeddings_enabled() -> bool:
    """True when the active embeddings provider is usable.

    Ollama is local and keyless — always "enabled" (a dead server just yields
    ``None`` per call). Cloud providers need a plausibly-real key. NOTE: this is
    a *config* check, not a liveness check — callers that must not act on a
    false-green (e.g. the dedup backfill) should also probe ``embed_text`` once.
    """
    provider, _, key, _ = _resolve()
    if provider == "ollama":
        return True
    return len(key) >= _MIN_KEY_LEN


def active_model_name() -> str:
    """``provider:model`` tag to stamp on ArticleEmbedding rows (provenance).

    Recording the ACTUAL provider+model (not a hardcoded constant) makes rows
    attributable and a future provider cutover detectable — vectors from two
    providers must never be compared, so the tag is the audit trail.
    """
    provider, model, _, _ = _resolve()
    return f"{provider}:{model}"[:100]


def _openai_embed(
    text: str, model: str, key: str, *, base_url: str | None = None, pass_dims: bool = True
) -> list[float]:
    """Embed via the OpenAI SDK. Reused for the local Ollama server by pointing
    ``base_url`` at it (OpenAI-compatible) and skipping the ``dimensions`` param
    (Ollama models emit their native width — bge-m3 is 1024)."""
    cache_key = (key, base_url)
    client = _openai_clients.get(cache_key)
    if client is None:
        from openai import OpenAI

        client = OpenAI(api_key=key or "not-needed", base_url=base_url or None)
        _openai_clients[cache_key] = client
    kwargs = {"model": model, "input": text}
    if pass_dims:
        kwargs["dimensions"] = EMBED_DIM
    resp = client.embeddings.create(**kwargs)
    return list(resp.data[0].embedding)


def _voyage_embed(text: str, model: str, key: str) -> list[float]:
    """Call the Voyage REST embeddings API (no SDK dependency). Requests 1024-dim
    explicitly so a model with a different native width (voyage-3-large/3.5)
    still returns the column width instead of being dropped by the dim guard."""
    body = json.dumps(
        {"input": [text], "model": model, "output_dimension": EMBED_DIM}
    ).encode("utf-8")
    req = urllib.request.Request(
        _VOYAGE_URL,
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 — fixed trusted host
        data = json.loads(r.read())
    return list(data["data"][0]["embedding"])


def embed_text(text: str) -> list[float] | None:
    """Return a 1024-dim embedding for ``text``, or ``None`` on any failure."""
    provider, model, key, endpoint = _resolve()
    # Cloud providers require a real key; Ollama is keyless (local).
    if provider != "ollama" and len(key) < _MIN_KEY_LEN:
        return None
    text = (text or "").strip()
    if not text:
        return None
    try:
        if provider == "voyage":
            vector = _voyage_embed(text[:_MAX_CHARS], model, key)
        elif provider == "ollama":
            vector = _openai_embed(
                text[:_MAX_CHARS], model, key,
                base_url=endpoint or settings.ollama_base_url, pass_dims=False,
            )
        else:
            vector = _openai_embed(
                text[:_MAX_CHARS], model, key, base_url=endpoint or None, pass_dims=True,
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("embed_text failed (provider=%s model=%s): %s", provider, model, exc)
        return None
    if not vector or len(vector) != EMBED_DIM:
        logger.warning(
            "embed_text: unexpected dimension %d (want %d) from %s/%s — dropping",
            len(vector or []), EMBED_DIM, provider, model,
        )
        return None
    return vector
