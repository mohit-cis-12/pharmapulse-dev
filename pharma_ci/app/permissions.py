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

from app.models.user import UserRole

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
    # Approving an alert EDITS its subject/body and then SENDS it to the feed's
    # recipient list -- the only member-reachable action whose effect leaves the firm.
    # It was gated by nothing at all.
    "content.review": "Approve, edit or reject alerts in the review queue (sends email)",
    # CI Scientists Live — action permissions (DOCS 18 §4 gate 3).
    "live.manage": "Schedule & manage live event captures",
    "live.ship": "Ship a captured live event into the news feed",
}

# Section-visibility keys — one per top-nav tab. Unlike the config keys above
# (which ADD edit power), these RESTRICT which sections a member can see.
#
# Semantics (see the frontend `canViewSection`): a member sees a section iff the
# matching ``view.*`` key is in their permissions — EXCEPT a member with NO
# ``view.*`` key at all sees EVERY section (the backward-compatible "full
# access" default; new members and pre-existing accounts are unrestricted).
# Admins always see all sections. So to restrict someone to "News only", the
# admin grants exactly ``view.news``.
SECTION_LABELS: dict[str, str] = {
    "view.brief": "Brief",
    "view.news": "News",
    "view.summarize": "Summarize",
    "view.competitors": "Competitors",
    "view.intelligence": "Intelligence",
    "view.agent": "Agent",
    "view.workflow": "Workflow",
    "view.liveevents": "Live Events",
    # Console had no key of its own. Access was decided by an inverted rule -- "admin, or
    # a member nobody has restricted" -- so "News plus Console" was not expressible, and
    # restricting a member to News silently handed them the Console tab.
    "view.pipeline": "Console",
}

# Stable ordered list of section keys.
SECTION_KEYS: list[str] = list(SECTION_LABELS.keys())

# Both edit permissions and section toggles are stored on ``User.permissions``
# and must survive ``sanitize()``, so the combined catalogue drives it.
ALL_LABELS: dict[str, str] = {**PERMISSION_LABELS, **SECTION_LABELS}

# Stable ordered list of every storable key (edit permissions + section keys).
ALL_PERMISSIONS: list[str] = list(ALL_LABELS.keys())


def sanitize(keys: list[str] | None) -> list[str]:
    """Drop unknown keys and de-duplicate while preserving catalogue order."""
    incoming = set(keys or [])
    return [k for k in ALL_PERMISSIONS if k in incoming]


def can_view_section(user, section: str) -> bool:
    """Whether ``user`` may see ``section`` (the bare name, e.g. ``news``).

    The single definition of the rule, so the backend cannot drift from the frontend's
    ``canViewSection``. Order matters:

      1. admin            -> always
      2. NO ``view.*`` keys at all -> always (the back-compat full-access default; this is
         every account that predates section restrictions, so it must stay first)
      3. otherwise        -> only the listed sections
    """
    if getattr(user, "role", None) == UserRole.admin:
        return True
    keys = [k for k in (getattr(user, "permissions", None) or []) if k.startswith("view.")]
    if not keys:
        return True
    return f"view.{section}" in keys
