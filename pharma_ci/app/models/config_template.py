"""Config-as-Template store (P3-A1') — the disease-class config template.

ONE row per disease-class (``class_key``), a schemaless ``payload`` JSONB holding the default for
EVERY templatable config object (keys: ``keyword_rules``, ``alert_criteria``, ``competition_groups``,
``alert_filter``, ``filter_config``, ``views``). A feed (therapy_area) points at a class via
``therapy_areas.config_template_key`` and INHERITS the payload; it stores only sparse OVERRIDES where
it deviates. ``effective = template ⊕ overrides`` (``app/config_resolver.py``). Classes form an
inheritance DAG via ``parent_class_key`` (e.g. ``oncology`` → ``oncology-solid-tumor`` → …).

At 3,000 indications mapped onto ~30-80 classes this table holds TENS of rows, not the ~2M-row
dense per-feed config plane it replaces; onboarding #3,001 adds ZERO rows here (reuses a class).

SCHEMA OWNED BY PHASE 0 (``scripts/create_config_templates_table.py`` + ``add_config_template_is_default.py``);
per r9-buildorder-supersession.md §3 D6 this is the ORM MODEL ONLY — it must NEVER re-create the
table (no ``create_all`` of a divergent column set). ``parent_class_key`` is a plain column (the DB
owns the self-FK), matching the ``therapy_area.py`` convention (keeps a stray ``create_all`` from
resolving constraints against unmapped tables).
"""
from __future__ import annotations

from sqlalchemy import Boolean, Column, DateTime, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class ConfigTemplate(Base):
    """One disease-class config template; a feed inherits its payload + applies sparse overrides."""

    __tablename__ = "config_templates"

    class_key = Column(String(64), primary_key=True)
    # The parent class in the inheritance DAG (DB-enforced self-FK ON DELETE SET NULL); a child
    # class's payload holds only its deltas from the parent (P3-A3 chain walk folds root→leaf).
    parent_class_key = Column(String(64), nullable=True, index=True)
    label = Column(String(255), nullable=False)
    # The single document of class defaults for every templatable object kind (JSONB so a new
    # templatable kind never needs a migration — same rationale as FeedView.criteria).
    payload = Column(JSONB, nullable=False, server_default="{}")
    # Bumped on every template write (P3-A5); the resolver caches by (class_key, max chain version)
    # so an edit auto-invalidates all inheritors on next read.
    version = Column(Integer, nullable=False, server_default="1")
    is_default = Column(Boolean, nullable=False, server_default="false")
    # The disease-CLASS term this template represents (MONDO/ontology). Lets a feed inherit its class
    # from its ontology position (P3-A6 class_taxonomy). Nullable col owned by
    # add_config_template_ontology_link.py; bound once MONDO data is ingested.
    ontology_term_id = Column(PGUUID(as_uuid=True), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return f"<ConfigTemplate {self.class_key!r} parent={self.parent_class_key!r} v{self.version}>"
