"""Phase 0 (scaling plan) — create the quality substrate: 8 tables, one script.

The feed-quality / gold-label / judge-calibration / class-anchor substrate that
makes coverage quality measurable per feed at 3,000 indications:
  - feed_quality_scorecard       per-feed precision/recall/source-relevance scorecard
  - feed_gold_label              human gold labels (relevant/irrelevant) per feed/article|nct
  - feed_gold_scorecard_tenant   per-tenant + platform-global gold scorecard (M4.04)
  - feed_judge_label             LLM-judge labels per feed/article (N3.01)
  - class_judge_calibration      per-class judge calibration (M3.02)
  - judge_calibration_set        frozen calibration corpus (M3.04)
  - edge_review_pattern          pattern-level edge review (M3.07)
  - class_label_request          orphan-class human-label requests (K3.05)

Type fixes baked in:
  - ``class_label_request.article_id`` is **UUID** (R8-S3; was BIGINT) — articles.id is UUID
  - ``class_label_request.assigned_to`` FKs ``users.id`` (R8-S3 follow-up)
  - ``feed_gold_scorecard_tenant`` uses a **surrogate ``id`` PK + two partial unique
    indexes** (R10-G05) so the NULL-tenant platform-global gold row is storable
    (a NULLable column cannot sit inside a PK).

Later rounds ALTER columns onto ``feed_quality_scorecard``/``feed_gold_label``/
``feed_judge_label`` — see add_quality_*/add_judge_*/add_gold_label_tenant in
Group E (§2). ``article_id`` columns are logical refs (hypertable, no FK).

DDL source of truth: MASTER-SCHEMA.md §1.3 (Quality substrate).

Run with:  python scripts/create_quality_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    # ── feed_quality_scorecard (R1-REL) — base columns; r2/r3/r4 ALTERs in §2 ──
    """
    CREATE TABLE IF NOT EXISTS feed_quality_scorecard (
        id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        feed_key         VARCHAR(32) NOT NULL REFERENCES therapy_areas(key) ON DELETE CASCADE,
        computed_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
        window_days      INT  NOT NULL DEFAULT 30,
        n_routed         INT  NOT NULL DEFAULT 0,
        n_on_topic       INT  NOT NULL DEFAULT 0,
        precision_est    FLOAT,
        n_corpus_topic   INT  NOT NULL DEFAULT 0,
        n_reached_feed   INT  NOT NULL DEFAULT 0,
        recall_est       FLOAT,
        n_sources        INT  NOT NULL DEFAULT 0,
        n_sources_hot    INT  NOT NULL DEFAULT 0,
        source_relevance FLOAT,
        n_competitors    INT  NOT NULL DEFAULT 0,
        gold_precision   FLOAT,
        gold_recall      FLOAT,
        gold_set_size    INT  NOT NULL DEFAULT 0,
        noise_rate       FLOAT,
        quality_tier     VARCHAR(16),
        UNIQUE (feed_key, computed_at)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_fqs_feed_time ON feed_quality_scorecard (feed_key, computed_at DESC)",
    # ── feed_gold_label (G15) — tenant_id ADDED in §2 (M4.04 re-key); base here ──
    """
    CREATE TABLE IF NOT EXISTS feed_gold_label (
        id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        feed_key   VARCHAR(32) NOT NULL REFERENCES therapy_areas(key) ON DELETE CASCADE,
        article_id UUID        NULL,                             -- logical ref -> articles.id (no FK: hypertable)
        nct_id     VARCHAR(32) NULL,
        label      VARCHAR(16) NOT NULL,                         -- relevant | irrelevant
        labeled_by UUID        NULL REFERENCES users(id) ON DELETE SET NULL,
        labeled_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (feed_key, article_id),
        UNIQUE (feed_key, nct_id)
    )
    """,
    # ── feed_gold_scorecard_tenant (M4.04) — R10-G05: surrogate id PK + 2 partial uniques ──
    """
    CREATE TABLE IF NOT EXISTS feed_gold_scorecard_tenant (
        id             UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
        feed_key       VARCHAR(32) NOT NULL REFERENCES therapy_areas(key) ON DELETE CASCADE,
        tenant_id      UUID        NULL,                          -- NULL = platform-global gold (storable now)
        computed_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
        gold_precision FLOAT,
        gold_recall    FLOAT,
        gold_set_size  INT NOT NULL DEFAULT 0
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_fgst_tenant "
    "ON feed_gold_scorecard_tenant (feed_key, tenant_id, computed_at) WHERE tenant_id IS NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_fgst_global "
    "ON feed_gold_scorecard_tenant (feed_key, computed_at) WHERE tenant_id IS NULL",
    "CREATE INDEX IF NOT EXISTS ix_fgst_feed ON feed_gold_scorecard_tenant (feed_key, computed_at DESC)",
    # ── feed_judge_label (N3.01) — sample/material cols ADDED in §2 ──
    """
    CREATE TABLE IF NOT EXISTS feed_judge_label (
        id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        feed_key         VARCHAR(32) NOT NULL REFERENCES therapy_areas(key) ON DELETE CASCADE,
        article_id       UUID NOT NULL,                          -- logical ref -> articles.id (no FK: hypertable)
        sampled_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
        judge_relevant   BOOLEAN,
        judge_confidence FLOAT,
        judge_reason     TEXT,
        judge_model      VARCHAR(64),
        prompt_version   VARCHAR(16),
        routed_on_topic  BOOLEAN,
        gold_agrees      BOOLEAN,
        UNIQUE (feed_key, article_id, prompt_version)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_fjl_feed_time ON feed_judge_label (feed_key, sampled_at DESC)",
    # ── class_judge_calibration (M3.02) ──
    """
    CREATE TABLE IF NOT EXISTS class_judge_calibration (
        id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        class_key         VARCHAR(64) NOT NULL,                  -- logical -> config_templates.class_key
        judge_model       VARCHAR(64) NOT NULL,
        prompt_version    VARCHAR(16) NOT NULL,
        computed_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
        n_gold_pairs      INT NOT NULL DEFAULT 0,
        class_calibration FLOAT,
        n_flagship_feeds  INT NOT NULL DEFAULT 0,
        UNIQUE (class_key, judge_model, prompt_version)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_cjc_class ON class_judge_calibration (class_key, judge_model, prompt_version)",
    # ── judge_calibration_set (M3.04) — article_id UUID (logical) ──
    """
    CREATE TABLE IF NOT EXISTS judge_calibration_set (
        id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        class_key        VARCHAR(64) NOT NULL,
        feed_key         VARCHAR(32) NOT NULL,
        article_id       UUID NOT NULL,                          -- logical ref -> articles.id
        frozen_title     TEXT NOT NULL,
        frozen_text      TEXT NOT NULL,
        human_label      VARCHAR(16) NOT NULL,                   -- relevant | irrelevant
        materiality_band VARCHAR(8),
        added_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (feed_key, article_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_jcs_class ON judge_calibration_set (class_key)",
    # ── edge_review_pattern (M3.07) ──
    """
    CREATE TABLE IF NOT EXISTS edge_review_pattern (
        id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        class_key   VARCHAR(64)  NOT NULL,
        pattern_key VARCHAR(128) NOT NULL,                       -- the edge-shape signature
        verdict     VARCHAR(16)  NOT NULL,                       -- confirmed | rejected
        reviewed_by UUID NULL REFERENCES users(id) ON DELETE SET NULL,
        expires_at  TIMESTAMPTZ NULL,
        created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (class_key, pattern_key)
    )
    """,
    # ── class_label_request (K3.05) — R8-S3: article_id UUID + feed_key real FK ──
    """
    CREATE TABLE IF NOT EXISTS class_label_request (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        class_key    VARCHAR(64) NOT NULL,
        article_id   UUID        NOT NULL,                       -- R8-S3: was BIGINT; articles.id is UUID
        feed_key     VARCHAR(32) NOT NULL REFERENCES therapy_areas(key) ON DELETE CASCADE,
        reason       VARCHAR(32) NOT NULL DEFAULT 'orphan_class_anchor',
        status       VARCHAR(16) NOT NULL DEFAULT 'pending',     -- pending|labeled|skipped
        assigned_to  UUID        NULL REFERENCES users(id) ON DELETE SET NULL,
        requested_at TIMESTAMPTZ DEFAULT now(),
        sla_at       TIMESTAMPTZ NULL,
        UNIQUE (class_key, article_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_clr_status ON class_label_request (status, class_key)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_quality_tables: ensured 8 quality tables exist (+indexes).")


if __name__ == "__main__":
    apply()
