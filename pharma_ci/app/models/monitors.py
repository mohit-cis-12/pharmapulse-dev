"""Saved screens + monitors (slice 3.1 — P022-S001 / P038-S001).

Four tables that turn a one-off screen into "come-to-you" intelligence:

* ``saved_screens``  — a persisted ScreenRequest (filter/sort/columns) a user
  can re-run or convert into a monitor. The saved-object pattern (feed_view).
* ``monitors``       — a saved screen + a cadence = a monitor. Carries an
  *inline copy* of the filter so deleting the source screen never breaks a
  running monitor (screen_id is a logical, FK-less reference).
* ``monitor_states`` — one snapshot per run: the result identities + the
  tracked per-key fields + a hash for fast no-change short-circuit. Diffs are
  always between two as-of snapshots (identity-based, not row-position-based).
* ``monitor_events`` — the classified deltas between consecutive snapshots
  (added / removed / field_change) — the "what changed" timeline.

``cadence`` / ``status`` / ``kind`` are strings, not DB enums, so new kinds can
be added without a migration (repo convention). Ownership follows the repo's
user-reference convention: a UUID FK to ``users.id`` (see Watchlist et al.).
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class SavedScreen(Base):
    """A user's saved screen — a named, persisted ScreenRequest (P022)."""

    __tablename__ = "saved_screens"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_user_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=False)
    entity_type = Column(String(32), nullable=False)
    filter = Column(JSONB, nullable=True)   # FilterGroup tree (None = match all)
    sort = Column(JSONB, nullable=True)     # [{field, dir}, ...]
    columns = Column(JSONB, nullable=True)  # visible-column config for the grid
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=True
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SavedScreen {self.name!r} {self.entity_type} owner={self.owner_user_id}>"


class Monitor(Base):
    """A scheduled watch: a screen re-run on a cadence, diffed run-over-run."""

    __tablename__ = "monitors"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_user_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=False)
    # Logical reference to saved_screens.id (no FK — the monitor keeps an
    # inline filter copy below, so it survives the screen's deletion).
    screen_id = Column(PGUUID(as_uuid=True), nullable=True)
    entity_type = Column(String(32), nullable=False)
    filter = Column(JSONB, nullable=True)  # inline FilterGroup copy
    cadence = Column(String(16), nullable=False, default="6h")  # hourly | 6h | daily
    channels = Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    status = Column(String(16), nullable=False, default="active", index=True)  # active | paused
    last_run_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Monitor {self.name!r} {self.entity_type} {self.cadence} {self.status}>"


class MonitorState(Base):
    """One as-of snapshot of a monitor's result set (identities + tracked fields)."""

    __tablename__ = "monitor_states"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    monitor_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    run_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Stable entity keys of the run's results (e.g. nct_ids for trials).
    result_keys = Column(JSONB, nullable=False)
    # key -> {status, phase_rank, primary_completion_date} for field-diffing.
    key_fields = Column(JSONB, nullable=False)
    # sha256 over keys + tracked fields: identical hash = no-change short-circuit.
    result_hash = Column(String(64), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<MonitorState {self.monitor_id} @{self.run_at} hash={self.result_hash[:8]}>"


class MonitorEvent(Base):
    """One classified delta between two consecutive monitor snapshots."""

    __tablename__ = "monitor_events"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    monitor_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    run_at = Column(DateTime(timezone=True), nullable=False, index=True)
    kind = Column(String(16), nullable=False)  # added | removed | field_change
    entity_key = Column(String(64), nullable=False)
    # field_change: {field, old, new, terminal?}; added/removed: last-known fields.
    detail = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<MonitorEvent {self.kind} {self.entity_key} {self.monitor_id}>"
