"""Alert-template registry — reads the markdown templates in ``/app/templates``.

Every category template (``press-release.md``, ``clinical-readout.md`` …) and
every humanization template (``humanization/*.md``) is a markdown file with a
YAML frontmatter block. The body after the frontmatter is the LLM system
prompt; the frontmatter carries ``id`` / ``label`` / ``type``. This module
parses them once at process start and exposes simple lookups.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

# In the docker-compose stack the host's ./TEMPLATES is mounted read-only at
# /app/templates. The fallback resolves to the same path during local CLI use.
_DEFAULT_TEMPLATES_DIR = Path(
    os.environ.get("ALERT_TEMPLATES_DIR", "/app/templates")
).resolve()


@dataclass(frozen=True)
class AlertTemplate:
    """One parsed template — its identity plus the system prompt body."""

    id: str
    label: str
    kind: str  # 'category' or 'humanization'
    order: int
    system_prompt: str
    metadata: dict


# Filled by ``_load_all`` on first access.
_TEMPLATES: dict[str, AlertTemplate] = {}
_BY_KIND: dict[str, list[AlertTemplate]] = {"category": [], "humanization": []}

# Maps the LLM event_type field to a category template id (must match the
# ``id:`` field in the template's YAML frontmatter, not the filename).
# ``other`` and anything unrecognised fall back to PressRelease.
_EVENT_TYPE_TO_TEMPLATE_ID = {
    "regulatory_approval": "FDA",
    "regulatory_action": "FDA",
    "safety_signal": "FDA",
    "clinical_readout": "Clinical",
    "trial_update": "Clinical",
    "pipeline_update": "PressRelease",
    "ma_licensing": "General",
    "commercial_launch": "CommercialLaunch",
    # CI Scientists Live event-capture types → real TEMPLATES frontmatter ids
    # (earnings-call.md id=Earnings, conference-news.md id=Conference) so "Run CI
    # Skill" produces a branded .docx from a shipped call (09 §7).
    "earnings_call": "Earnings",
    "investor_conference": "Conference",
    "medical_congress": "Conference",
    "kol_webinar": "Conference",
    "other": "PressRelease",
}

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)


def _parse_template(path: Path, kind: str) -> AlertTemplate | None:
    """Parse one .md file into an AlertTemplate. Returns None on failure."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("alert_templates: cannot read %s: %s", path, exc)
        return None

    match = _FRONTMATTER_RE.match(text)
    if not match:
        logger.warning("alert_templates: %s missing YAML frontmatter", path.name)
        return None

    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as exc:
        logger.warning("alert_templates: bad YAML in %s: %s", path.name, exc)
        return None

    template_id = meta.get("id")
    label = meta.get("label") or template_id
    if not template_id or not isinstance(template_id, str):
        logger.warning("alert_templates: %s has no id", path.name)
        return None

    body = match.group(2).strip()
    if not body:
        logger.warning("alert_templates: %s has empty body", path.name)
        return None

    return AlertTemplate(
        id=template_id,
        label=str(label),
        kind=kind,
        order=int(meta.get("order") or 99),
        system_prompt=body,
        metadata={k: v for k, v in meta.items() if k not in {"id", "label", "order"}},
    )


def _load_all(force: bool = False) -> None:
    """Scan the templates directory; populate ``_TEMPLATES`` and ``_BY_KIND``."""
    if _TEMPLATES and not force:
        return
    root = _DEFAULT_TEMPLATES_DIR
    if not root.is_dir():
        logger.warning("alert_templates: directory %s missing", root)
        return

    _TEMPLATES.clear()
    _BY_KIND["category"] = []
    _BY_KIND["humanization"] = []

    for md in sorted(root.glob("*.md")):
        tmpl = _parse_template(md, "category")
        if tmpl is None:
            continue
        _TEMPLATES[tmpl.id] = tmpl
        _BY_KIND["category"].append(tmpl)

    hum_dir = root / "humanization"
    if hum_dir.is_dir():
        for md in sorted(hum_dir.glob("*.md")):
            tmpl = _parse_template(md, "humanization")
            if tmpl is None:
                continue
            _TEMPLATES[tmpl.id] = tmpl
            _BY_KIND["humanization"].append(tmpl)

    for kind in _BY_KIND:
        _BY_KIND[kind].sort(key=lambda t: (t.order, t.label))

    logger.info(
        "alert_templates: loaded %d category + %d humanization templates from %s",
        len(_BY_KIND["category"]),
        len(_BY_KIND["humanization"]),
        root,
    )


def list_category_templates() -> list[AlertTemplate]:
    """All category templates (press release, clinical, etc.) ordered for the UI."""
    _load_all()
    return list(_BY_KIND["category"])


def list_humanization_templates() -> list[AlertTemplate]:
    """All humanization style templates (executive brief, conversational, …)."""
    _load_all()
    return list(_BY_KIND["humanization"])


def get_template(template_id: str) -> AlertTemplate | None:
    """Fetch one template by its frontmatter ``id`` field."""
    _load_all()
    return _TEMPLATES.get(template_id)


def template_for_event_type(event_type: str | None) -> AlertTemplate | None:
    """Pick the best category template for an article's classified event_type."""
    _load_all()
    key = (event_type or "other").lower()
    template_id = _EVENT_TYPE_TO_TEMPLATE_ID.get(key, "PressRelease")
    tmpl = _TEMPLATES.get(template_id)
    if tmpl is None and _BY_KIND["category"]:
        # Fallback to first available category template so the API never
        # 500s just because PressRelease.md got renamed.
        tmpl = _BY_KIND["category"][0]
    return tmpl
