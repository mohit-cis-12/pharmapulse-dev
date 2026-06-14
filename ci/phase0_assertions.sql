-- Phase-0 clean-bring-up assertions (MASTER-SCHEMA.md §4).
-- Run with: psql -v ON_ERROR_STOP=1 -f ci/phase0_assertions.sql
-- Any RAISE EXCEPTION fails the gate. A fresh `down -v && up` must pass this.
\set ON_ERROR_STOP on

-- §4.4 — all 39 net-new tables exist (the literal R8-S1/S2 detector: a missing
-- table or an FK to an unseeded parent crashes the init &&-chain before this runs).
DO $$
DECLARE
  expected text[] := ARRAY[
    'config_templates','tenants','tenant_indication_grant','source_feeds','article_feeds',
    'user_indication_assignment','therapy_area_aliases','llm_usage','indication_ownership',
    'sync_cycles','indication_sync_health','backfill_runs','dr_drill_runs','compliance_erasure_log',
    'corpus_rewrite_runs','graph_build_runs','reembed_runs','pii_subjects','pii_subject_mentions',
    'export_budget','indication_retag_status','feed_quality_scorecard','feed_gold_label',
    'feed_gold_scorecard_tenant','feed_judge_label','class_judge_calibration','judge_calibration_set',
    'edge_review_pattern','class_label_request','company_web_presence','feed_fetch_state',
    'aact_sync_state','change_backfill_cursors','contract_probes','contract_probe_status',
    'artifact_sources','artifact_ingests','trial_indications','external_request_counters'];
  t text; missing text := '';
BEGIN
  IF array_length(expected,1) <> 39 THEN RAISE EXCEPTION 'expected list is % not 39', array_length(expected,1); END IF;
  FOREACH t IN ARRAY expected LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_tables WHERE schemaname='public' AND tablename=t) THEN
      missing := missing || ' ' || t;
    END IF;
  END LOOP;
  IF missing <> '' THEN RAISE EXCEPTION 'MISSING net-new tables:%', missing; END IF;
  RAISE NOTICE 'OK §4.4: all 39 net-new tables present';
END $$;

-- §4.9 — ctgov_contract_status is a VIEW, never a TABLE (R8-S5).
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_views WHERE viewname='ctgov_contract_status') THEN
    RAISE EXCEPTION 'ctgov_contract_status VIEW missing';
  END IF;
  IF EXISTS (SELECT 1 FROM pg_tables WHERE tablename='ctgov_contract_status') THEN
    RAISE EXCEPTION 'ctgov_contract_status exists as a TABLE (collision)';
  END IF;
  RAISE NOTICE 'OK §4.9: ctgov_contract_status is a view, not a table';
END $$;

-- §4.8 — K3.08 keystone partial-unique index keys on status='active' (NOT onboarding_status).
DO $$
DECLARE def text;
BEGIN
  SELECT indexdef INTO def FROM pg_indexes WHERE indexname='uq_therapy_area_active_ontology_term';
  IF def IS NULL THEN RAISE EXCEPTION 'keystone index uq_therapy_area_active_ontology_term missing'; END IF;
  IF position('status' in def)=0 OR position('active' in def)=0 THEN
    RAISE EXCEPTION 'keystone predicate not on status=active: %', def;
  END IF;
  IF position('onboarding_status' in def) > 0 THEN
    RAISE EXCEPTION 'keystone wrongly keyed on onboarding_status: %', def;
  END IF;
  RAISE NOTICE 'OK §4.8: keystone index predicate is status=active';
END $$;

-- §4.6 — type fixes: R8-S3, R8-S4, feed_key width, llm_usage shape (R10-G04).
DO $$
DECLARE pk_cols text;
BEGIN
  IF (SELECT data_type FROM information_schema.columns WHERE table_name='class_label_request' AND column_name='article_id') <> 'uuid'
    THEN RAISE EXCEPTION 'R8-S3: class_label_request.article_id is not uuid'; END IF;
  IF (SELECT data_type FROM information_schema.columns WHERE table_name='artifact_ingests' AND column_name='approved_by') <> 'uuid'
    THEN RAISE EXCEPTION 'R8-S4: artifact_ingests.approved_by is not uuid'; END IF;
  IF (SELECT character_maximum_length FROM information_schema.columns WHERE table_name='feed_fetch_state' AND column_name='feed_key') <> 32
    THEN RAISE EXCEPTION 'feed_fetch_state.feed_key is not varchar(32)'; END IF;
  IF (SELECT data_type FROM information_schema.columns WHERE table_name='llm_usage' AND column_name='tenant_id') <> 'uuid'
    THEN RAISE EXCEPTION 'R10-G04: llm_usage.tenant_id missing/not uuid'; END IF;
  SELECT string_agg(a.attname, ',' ORDER BY array_position(c.conkey, a.attnum))
    INTO pk_cols
    FROM pg_constraint c JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=ANY(c.conkey)
    WHERE c.conrelid='llm_usage'::regclass AND c.contype='p';
  IF pk_cols <> 'id,created_at' THEN RAISE EXCEPTION 'R10-G04: llm_usage PK is % not (id,created_at)', pk_cols; END IF;
  RAISE NOTICE 'OK §4.6: type fixes (R8-S3/S4, feed_key32, llm_usage shape) hold';
END $$;

-- §4.7 — column-existence: staging col + GIN, two therapy_areas axes, kg_edges.indications, audit chain.
DO $$
BEGIN
  IF (SELECT udt_name FROM information_schema.columns WHERE table_name='article_ai_analysis' AND column_name='content_indications_proposed') <> '_text'
    THEN RAISE EXCEPTION 'R10-G03: content_indications_proposed is not text[]'; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE indexname='ix_aia_content_indications_proposed')
    THEN RAISE EXCEPTION 'R10-G03: GIN index ix_aia_content_indications_proposed missing'; END IF;
  IF (SELECT count(*) FROM information_schema.columns WHERE table_name='therapy_areas' AND column_name IN ('status','onboarding_status')) <> 2
    THEN RAISE EXCEPTION 'therapy_areas missing one of status/onboarding_status (the two axes)'; END IF;
  IF (SELECT udt_name FROM information_schema.columns WHERE table_name='kg_edges' AND column_name='indications') <> '_varchar'
    THEN RAISE EXCEPTION 'kg_edges.indications missing/not varchar[]'; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE indexname='ix_kg_edges_indications')
    THEN RAISE EXCEPTION 'GIN index ix_kg_edges_indications missing'; END IF;
  IF (SELECT count(*) FROM information_schema.columns WHERE table_name='admin_audit_log' AND column_name IN ('seq','prev_hash','row_hash')) <> 3
    THEN RAISE EXCEPTION 'admin_audit_log missing hash-chain columns'; END IF;
  RAISE NOTICE 'OK §4.7: staging col + axes + kg_edges.indications + audit chain present';
END $$;

-- §4.7b — NULL-in-PK insertability: the platform-global rows must store (R10-G05/G02).
DO $$
BEGIN
  INSERT INTO feed_gold_scorecard_tenant (feed_key, tenant_id, gold_precision) VALUES ('MASH', NULL, 0.9);
  INSERT INTO external_request_counters (day, scope, tenant_id, indication, request_count)
    VALUES (CURRENT_DATE, 'ctgov', NULL, NULL, 1);
  DELETE FROM feed_gold_scorecard_tenant WHERE feed_key='MASH' AND tenant_id IS NULL;
  DELETE FROM external_request_counters WHERE scope='ctgov' AND tenant_id IS NULL;
  IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE indexname='uq_fgst_global') THEN RAISE EXCEPTION 'uq_fgst_global missing'; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE indexname='uq_fgst_tenant') THEN RAISE EXCEPTION 'uq_fgst_tenant missing'; END IF;
  RAISE NOTICE 'OK §4.7b: NULL-tenant platform-global rows are storable (R10-G05/G02)';
END $$;

-- §4.7c — llm_usage tenant cost rollup compiles (R10-G04) + tenant index present.
DO $$
DECLARE n bigint;
BEGIN
  SELECT count(*) INTO n FROM (SELECT tenant_id, SUM(est_cost_usd) FROM llm_usage GROUP BY tenant_id) q;
  IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE indexname='ix_llm_usage_tenant_ind')
    THEN RAISE EXCEPTION 'ix_llm_usage_tenant_ind missing'; END IF;
  RAISE NOTICE 'OK §4.7c: llm_usage GROUP BY tenant_id rollup compiles';
END $$;

-- §4.5 — logical refs are NOT enforced FKs (by design); real FKs ARE convalidated.
DO $$
BEGIN
  IF (SELECT count(*) FROM pg_constraint WHERE contype='f' AND conrelid='trial_indications'::regclass) <> 0
    THEN RAISE EXCEPTION 'trial_indications has an enforced FK (should be logical)'; END IF;
  IF (SELECT count(*) FROM pg_constraint WHERE contype='f' AND conrelid='external_request_counters'::regclass) <> 0
    THEN RAISE EXCEPTION 'external_request_counters has an enforced FK (should be logical)'; END IF;
  IF (SELECT count(*) FROM pg_constraint WHERE contype='f' AND conrelid='article_feeds'::regclass
        AND conkey @> ARRAY[(SELECT attnum FROM pg_attribute WHERE attrelid='article_feeds'::regclass AND attname='article_id')]) <> 0
    THEN RAISE EXCEPTION 'article_feeds.article_id has an enforced FK (should be logical, G22)'; END IF;
  IF EXISTS (SELECT 1 FROM pg_constraint WHERE contype='f' AND NOT convalidated
              AND conrelid::regclass::text IN ('tenant_indication_grant','source_feeds','indication_sync_health',
                                               'compliance_erasure_log','user_indication_assignment','therapy_area_aliases',
                                               'change_backfill_cursors','indication_retag_status'))
    THEN RAISE EXCEPTION 'an expected real FK is NOT convalidated'; END IF;
  RAISE NOTICE 'OK §4.5: logical refs unenforced; real FKs convalidated';
END $$;

-- §4.3 — the seed unblocked the FK parents: exactly the 3 defaults, enabled, is_default.
DO $$
DECLARE n int;
BEGIN
  SELECT count(*) INTO n FROM therapy_areas WHERE key IN ('MASH','AUD','ALD') AND is_default AND enabled;
  IF n <> 3 THEN RAISE EXCEPTION 'expected 3 enabled default therapy_areas, found %', n; END IF;
  IF (SELECT count(*) FROM therapy_areas WHERE enabled) = 0
    THEN RAISE EXCEPTION 'zero enabled therapy_areas — landscape sync would iterate 0 (part-0 step 6)'; END IF;
  RAISE NOTICE 'OK §4.3: 3 default therapy_areas seeded, enabled (landscape sync iterates 3, not 0)';
END $$;

\echo '================================================================'
\echo 'PHASE-0 ASSERTIONS: ALL PASSED'
\echo '================================================================'
