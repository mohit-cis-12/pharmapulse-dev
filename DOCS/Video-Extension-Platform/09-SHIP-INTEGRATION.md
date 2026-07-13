# 09 — SHIP Integration (publishing into the production feed)

The bridge between the capture world (`live_*`) and the production platform (`articles` +
enrichment + feeds + alerts + CI Skill). This is the doc to re-read before writing any ship code.
Implementation home: `pharma_ci/app/live/ship.py`.

## 1. Contract

`POST /live/events/{id}/ship {feed_keys, headline, event_type, materiality_override?,
artifact_version}` (05 §4) must result in an article that behaves **exactly like a native feed
item** for every downstream consumer: feed list + filters + date range, article page, dedup
clustering, alerts, audit, CI Skill .docx. Idempotent per event.

## 2. Step A — insert the `articles` row (transaction 1, api process)

| Column (`app/models/article.py:64-142`) | Value |
|---|---|
| `id` / `scraped_at` | new UUID / `now()` (**required** — hypertable partition col) |
| `url` + `canonical_url` | `https://{public_host}/live/e/{event_id}` — stable, unique per event ⇒ dedup-L1-safe and re-ship-idempotent |
| `title` | ship-dialog headline |
| `cleaned_text` | `live_artifacts.full_md` (08 §3-S8; summary/metrics/Q&A inside first 16k chars) |
| `word_count`, `language` | computed / `"en"` |
| `published_at` | event end time (`starts_at + duration`) |
| `event_date` | **`live_events.starts_at`** — this is what the feed sorts and the From/To filter windows on (`feed.py:40`) |
| `status` | `processing` (becomes `processed` when enrich completes — standard lifecycle) |
| `feed_key` | primary target feed (first of `feed_keys`) — the legacy scalar read path (`membership.py:113`) must see it |
| `content_type` | `"event_capture"` |
| `source_tier` | `1` (primary — we ARE the source) |
| `publisher` | `"CI Scientists Live"` |
| `source_id` | a seeded internal `sources` row "CI Scientists Live (event capture)" — keeps source-join UI happy |
| `content_hash` | sha256 of first 2000 chars (parity with crawler; `article.py` convention) |

Then: `attach_article_to_feeds(db, article_id, [{"feed_key": k, "routing_basis": "manual",
"matched_by": "live_ship"} for k in feed_keys])` (`app/membership.py:116-154` — INSERT-only,
ON CONFLICT DO NOTHING, FK-safe) + `live_ship_log` insert + `live_events.article_id/status`
update. Commit.

> **Validate `feed_keys` first.** `attach_article_to_feeds` INSERT-selects only keys present in
> `therapy_areas` (`membership.py:143` `WHERE ta.key = :fk`), so an unknown feed key is **silently
> dropped** — a shipped item would then appear in no feed with no error. The ship endpoint must
> validate `feed_keys ⊆` the caller's visible `therapy_areas` and return 4xx on a bad key, not rely
> on the silent drop (18 §7).

## 3. Step B — enrichment with a manual-ship bypass (transaction 2, worker)

`enrich_article` is a **bound Celery task** — exact signature
`def enrich_article(self, article_id: str) -> dict:` (`workers/enrich_tasks.py:181`), invoked
everywhere as `enrich_article.delay(article_id)` (e.g. `crawl_tasks.py:428`). Add **two optional
kwargs after `article_id`**: `manual_ship: bool = False, analysis_overrides: dict | None = None`
(Celery passes kwargs through `.delay(...)` fine). **Defaults reproduce today's behavior
byte-for-byte** — this is the regression guarantee, asserted by a golden-output diff (18 §5). SHIP
calls `enrich_article.delay(article_id, manual_ship=True, analysis_overrides={...})`. When
`manual_ship`:

1. **Relevance gate bypass** — extend the gate condition at `enrich_tasks.py:218` with
   `and not manual_ship`. Precedent: the `is_trusted_kol_publisher` carve-out (:209-221). *This is
   the OncLive lesson — the generic relevance prompt rejects "podcasts/opinion" and could kill our
   own artifact; a human already curated this content.*
2. **Analysis overrides** — after `llm_enrich` returns and just before the analysis-row persist,
   overwrite from `analysis_overrides`: `headline`, `summary` (= exec_summary), `event_type` (from
   ship dialog), `competitive_implications` (= so_what), `companies` (event company first),
   `subject_match=True`, `indication_source='manual'`/`indication_confidence=1.0`, and union
   artifact assets into `affected_assets`.
3. **`content_type='event_capture'` must survive** — `derive_content_type(url)` is URL-only and
   returns `news`/`trial_update`/`filing` with no `event_capture` case, so it would clobber the
   ship-set value. Guard it: when the article already has `content_type='event_capture'`, pass it
   through unchanged (add the guard in `derive_content_type` or skip the call for manual_ship). 18 §7.
4. Everything else runs untouched: `tag_indications` content scan (may legitimately add feeds via
   PROMOTE — e.g. an AZN call that discusses a MASH asset lands in MASH too), materiality scoring,
   entities, auto-alert check, embedding enqueue.
5. **Stranded-sweep awareness** — `reenqueue_stranded_articles` must re-enqueue a live-ship article
   with `manual_ship=True`; detect it by `live_ship_log.article_id` membership (no hypertable schema
   change). Otherwise a retried ship loses the bypass and gets filtered_out.

## 4. Materiality & alerts

`EVENT_WEIGHT["earnings_call"]=80` (04 §5) + priority high + tier 1 + subject_match ⇒ materiality
lands ~high-70s→80s; `materiality_override` from the ship dialog writes the analysis row directly
after scoring. Auto-alert: `_maybe_create_realtime_alert` (:420) may open a pending-review alert —
desired: a shipped earnings call *should* offer itself to the alert queue; approval flow is
unchanged (human-gated, 01-audit §5).

## 5. Embedding & dedup — we become the cluster primary

`generate_embedding` runs normally → our artifact gets a bge-m3 vector. Tomorrow's Motley-Fool
transcript or trade write-up of the same call embeds ≥0.88 similar within the 14-day same-feed
window → `mark_duplicate` makes **them** duplicates of **us**, unioning their memberships onto our
item (`app/dedup.py:87-120`). The feed shows one item — ours — with "also reported by N sources".
Ship order matters: because we ship within hours and dedup is newest-marks-against-existing, being
first makes us primary. (If a wire PR article about the call *pre-exists*, our ship may be marked
the duplicate instead — mitigation: ship checks for a high-similarity existing cluster and, when
found, offers "attach as primary" = swap `duplicate_of` direction; Phase-2 nice-to-have, flagged
in 15-risks R8.)

## 6. Sidecar attach at feed read

Clone the trial-change pattern (`app/api/feed.py:243-263`):

```python
def _event_capture_sidecars_for_page(db, articles) -> dict:
    ids = [a.id for a in articles if a.content_type == "event_capture"]
    if not ids: return {}
    return live_feed.sidecars_for_articles(db, ids)   # one query: live_events(article_id in ids)
                                                      # join final artifact + visible slides
```
Wire beside the trial-change attach in `_feed_rows`; add `event_capture: EventCaptureSidecar |
None` to `FeedNewsItem` (`app/schemas/feed.py:87` area) and to `ArticleDetail`
(`app/api/articles.py:96` mirrors the trial-change sidecar there too). Shape: 04 §4.

## 7. Client-ready output compatibility (the .docx)

- `_EVENT_TYPE_TO_TEMPLATE_ID` (`app/alert_templates.py:47-57`) currently maps to ids like
  `FDA`/`Clinical`/`PressRelease`/`CommercialLaunch`/`General`. **Build step:** read the exact `id:`
  from the YAML frontmatter of `TEMPLATES/earnings-call.md` and `TEMPLATES/conference-news.md` (both
  are real files) and add `"earnings_call": <earnings id>`,
  `"investor_conference"/"medical_congress": <conference id>`. Not a placeholder — resolve the real
  ids at build (18 §7).
- `run_template` consumes `cleaned_text[:16000]` (`app/llm.py:517`) — S8's ordering rule
  guarantees the summary/metrics/Q&A are inside that window.
- Result: **Run CI Skill** on the shipped article works day one with zero skill-runtime changes;
  a dedicated "live-capture earnings" template variant is a Phase-3 polish item.

## 8. Re-ship / unship

- **Re-ship** (new final artifact version): update the SAME article row (`title`, `cleaned_text`,
  `word_count`, `updated_at`), bump ship_log `action='reship'`, re-run
  `enrich_article(manual_ship=True)` (analysis row is 1:1 per article — it updates), re-embed.
  URL identity unchanged ⇒ no duplicate. Feed keys added in the dialog attach; removed ones are
  **not** auto-detached (surfacing history preserved) — detach is an explicit admin action.
- **Unship** (admin): article `status='filtered_out'` (standard hidden state), event → `ready`,
  ship_log `action='unship'`. Never delete the row (hypertable + audit trail).

## 9. Transactionality & failure recovery

Step A is one DB transaction; enqueue of Step B happens after commit. If Step B fails, the
article sits in `processing` — visible in the existing stranded-article self-heal sweep
(`reenqueue_stranded_articles`, 01-audit §8) — but that sweep must learn to re-enqueue with
`manual_ship=True`: store the flag on the article row? No — store it by checking
`live_ship_log.article_id` membership in the sweep (no schema change on the hypertable).
Ship endpoint re-invocation is idempotent at every layer (URL uniqueness, ON CONFLICT attaches,
1:1 analysis).

## 10. Touchpoint checklist (implementation order)

- [ ] seed `sources` row + `s3_bucket_live` etc. config keys (04 §5)
- [ ] `EVENT_WEIGHT` + template-map + content_type additions (04 §5)
- [ ] `enrich_article(manual_ship, analysis_overrides)` kwargs + gate condition edit (`workers/enrich_tasks.py:181,218`)
- [ ] `app/live/ship.py::ship_event()` (steps A above) + router endpoint
- [ ] `EventCaptureSidecar` schema + `live_feed.sidecars_for_articles()` + attach in `_feed_rows` and article detail
- [ ] stranded-sweep manual_ship awareness
- [ ] frontend: badge + sidecar panel + article artifact view (10 §6)
- [ ] E2E: ship → visible in feed with date filter → skill .docx (16-testing §5)
