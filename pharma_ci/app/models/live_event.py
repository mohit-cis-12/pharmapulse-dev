"""CI Scientists Live — event-capture ORM models (DOCS 04 §2; artifact JSONB
shapes are authoritative in 17 §6).

Eight tables model a scheduled live event (earnings call / investor conference /
medical congress / KOL webinar) and one capture session of it: audio-chunk
bookkeeping, transcript segments, captured slides, analyst markers, the
structured artifact, and the ship log.

Two platform rules honored throughout (01-audit §3):
* ``articles`` is a TimescaleDB hypertable ⇒ any ``article_id`` here is a
  LOGICAL link with **no ForeignKey** (same as ``trial_changes.article_id``).
* feed keys are validated against ``therapy_areas.key`` in the app layer, not by
  a DB FK (keeps onboarding reversible).
"""
from __future__ import annotations

import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
# Aliased: a LiveTranscriptSegment column is named `text`, which would shadow
# sqlalchemy's text() inside that class body.
from sqlalchemy.sql import func
from sqlalchemy.sql import text as sa_text

from app.database import Base

# UUID primary key that works whether a row is created via the ORM (Python-side
# uuid4) or raw SQL (server-side gen_random_uuid — a core PG13+ builtin on the
# timescaledb-ha:pg16 image, so NO pgcrypto extension is needed; 18 §8).
_UUID_PK = dict(primary_key=True, default=uuid.uuid4,
                server_default=sa_text("gen_random_uuid()"))


class LiveEvent(Base):
    """A scheduled thing to capture — one row per earnings call / session."""

    __tablename__ = "live_events"
    __table_args__ = (
        Index("ix_live_events_starts_at", "starts_at"),
        Index("ix_live_events_status", "status"),
    )

    id = Column(PGUUID(as_uuid=True), **_UUID_PK)
    title = Column(Text, nullable=False)
    company = Column(String(256), nullable=True)
    ticker = Column(String(16), nullable=True)
    # earnings_call | investor_conference | medical_congress | kol_webinar | rd_day | other
    event_type = Column(String(32), nullable=False, server_default=sa_text("'earnings_call'"))
    # validated against therapy_areas.key in the app layer (no DB FK — reversible)
    feed_keys = Column(ARRAY(Text), nullable=False)
    starts_at = Column(DateTime(timezone=True), nullable=False)          # stored UTC
    timezone = Column(String(64), nullable=False, server_default=sa_text("'Asia/Kolkata'"))
    duration_min = Column(Integer, nullable=False, server_default=sa_text("60"))
    webcast_url = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    # scheduled | live | processing | ready | shipped | cancelled | archived
    status = Column(String(16), nullable=False, server_default=sa_text("'scheduled'"))
    # {keep_video, slide_capture, asr_model_live?, asr_model_final?, consent_ack,
    #  asr_engine?}  -- asr_engine = per-event transcription-engine override
    #  (gemini|openai|groq|faster_whisper; 17 §4.2). NO force_local key: force-
    #  local/no-egress is DERIVED from event_type=='medical_congress' OR
    #  embargo_at IS NOT NULL (17 §4.2 #1).
    config = Column(JSONB, nullable=False, default=dict, server_default=sa_text("'{}'"))
    embargo_at = Column(DateTime(timezone=True), nullable=True)          # congress alignment
    catalyst_id = Column(PGUUID(as_uuid=True), nullable=True)            # logical link to catalysts (§6)
    article_id = Column(PGUUID(as_uuid=True), nullable=True)             # logical link to shipped article (hypertable, NO FK)
    created_by = Column(PGUUID(as_uuid=True), nullable=True)             # users.id (logical)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)


class LiveSession(Base):
    """One capture run of an event (screen-share start → end)."""

    __tablename__ = "live_sessions"
    __table_args__ = (Index("ix_live_sessions_event", "event_id"),)

    id = Column(PGUUID(as_uuid=True), **_UUID_PK)
    event_id = Column(PGUUID(as_uuid=True),
                      ForeignKey("live_events.id", ondelete="CASCADE"), nullable=False)
    # recording | stalled | closed | transcribing | done | failed
    status = Column(String(16), nullable=False, server_default=sa_text("'recording'"))
    started_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    ended_at = Column(DateTime(timezone=True), nullable=True)
    capture_kind = Column(String(16), nullable=True)                    # tab | screen | window
    user_agent = Column(Text, nullable=True)
    last_seq = Column(Integer, nullable=False, server_default=sa_text("-1"))  # highest chunk seq accepted
    audio_key = Column(Text, nullable=True)                             # MinIO key of finalized audio
    video_key = Column(Text, nullable=True)                             # MinIO key of optional recording
    # {chunks, holes:[], lag_p95_ms, asr_model_live}
    stats = Column(JSONB, nullable=False, default=dict, server_default=sa_text("'{}'"))
    created_by = Column(PGUUID(as_uuid=True), nullable=True)


class LiveAudioChunk(Base):
    """Chunk bookkeeping: idempotent accept + hole detection. Raw bytes live on
    the shared ``live_media`` volume until finalize; this row is tiny."""

    __tablename__ = "live_audio_chunks"

    session_id = Column(PGUUID(as_uuid=True),
                        ForeignKey("live_sessions.id", ondelete="CASCADE"),
                        primary_key=True, nullable=False)
    seq = Column(Integer, primary_key=True, nullable=False)
    byte_len = Column(Integer, nullable=False)
    client_ts_ms = Column(BigInteger, nullable=True)                    # performance.now()-based clock
    received_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    transcribed = Column(Boolean, nullable=False, server_default=sa_text("false"))


class LiveTranscriptSegment(Base):
    """One chunk of transcript text with start/end timestamps."""

    __tablename__ = "live_transcript_segments"
    __table_args__ = (
        UniqueConstraint("session_id", "source", "idx", name="uq_live_segment"),
        Index("ix_live_segments_poll", "session_id", "source", "idx"),
    )

    id = Column(PGUUID(as_uuid=True), **_UUID_PK)
    session_id = Column(PGUUID(as_uuid=True),
                        ForeignKey("live_sessions.id", ondelete="CASCADE"), nullable=False)
    idx = Column(Integer, nullable=False)                               # monotonic per (session, source)
    t0_ms = Column(Integer, nullable=False)                             # offset from session start
    t1_ms = Column(Integer, nullable=False)
    text = Column(Text, nullable=False)
    speaker = Column(String(128), nullable=True)                        # filled by post-pass attribution
    source = Column(String(8), nullable=False, server_default=sa_text("'live'"))  # live | final
    is_final = Column(Boolean, nullable=False, server_default=sa_text("true"))
    section = Column(String(24), nullable=True)                         # prepared | qa | operator (post-pass)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class LiveSlide(Base):
    """One captured screenshot, deduplicated by perceptual hash."""

    __tablename__ = "live_slides"
    __table_args__ = (UniqueConstraint("session_id", "idx", name="uq_live_slide"),)

    id = Column(PGUUID(as_uuid=True), **_UUID_PK)
    session_id = Column(PGUUID(as_uuid=True),
                        ForeignKey("live_sessions.id", ondelete="CASCADE"), nullable=False)
    idx = Column(Integer, nullable=False)
    ts_ms = Column(Integer, nullable=False)                             # capture time offset
    phash = Column(String(24), nullable=False)                         # 64-bit dHash hex
    image_key = Column(Text, nullable=False)                           # MinIO key
    thumb_key = Column(Text, nullable=True)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    byte_len = Column(Integer, nullable=True)
    starred = Column(Boolean, nullable=False, server_default=sa_text("false"))
    hidden = Column(Boolean, nullable=False, server_default=sa_text("false"))  # excluded from artifact/sidecar
    caption = Column(Text, nullable=True)                              # editable in review
    trigger = Column(String(8), nullable=False, server_default=sa_text("'auto'"))  # auto | manual


class LiveMarker(Base):
    """An analyst-placed timestamp during the call: qa_start | star | note."""

    __tablename__ = "live_markers"

    id = Column(PGUUID(as_uuid=True), **_UUID_PK)
    session_id = Column(PGUUID(as_uuid=True),
                        ForeignKey("live_sessions.id", ondelete="CASCADE"), nullable=False)
    ts_ms = Column(Integer, nullable=False)
    kind = Column(String(16), nullable=False)                          # qa_start | star | note
    body = Column(Text, nullable=True)                                 # note text
    created_by = Column(PGUUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class LiveArtifact(Base):
    """The structured output (versioned): exec summary, sections, Q&A pairs,
    metrics, highlights, speakers, final transcript. Field shapes are
    authoritative in 17 §6 (``LIVE_ARTIFACT_SCHEMA``) — canonical time = ``t_ms``
    (integer ms offset); NO ``t_idx``/``t0_idx`` anywhere."""

    __tablename__ = "live_artifacts"
    __table_args__ = (UniqueConstraint("event_id", "version", name="uq_live_artifact_version"),)

    id = Column(PGUUID(as_uuid=True), **_UUID_PK)
    event_id = Column(PGUUID(as_uuid=True),
                      ForeignKey("live_events.id", ondelete="CASCADE"), nullable=False)
    version = Column(Integer, nullable=False, server_default=sa_text("1"))
    status = Column(String(12), nullable=False, server_default=sa_text("'draft'"))  # draft | final
    exec_summary = Column(Text, nullable=True)
    # [{id, title, kind:'operator'|'prepared'|'qa', t0_ms, t1_ms, body_md, slide_ids:[uuid]}]
    sections = Column(JSONB, nullable=False, default=list, server_default=sa_text("'[]'"))
    # [{idx, asker, asker_firm, question, answerer, answer, verbatim_quote, topics:[], assets:[], t0_ms}]
    qa_pairs = Column(JSONB, nullable=False, default=list, server_default=sa_text("'[]'"))
    # [{label, value, period, comparison, kind, quote, t_ms}]
    metrics = Column(JSONB, nullable=False, default=list, server_default=sa_text("'[]'"))
    # [{feed_key, text, why, asset, t_ms, weight}]
    highlights = Column(JSONB, nullable=False, default=list, server_default=sa_text("'[]'"))
    # [{name, role:'exec'|'analyst'|'operator', org}]
    speakers = Column(JSONB, nullable=False, default=list, server_default=sa_text("'[]'"))
    full_md = Column(Text, nullable=True)                              # assembled md = shipped cleaned_text
    llm_meta = Column(JSONB, nullable=False, default=dict, server_default=sa_text("'{}'"))  # models/tokens/durations
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)


class LiveShipLog(Base):
    """One publish action of an artifact into the news feed (ship/reship/unship)."""

    __tablename__ = "live_ship_log"
    __table_args__ = (Index("ix_live_ship_article", "article_id"),)

    id = Column(PGUUID(as_uuid=True), **_UUID_PK)
    event_id = Column(PGUUID(as_uuid=True),
                      ForeignKey("live_events.id", ondelete="CASCADE"), nullable=False)
    artifact_id = Column(PGUUID(as_uuid=True), nullable=False)
    article_id = Column(PGUUID(as_uuid=True), nullable=False)           # logical link (hypertable, NO FK)
    feed_keys = Column(ARRAY(Text), nullable=False)
    action = Column(String(12), nullable=False, server_default=sa_text("'ship'"))  # ship | reship | unship
    shipped_by = Column(PGUUID(as_uuid=True), nullable=True)
    shipped_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# Convenience list for create_all(tables=[...]) — the 8 live tables in FK order.
LIVE_EVENT_TABLES = [
    LiveEvent.__table__,
    LiveSession.__table__,
    LiveAudioChunk.__table__,
    LiveTranscriptSegment.__table__,
    LiveSlide.__table__,
    LiveMarker.__table__,
    LiveArtifact.__table__,
    LiveShipLog.__table__,
]
