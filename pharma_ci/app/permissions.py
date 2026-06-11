"""Canonical catalogue of per-account permission keys.

A `member` user is granted a subset of these keys (stored on
``User.permissions``); an `admin` implicitly has all of them. Each key gates a
specific *configuration / edit* surface — the corresponding write endpoints
enforce it via ``app.dependencies.require_permission`` and the frontend hides
the matching UI via its ``can()`` helper.

View/consume features (reading feeds, articles, dashboards, running a summary)
are intentionally NOT listed here — every authenticated user gets those.
"""
from __future__ import annotations

# key -> human-readable label shown in the Admin panel's permission matrix.
PERMISSION_LABELS: dict[str, str] = {
    "config.ai_models": "Change AI provider / model / API keys",
    "config.sources": "Add, edit, pause or crawl sources",
    "config.keywords": "Manage keyword rules",
    "config.alert_criteria": "Manage alert criteria & competition groups",
    "config.filters": "Manage include/exclude filters",
    "config.allowlist": "Manage the trusted-source allowlist",
    "config.recipients": "Manage alert email recipients",
    "content.templates": "Create/edit summary & humanization templates",
    "content.backgrounds": "Create/edit drug backgrounds & doc overrides",
    "config.workflows": "Create & manage automated workflows (digests)",
    "config.entity_resolution": "Decide entity-resolution queue items (merge / new / skip)",
}

# Stable ordered list of every permission key.
ALL_PERMISSIONS: list[str] = list(PERMISSION_LABELS.keys())


def sanitize(keys: list[str] | None) -> list[str]:
    """Drop unknown keys and de-duplicate while preserving catalogue order."""
    incoming = set(keys or [])
    return [k for k in ALL_PERMISSIONS if k in incoming]
