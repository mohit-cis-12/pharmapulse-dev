# Congress Coverage — Developer Ticket Breakdown (Phase 1 & Phase 2)

Grounded in `scratchpad/congress-plan.md` (v1) + `scratchpad/congress-plan-v2-appendix.md` (v2, §A–H) and verified against real source. Anchors re-confirmed this pass: `SourceType` enum (`source.py:26-32`, no `congress` value yet), `EVENT_WEIGHT` (`materiality.py:18`, `data_presentation=62`/`conference=38`/`clinical_readout=85`), `_TIER1_HOSTS` (`materiality.py:82`), `derive_content_type(url)` URL-only (`materiality.py:214-221`), `enrich_tasks.py:333-334` (`ctype = derive_content_type(article.url); article.content_type = ctype`), `trial_change_feed.py` reader (`DEFAULT_MIN_MATERIALITY=50`, `extract_nct`, `sidecars_for_ncts`), Alembic head = `0002_add_matched_company` (so new revisions are `0003`/`0004`), seed entry point `set_feed_keyword_terms.run(feed_key, terms_path, ontology_label)`.

Execute top to bottom. Checkboxes are the developer's runlist. Size: **S** ≤0.5d, **M** ~1–2d, **L** ~3–5d.

---

## PHASE 1 — Congress-as-Sources (~1 week, S–M)

> Congress news rides the existing funnel as `content_type='congress'` into existing `BC_HRP`/`MASH` feeds with a per-feed "Congress" lens. **No new tables, no structured payload, no embargo scheduler.** Ordering matters only at the migration boundary (P1-T1 ALTER TYPE must commit before P1-T9 CSV import).

### ☐ P1-T1 — Add `congress` to `SourceType` enum + ALTER TYPE migration  · **S**
- **Files:** `pharma_ci/app/models/source.py:32` (add `congress = "congress"` after `investor`); new `pharma_ci/alembic/versions/0004_add_congress_source_type.py`.
- **Migration body** (PG enum value cannot be added inside a txn, and is irreversible):
  ```python
  revision = "0004_congress_source_type"
  down_revision = "0003_congress_vertical"  # P2; if P1 ships first set to "0002_add_matched_company"
  def upgrade():
      op.execute("COMMIT")
      op.execute("ALTER TYPE source_type_enum ADD VALUE IF NOT EXISTS 'congress'")
  def downgrade():  # no-op: PG cannot drop an enum value
      pass
  ```
- **Acceptance:** `SourceType.congress` importable; `alembic upgrade head` succeeds on a populated prod-clone DB; re-run is a no-op (`IF NOT EXISTS`); enum value visible in `pg_enum`.
- **Deps:** none. **Ordering: this ALTER TYPE must be committed BEFORE P1-T9's CSV import** (the importer maps unknown `source_type` → `company`, silently mis-tagging every congress source).
- **Verify first:** the actual enum type name in PG (`\dT+` / `0001` create) — spec assumes `source_type_enum`; confirm before writing the `ALTER TYPE`.

### ☐ P1-T2 — `EVENT_WEIGHT` congress weights + `_TIER1_HOSTS` + host-branch in `derive_content_type`  · **S**
- **File:** `pharma_ci/app/materiality.py`.
- **Edits:** after `materiality.py:28` (`"data_presentation": 62,`) add the six congress weights (§E.4): `late_breaker:84, plenary_presentation:82, oral_presentation:68, congress_abstract:62, poster_presentation:50, encore_presentation:35`; keep `conference:38`. Append `_CONGRESS_HOSTS` tuple (§G.1) and add a `congress` branch to `derive_content_type` (`materiality.py:214`) — `if any(c in h for c in _CONGRESS_HOSTS): return "congress"` after the `sec.gov` branch. Append the same society/supplement hosts to `_TIER1_HOSTS` (`materiality.py:82-86`, mind the existing leading-space-bug entry `" clinicaltrialsregister.eu"` — do not propagate that).
- **Acceptance:** unit-importable; `derive_content_type("https://www.esmo.org/...") == "congress"`; `EVENT_WEIGHT["late_breaker"] == 84`; non-congress URLs still classify unchanged; `derive_content_type` remains URL-pure (no extra params).
- **Deps:** none.

### ☐ P1-T3 — `enrich_tasks.py` content_type override (event_type / congress-tab → congress)  · **M**
- **File:** `pharma_ci/workers/enrich_tasks.py:333-334`.
- **Edit (§G.2):** between `ctype = derive_content_type(article.url)` and `article.content_type = ctype`, promote `news → congress` when `analysis.event_type` ∈ `_CONGRESS_EVENTS` OR the item matched a `tab='congress'` rule (`_surfaced_via_congress_tab`); never downgrade `trial_update`/`filing`.
- **Acceptance:** an article with `event_type='late_breaker'` and a generic news URL persists `content_type='congress'`; a `clinicaltrials.gov` URL stays `trial_update`; helper never raises (rollback-on-error).
- **Deps:** P1-T2 (`_CONGRESS_EVENTS` overlaps the new weights).
- **Verify first (flagged in §G.2):** does `ArticleFeed.routing_basis` carry a tab-derived prefix? If it stores opaque rule-ids, **drop `_surfaced_via_congress_tab`** and rely only on the `event_type` branch + P1-T2 host branch (both fully grounded). Resolve this before wiring.

### ☐ P1-T4 — `RELEVANCE_CRITERIA` congress clause  · **S**
- **File:** `pharma_ci/app/llm.py` (after `llm.py:78` in `RELEVANCE_CRITERIA`).
- **Edit:** add one medical-congress disclosure bullet steering `event_type` to the §E.4 keys (late_breaker/plenary/oral/poster/congress_abstract). No literal `{}` braces (it's an f-string-style template); tracked-areas vocab still auto-injects from `indications.llm_vocab_block`.
- **Acceptance:** prompt renders without `KeyError`/brace error; a congress-readout PR returns a congress `event_type`; existing relevance behavior unchanged for non-congress items.
- **Deps:** none.

### ☐ P1-T5 — Coverage criteria catalogue: add `congress` content_type  · **S**
- **File:** `pharma_ci/app/api/feed_views.py:161-166`.
- **Edit:** add `{"value":"congress","label":"Congress / abstracts"}` to the `content_types` list in `criteria-options`. (`event_types` auto-includes the new weights via `EVENT_WEIGHT.keys()` — no edit.)
- **Acceptance:** `GET /feed/criteria-options` returns `congress` in `content_types`; a `FeedView` with `criteria={"content_types":["congress"]}` saves and filters.
- **Deps:** none (logically pairs with P1-T2).

### ☐ P1-T6 — Allow `congress` keyword tab in `feed_config`  · **S**
- **File:** `pharma_ci/app/api/feed_config.py:44`.
- **Edit:** `VALID_TABS = {"asset","company","trial_id","congress"}`. **Token is `congress`, not `conference`** (v1 correction — `conference` already means booth/IR in `EVENT_WEIGHT`).
- **Acceptance:** posting a keyword rule with `tab="congress"` is accepted; `tab="conference"` still rejected; existing tabs unaffected.
- **Deps:** none. Pairs with P1-T9 (rules import) and P1-T7 (FE type).

### ☐ P1-T7 — Frontend: widen `KeywordTab` + add `congress` ContentTypeChip  · **S**
- **Files:** `src/news/api.ts:263` (`KeywordTab = 'asset'|'company'|'trial_id'|'congress'`); `src/news/FeedPage.tsx:409-418` (add `'congress'` case to `ContentTypeChip`, amber tone — chip already renders when `content_type !== 'news'`).
- **Acceptance:** `tsc`/build passes; a feed item with `content_type='congress'` shows an amber "Congress" chip; `content_type`/`content_types` already permissive in api.ts (no widening needed there).
- **Deps:** P1-T6 (tab union should match BE `VALID_TABS`).

### ☐ P1-T8 — `congress_config/` seed files (CSV + terms + homonym rules)  · **M**
- **Files (new):** `pharma_ci/scripts/congress_config/` → `congress_sources.csv`, `congress_keyword_terms.txt`, `congress_keyword_rules.csv`, `README.md` (mirror `bc_config/README.md`).
- **Content (verbatim from §G.3):** sources CSV = press/newsroom surfaces only, `source_type=congress`, `crawl_batch_group=congress_monitor` (ESMO/ASCO/SABCS→`BC_HRP`, EASL/AASLD→`MASH`); **never** `confex.com`/`abstractsonline.com`/Meeting Library (ToS/403, §B). Terms = long unambiguous phrases only ("san antonio breast cancer symposium", "international liver congress" …), **never a bare acronym**. Rules CSV = the homonym defense: every row carries a `congress` column **AND** a topical `indication`/`asset` column.
- **Acceptance:** CSV header matches `import_sources_csv` exactly (`url,name,feed_key,source_type,trust_score,crawl_batch_group,recency_hours`); no bare-acronym terms; every rule row has both the `congress` gate and `indication`-or-`asset`. (Data only; importer is P1-T9.)
- **Deps:** none for authoring.

### ☐ P1-T9 — `import_congress_config.py` idempotent loader + seed run  · **M**
- **File (new):** `pharma_ci/scripts/import_congress_config.py` (mirror `import_sources_csv.py`).
- **Steps:** (1) delegate to `import_sources_csv.import_csv` (sources + `source_feeds` N:M, idempotent on URL); (2) delegate to `set_feed_keyword_terms.run(feed_key, terms_path, ontology_label)` — **verified public signature** (`set_feed_keyword_terms.py:44`); (3) load homonym rules into `keyword_rules` with a signature-based idempotency guard (skip if same `congress+indication+asset` cells already exist for that `tab='congress'` feed; **reject** any row lacking the `congress` gate or a topical/asset column).
- **Acceptance:** running twice → second run reports `0 new`; congress sources appear with `source_type=congress` (proves P1-T1 ordering); a `keyword_rules` row with `tab='congress'` exists per CSV line; a malformed rule (no `congress` col) is rejected.
- **Deps:** **P1-T1 (ALTER TYPE committed first)**, P1-T6, P1-T8.
- **Ordering note:** run the seed only after `alembic upgrade head` (T1) succeeds.

### ☐ P1-T10 — Phase-1 E2E test (congress inline, narrative)  · **M**
- **File (new):** `tests/feed-congress-inline-test.mjs` — line-for-line mirror of `tests/feed-trial-change-inline-test.mjs` (standalone node script, **not** a Playwright-runner spec; same login → poll `localStorage` token → `req`+`hdr` scaffolding; E2E creds don't default-exist here per MEMORY).
- **Phase-1 assertions:** `FEED='BC_HRP'`; feed items > 0 **and** congress items > 0 (the `article_feeds` empty-feed regression canary); items show `content_type==='congress'` + amber "Congress" chip; the "Also reported by N sources" bge-m3 dedup cluster renders; a bare `#ESMO`/`#ASH` item with no indication/asset co-hit does **not** surface (homonym guard). Screenshot `feed-congress-inline.png`.
- **Acceptance:** test passes against staging (`BASE=http://localhost:8001`); empty-feed and homonym checks both assert.
- **Deps:** P1-T1…T9 deployed to staging.

**Phase-1 demoable outcome:** society press + sponsor-PR + trade coverage of ASCO/ESMO/SABCS readouts surface inline in `BC_HRP` (EASL/AASLD in `MASH`), amber "Congress" chip + materiality + so-what + dedup cluster; `content_types=['congress']` isolates them; bare-acronym noise gated out.

---

## PHASE 2 — CongressBeat: structured inline sidecar (~5–7 weeks, L)

> The franchise feature: capture structured abstract data, attach inline by `meeting_code+abstract_number`/`nct_id`, mirroring the shipped CT.gov trial-change vertical end-to-end. Adds the embargo gate. Build order below is the dependency order (model → migration → diff → history → detect → read → API → FE → seed/backfill → tests).

### ☐ P2-T1 — `models/congress.py` (Congress, CongressAbstractVersion, CongressAbstract) + registration  · **M**
- **Files (new):** `pharma_ci/app/models/congress.py` (§C.1 — three **plain** tables, mirror `trial_change.py` field-for-field: `PGUUID` PK `default=uuid.uuid4`, named `UniqueConstraint`s, `JSONB default=dict` snapshot, `content_hash String(64)`, logical `article_id`/`nct_id` **no FK**, `materiality Integer default=0 index`, tz-aware `detected_at server_default=func.now()`, plus the new `embargo_at TIMESTAMPTZ` index). Register in `pharma_ci/app/models/__init__.py` beside the `trial_change` import + `__all__`.
- **Unique keys (idempotency spine):** `uq_congress(meeting_code)`; `uq_congress_abstract_version(meeting_code, abstract_number, version_no)`; `uq_congress_abstract(meeting_code, abstract_number, field, version_to)`. `embargo_at`/`article_id`/`nct_id` deliberately **out** of every key (mutable enrichments).
- **Acceptance:** `from app.models.congress import Congress, CongressAbstractVersion, CongressAbstract` works; `Base.metadata` includes all three with the named constraints; fresh-DB `create_all()` builds them.
- **Deps:** none.

### ☐ P2-T2 — Alembic `0003_add_congress_vertical.py`  · **S**
- **File (new):** `pharma_ci/alembic/versions/0003_add_congress_vertical.py` (§C.2). Use **raw `op.execute("CREATE TABLE IF NOT EXISTS …")`** (not `op.create_table`) so it's a no-op on a fresh DB where `0001`'s `create_all` already made the tables (same idempotency rationale `0002` documents). `down_revision = "0002_add_matched_company"` (**verified real head**). `downgrade` drops all three.
- **Acceptance:** `alembic upgrade head` on a prod-clone (already has `0002`) creates the 3 tables + all indexes + unique constraints; re-run is a no-op; on a fresh DB it's a clean no-op (tables pre-exist); `alembic heads` shows a single linear head.
- **Deps:** P2-T1.
- **Ordering:** this is `0003`; P1-T1's source-type ALTER becomes `0004` chained after it (set its `down_revision` to `0003_congress_vertical` if Phase 2 ships in the same line).

### ☐ P2-T3 — `congress_diff.py` (pure diff + grading)  · **L**
- **File (new):** `pharma_ci/app/congress_diff.py` — clone of `trial_diff.py`. Implement `normalize_snapshot`, `diff_snapshots`, `_FIELD_BASE` (§E.2, `.get(field, 40)` fallback), `_endpoint_delta` (HR inverted → `improve`; ORR/PFS/OS higher=better; magnitude keeps `"old → new"` provenance), direction vocab extended with `improve|worsen`, and `grade(change, indication=None, *, ctx=None)` (§E.4, identical `max(0,min(100,mat))` clamp; LBA/plenary +12, Phase-3 positive primary +8, head-to-head +8, new-safety +5, encore −25).
- **Acceptance:** pure functions, no DB import; matches §E behavior (covered by P2-T13 unit tests).
- **Deps:** P1-T2 (`EVENT_WEIGHT` additions).

### ☐ P2-T4 — `congress_history.py` (persistence + embargo resolver)  · **L**
- **File (new):** `pharma_ci/app/congress_history.py` — clone of `trial_history.py`. `record_changes_for_abstract()` does idempotent `_upsert_version`/`_upsert_change` keyed by the P2-T1 constraints (`content_hash` short-circuit before the version constraint); never-raising `compute_changes_for_abstract()` wrapper (mirror `compute_changes_for_trial`). Add `resolve_embargo_at(congress, snap)` + `_as_utc` (§F.2: per-abstract session-start > per-type congress default > `None`=suppressed/fail-closed); write `row.embargo_at = resolve_embargo_at(...)` in the `_upsert_change` clone.
- **Acceptance:** second call on same `(meeting_code, abstract_number, version_to)` is a no-op upsert (no dup); `embargo_at` resolves most-specific-first; unknown `session_type` → `None`; wrapper swallows all exceptions.
- **Deps:** P2-T1, P2-T2, P2-T3.

### ☐ P2-T5 — `crawler/congress.py` + PubMed/Crossref supplement route  · **L**
- **Files (new/extend):** `pharma_ci/crawler/congress.py` (modeled on `clinicaltrials.py`; emits the same `{url,title,published}` candidate dict). **Primary = license-clean Crossref/PubMed supplement harvester** (reuse `pharma_ci/crawler/pubmed.py`): poll `api.crossref.org` by supplement ISSN + year + container/supplement (per §A.3 dossiers); **secondary = best-effort program skeleton** only where ToS-permissible (Confex `action=sitemap` for ASH; ESMO AEM HTML). **Never** scrape ASCO (Flutter/403), MultiLearning/m-anage, or current-meeting AbstractsOnline (§A.1/§B).
- **Acceptance:** supplement harvest returns DOI/authors/abstract candidates for a known EASL ISSN (0168-8278); a planner candidate with no `abstract_number` is dropped (negative test); no request is made to a §B-redlined host.
- **Deps:** P2-T1.

### ☐ P2-T6 — `_CONGRESS_ABSTRACT_KEYS` schema + `extract_congress_abstract()` LLM wrapper  · **L**
- **File (extend):** `pharma_ci/app/llm.py` — add `_CONGRESS_ABSTRACT_KEYS` beside `_ENRICH_KEYS` (§D.2, every key always present) and `extract_congress_abstract(body, *, meeting, source_channel, tracked_areas=None)` mirroring `enrich()` exactly (resolve → `_profile_enabled` guard → `_chat_json` on the **existing `collation` profile** → project onto `_CONGRESS_ABSTRACT_KEYS` → coerce `endpoint_values`/`is_late_breaker`/`embargoed_numbers`/`extraction_confidence` → `_fallback_congress_abstract` all-null stub on any exception). Prompt = §D.3 (no new profile; `_MAX_BODY_CHARS` cap reused).
- **Source-text redline (§B/§D.1):** feed the LLM **only** license-clean text (sponsor/IR PR `cleaned_text`, society press summary, or PubMed/Crossref supplement). **Never** scraped society abstract bodies. Record `snapshot.source_channel`.
- **Acceptance:** returns a dict with all `_CONGRESS_ABSTRACT_KEYS`; `endpoint_values` always a list; `is_late_breaker`/`embargoed_numbers` always bool; exception → all-null stub; uses `response_format=json_object` via the inherited collation path.
- **Deps:** none hard (parallel to T3/T4), but consumed by T7.

### ☐ P2-T7 — `detect_congress_abstracts()` task + beat wiring  · **L**
- **File (extend):** `pharma_ci/workers/intelligence_tasks.py` — clone `detect_trial_changes`. Target set = congresses in their live window (driven by `congresses` dates) + congress-host/PR articles captured in last N days; bounded (`limit≈80`/`feed_limit≈150`, `time.sleep(0.3)` per target). Calls `congress_history.record_changes_for_abstract()`. Add a new `'congress'` pacing scope; runs daily, intensifies inside each congress window. Embargo is **not** enforced here (write-always; read-side gate).
- **Acceptance:** dry-run over a seeded live-window congress writes graded rows; off-window congresses are skipped; re-run is idempotent (0 new); target set is bounded.
- **Deps:** P2-T4, P2-T5, P2-T6, and P2-T11 (`congresses` seeded) for live-window logic.

### ☐ P2-T8 — `congress_feed.py` read-side bridge + embargo gate  · **M**
- **File (new):** `pharma_ci/app/congress_feed.py` — clone of `trial_change_feed.py`. `extract_meeting_ref()` (meeting_code+abstract_number extractor; reuse `extract_nct` for NCT), `sidecars_for_refs(db, refs, *, min_materiality=DEFAULT_MIN_MATERIALITY=50)`, `_sidecar_from_rows()`. **The embargo gate (§F.3)** = two extra WHERE predicates: `CongressAbstract.embargo_at.isnot(None)` (NULL→suppress, fail-closed) **AND** `CongressAbstract.embargo_at <= datetime.now(timezone.utc)`. Group by `(meeting_code, abstract_number)` → max `version_to`, most-material-first.
- **Acceptance:** rows with future `embargo_at` and rows with NULL `embargo_at` are excluded; past-embargo material rows attach; one query, no per-row tz math (UTC `<= now()` compare only).
- **Deps:** P2-T1, P2-T10 (schema types).

### ☐ P2-T9 — Wire sidecars into feed + article-detail read paths  · **M**
- **Files (extend):** `pharma_ci/app/api/feed.py` — add `_congress_sidecars_for_page()` beside `_trial_change_sidecars_for_page()` (≈`feed.py:243`), wire in `_feed_rows` beside the trial attach (≈`feed.py:331`); `pharma_ci/app/api/articles.py` — ArticleDetail attaches the same `sidecars_for_refs` for the single ref (one chokepoint per surface).
- **Acceptance:** a feed page response carries `congress_change` on items whose article matches a non-embargoed abstract; article-detail carries it for the single article; embargoed/NULL rows never appear (gate inherited from T8).
- **Deps:** P2-T8, P2-T10.

### ☐ P2-T10 — Feed schema types (`CongressAbstractField`/`CongressAbstractSidecar`/`FeedNewsItem.congress_change`)  · **S**
- **File (extend):** `pharma_ci/app/schemas/feed.py` — mirror `TrialChangeField`/`TrialChangeSidecar`: `CongressAbstractField` + `CongressAbstractSidecar{meeting_code, abstract_number, nct_id, session_type, embargo_at, changes[]}` + add `congress_change` to `FeedNewsItem` (beside existing `trial_change`).
- **Acceptance:** Pydantic models validate; `FeedNewsItem` serializes with `congress_change=None` by default; no break to existing `trial_change` field.
- **Deps:** P2-T1.

### ☐ P2-T11 — Congress API router + registration  · **M**
- **File (new):** `pharma_ci/app/api/congress.py` — `GET /congress`, `GET /congress/{meeting_code}/abstracts`, `GET /feed/{indication}/congress-abstracts`, `GET /assets/{asset}/congress-activity`, `POST /abstracts/{meeting_code}/{abstract_number}/detect`. Register beside the `trial_changes` router (mirror `api/trial_changes.py` registration).
- **Acceptance:** routes return 200 with seeded data; `/abstracts` returns embargo-gated rows only; `POST …/detect` triggers `compute_changes_for_abstract` and is idempotent.
- **Deps:** P2-T4, P2-T8.

### ☐ P2-T12 — Frontend sidecar render + Congress page + nav  · **L**
- **Files (new/extend):** `src/news/CongressAbstractDiff.tsx` (mirror `TrialChangeDiff.tsx` — shared field-row + provenance "Presented at … · LBA/Oral"); inline blocks in `src/news/ArticlePage.tsx` (after ≈line 427) and `src/news/FeedPage.tsx` (beside ≈line 304); `src/news/CongressPage.tsx` (mirror `TrialChangesPage.tsx`); `src/news/NewsApp.tsx` (`'congress'` screen in the `View` union + `config.congress` permission in `SETTINGS_PERMISSION`); `src/news/api.ts` (sidecar types + fetch methods).
- **Acceptance:** build passes; a feed/article item with `congress_change` renders an inline card (abstract #, session type, presenter, endpoint+N, provenance); embargoed numbers absent until lift; Congress page groups by congress/session; **no separate parallel feed tab** (inline-only pivot).
- **Deps:** P2-T9, P2-T10, P2-T11.

### ☐ P2-T13 — Unit tests `pharma_ci/tests/test_congress_diff.py`  · **M**
- **File (new):** pytest, no DB (mirror pure `trial_diff.py` convention). Per §H.1: (1) `normalize_snapshot` missing→`None`/`[]` + `session_type` canonicalization; (2) `diff_snapshots` title-only→full emits endpoint/safety/n/conclusion rows, v2→v3 efficacy delta = one endpoint row signed magnitude, poster→oral = `session_promotion`/`flip`, no-change=`[]`; (3) `grade` EVENT_WEIGHT additions resolve, Phase-3 LBA positive primary ≥50, encore <50; (4) **embargo unit** `is_released(embargo_at, now)` — future→hidden, past→released, **`None`→suppressed (dedicated fail-closed test)**, two abstracts release independently; (5) idempotency — `_upsert_abstract` twice → second returns False, no dup.
- **Acceptance:** all five groups pass; the `None→suppressed` redline test is explicit.
- **Deps:** P2-T3, P2-T4.

### ☐ P2-T14 — `congresses.yaml` seed + loader (registry/calendar spine)  · **M**
- **Files (new):** `pharma_ci/scripts/congress_config/congresses.yaml` (per §A.3 dossiers: name, host, dates, `program_live_date`, per-type `regular_embargo_at`/`lba_embargo_at` **normalized to UTC at seed time** via the one new `zoneinfo` dependency confined to the seed boundary, planner/abstract-db URLs, `indication_feeds`); extend `import_congress_config.py` to upsert into `congresses` via `ON CONFLICT (meeting_code) DO UPDATE` (`uq_congress`).
- **Acceptance:** seeding twice = idempotent update (no dup); ASCO LBA `lba_embargo_at` = day-of 07:00 CT converted to UTC; `indication_feeds` route SABCS/ESMO/ASCO→`BC_HRP`, EASL/AASLD→`MASH`; the `congresses` rows drive T7's live-window logic.
- **Deps:** P2-T1, P2-T2. Feeds T7's window detection and T8's embargo defaults.
- **Verify first:** confirm the off-season health-disable function in `workers/health_tasks.py` so seasonal congress sources are exempted from consecutive-failure auto-disable (flagged §H.2).

### ☐ P2-T15 — Backfill script `backfill_connector_congress_abstracts.py`  · **M**
- **File (new):** mirror `pharma_ci/scripts/backfill_connector_trial_changes.py` — argparse `--limit`/`--sleep`, never-raising `compute_changes_for_abstract`, idempotent via the unique key, throttle, per-ref `+N change(s)` tally.
- **Acceptance:** `--limit 50` runs without raising; second run reports `0 new` (idempotent); throttles per `--sleep`.
- **Deps:** P2-T4, P2-T5.

### ☐ P2-T16 — EASL-2026 replay backfill validation (staging)  · **M**
- **Procedure (§H.2):** (1) seed `congresses` with EASL 2026 real dates + past `embargo_at`; (2) ingest via **license-clean J-Hepatology supplement route** (ISSN 0168-8278 / DOI 10.1016) — no verbatim society bodies, no society text into the LLM; (3) run backfill `--limit 50`; (4) assert: idempotency (2nd run=0), coverage (known material LBA → `materiality≥50` + non-null `so_what`), inline attach (sponsor-PR/trade article carries sidecar by `meeting_code+abstract_number`/`nct_id`), **embargo correctness** (set one row's `embargo_at` to future → numeric rows vanish, bibliographic remain), dedup collapse (`duplicates.length≥1`). EASL chosen because standard embargo (May 13) already lifted → no live-gate edge cases, routes to existing `MASH`.
- **Acceptance:** all five assertion classes pass on staging; exercises the `0003` migration on a prod-clone DB.
- **Deps:** P2-T1…T15 on staging.

### ☐ P2-T17 — Phase-2 E2E `tests/feed-congress-inline-test.mjs` (structured + embargo)  · **M**
- **File (extend P1-T10 or new structured variant):** assert `it.congress_change.changes?.length`; `it.content_type==='congress_abstract'`; `meeting_code`+`abstract_number` (not `nct_id`); canonical `/congress/${meeting_code}/abstracts?abstract=${n}` matches sidecar; UI shows "Congress" chip + `Presented at … · LBA/Oral` provenance; article page shows "What was presented at <congress>"; **no separate parallel Congress feed tab**. **New embargo assertion (no trial-change analogue):** an abstract with `embargo_at > now()` shows bibliographic fields only (no `primary_endpoint`/`safety`/`patient_n`); after lift the numeric rows appear. Screenshots `feed-congress-inline.png`/`article-congress-inline.png`.
- **Acceptance:** structured + embargo assertions pass on staging; inline-only (no separate tab) verified.
- **Deps:** P2-T12 deployed to staging, P2-T16 data present.

**Phase-2 demoable outcome:** a sponsor-PR feed item for an ASCO/ESMO/EASL readout shows an inline card (abstract #, session type, presenter, primary endpoint + numbers + N, "Presented at … · LBA · Oral" provenance), collapsed with trade write-ups into one story; embargoed numbers hidden until lift; dedicated Congress page groups by congress/session.

---

## Migration ordering (do exactly this, in order)
1. **`0003_add_congress_vertical.py`** (P2-T2) — raw `CREATE TABLE IF NOT EXISTS` for `congresses`, `congress_abstract_versions`, `congress_abstracts` (the **0003 tables**). `down_revision="0002_add_matched_company"` (verified head).
2. **`0004_add_congress_source_type.py`** (P1-T1) — `COMMIT` then `ALTER TYPE source_type_enum ADD VALUE IF NOT EXISTS 'congress'`. **This ALTER TYPE must be committed before any CSV import** (P1-T9), or congress sources mis-tag as `company`. `down_revision="0003_congress_vertical"`.
   - *If Phase 1 ships standalone ahead of Phase 2:* make the source-type ALTER `0003` with `down_revision="0002_add_matched_company"`, and renumber the vertical to `0004` later. Confirm the live head with `alembic heads` before finalizing either `down_revision`.
3. `alembic upgrade head` on staging → run P2-T16 replay (exercises both revisions on a prod-clone DB) → promote.

## Seed / backfill order
P1-T1 migration committed → **P1-T9** `import_congress_config.py` (sources + terms + homonym rules) → **P2-T14** `congresses.yaml` seed (UTC-normalized embargo defaults) → **P2-T15/T16** EASL replay backfill on staging → prod backfill once (no `--limit`) post-promote.

## Promote (worktree model, no git remote — per MEMORY)
Develop+test on staging (`docker compose exec api pytest pharma_ci/tests/test_congress_diff.py`; E2E `BASE=http://localhost:8001`) → replay backfill on staging → from the **prod** folder run `.\Promote-StagingToProduction.ps1` (commit → fresh DB backup → `git merge staging --no-edit` → `npm run build` [dist is live-mounted] → `docker compose build` + `up -d` → health-check `localhost:8000/health` ×3) → confirm migration applied (`python -c "from app.models.congress import Congress"`) → prod backfill once. `docker compose build` **persists** the vertical (no hot-copy, unlike the CT.gov initial ship). Rollback: `git reset --hard HEAD~1` + `Restore-Production.ps1`.

---

## Pre-build verification checklist (resolve before coding the flagged tickets)
- ☐ **P1-T1:** exact PG enum type name (spec assumes `source_type_enum`).
- ☐ **P1-T3:** does `ArticleFeed.routing_basis` carry a tab-derived prefix? If not, drop `_surfaced_via_congress_tab`, keep `event_type` + host branches.
- ☐ **P1-T9:** `set_feed_keyword_terms.run(feed_key, terms_path, ontology_label)` — **confirmed** (`set_feed_keyword_terms.py:44`).
- ☐ **P2-T2 / P1-T1:** real Alembic head via `alembic heads` — **confirmed `0002_add_matched_company`** (only `0001`/`0002` exist).
- ☐ **P2-T14:** exact off-season auto-disable function in `workers/health_tasks.py` (to exempt seasonal congress sources).

---

**Grounding caveats carried from the plan (do not skip):** (a) never feed scraped society abstract bodies to the LLM or store them verbatim — license-clean PR/registry/supplement text only (§B redlines); (b) the embargo gate is read-side and fail-closed (`embargo_at IS NULL → suppressed`) — the detector writes always; (c) Phase-2 tables are **plain, not hypertables**, so they keep real `UniqueConstraint`s (the `feed-not-visible` MEMORY lesson: a missing named constraint makes every `ON CONFLICT` silently no-op).

**Key real-file anchors (absolute):** `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\app\materiality.py` (`EVENT_WEIGHT` l.18, `_TIER1_HOSTS` l.82, `derive_content_type` l.214), `…\pharma_ci\app\models\source.py` (`SourceType` l.26-32), `…\pharma_ci\workers\enrich_tasks.py` (l.333-334), `…\pharma_ci\app\trial_change_feed.py` (template), `…\pharma_ci\app\trial_diff.py`, `…\pharma_ci\app\trial_history.py`, `…\pharma_ci\app\api\feed.py`, `…\pharma_ci\workers\intelligence_tasks.py`, `…\pharma_ci\scripts\import_sources_csv.py`, `…\pharma_ci\scripts\set_feed_keyword_terms.py` (l.44), `…\pharma_ci\scripts\bc_config\`, `…\src\news\TrialChangeDiff.tsx`, `…\src\news\TrialChangesPage.tsx`, `…\tests\feed-trial-change-inline-test.mjs`, alembic head `…\pharma_ci\alembic\versions\0002_add_matched_company.py`.
