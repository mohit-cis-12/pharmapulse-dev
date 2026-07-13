# Congress Plan — Authoritative Corrected Build Spec (v6)

**Date:** 2026-07-01 · **Status:** The single source of truth. Supersedes the data-sourcing, join-key,
and embargo sections of v2/v3 (architecture and the rest of v2/v3 still stand). Grounded in a live Crossref
probe (run this session) and the real code read this session (`feed.py:170-337`, `articles.py:96-155`).

---

## 1. Data sourcing — FINAL tiering (deterministic Crossref probe, this session)

Probe = `GET api.crossref.org/journals/{ISSN}/works?select=abstract` over each society's congress-supplement window.

| Society / journal (ISSN) | Probe result | Tier | Structured extraction? |
|---|---|---|---|
| **ASH / Blood** (0006-4971) | 80/80 have abstract body | **Tier 1** | ✅ direct from Crossref |
| **AACR / Cancer Research** (0008-5472) | **80/80** have abstract body (`Abstract 6922:`…) | **Tier 1** | ✅ direct from Crossref |
| **SABCS** (AACR-run, publishes in Cancer Research) | inferred Tier 1 (AACR deposits bodies) — **confirm exact SABCS supplement issue** | **Tier 1 (likely)** | ✅ likely — verify |
| **EHA / HemaSphere** (2572-9241) | 4/8 (red-team) | **Tier 1 (partial)** | ✅ partial |
| **ESMO / Annals of Oncology** (0923-7534) | 0/80 (titles `P70-5`, `P19-5` only) | **Tier 2** | ❌ title-only in Crossref |
| **EASL / J Hepatology** (0168-8278) | 0/80 (titles `FRI-258`, `THU-270` only) | **Tier 2** | ❌ title-only |
| **AASLD / Hepatology** (0270-9139) | 0/8 (red-team) | **Tier 2** | ❌ title-only |
| **ASCO / JCO** (0732-183X) | mixed/legacy (~3/6, red-team) | **Tier 2** | ❌ unreliable |

**What changed vs v5:** AACR is confirmed Tier 1, so **SABCS — the breast-cancer flagship — is very likely Tier 1**.
That means **BC_HRP CAN get true structured abstract cards from SABCS** (its single most important event), even though
ESMO/ASCO are Tier 2. MASH (EASL/AASLD) stays Tier 2 (structured facts come from sponsor PR + trade at-readout).

**Rules:**
- "License-clean structured abstracts via Crossref deposit" = **Tier 1 only** (Blood, Cancer Research/AACR/SABCS, HemaSphere).
- **PubMed/MEDLINE/EuropePMC do NOT index congress abstracts** → not a fallback for Tier-2 bodies.
- Tier-2 structured numbers come from **sponsor PR + trade synthesis (Phase-1 path)** pre/at-readout, and from the
  society/Elsevier portal **at embargo lift** (separate, stricter license — budget if needed).
- Instrument per-congress coverage (items-with-body / items-with-title-only); render title-only as an explicit
  "metadata-only / awaiting body" state, never silently dropped.
- Before committing AACR/SABCS to Tier 1 in the seed, re-run the probe on the **exact SABCS supplement issue** (the
  3 follow-up probes this session were rate-limited; the 80/80 AACR result + AACR-runs-SABCS is strong but not the
  SABCS issue itself).

---

## 2. Join key — `nct_id` primary (corrected against real code)

Read-time extraction is the real mechanism, now verified in source:
- `feed.py:243-263 _trial_change_sidecars_for_page`: for `content_type == "trial_update"`, calls
  `trial_change_feed.extract_nct(a.canonical_url, a.url)` then `sidecars_for_ncts(db, [...])`. **No producer-side tagging.**
- `articles.py:127-131 get_article`: same — `extract_nct(...)` → `sidecar_for_nct(db, nct)`.

The congress vertical mirrors this **exactly**, swapping only the content_type guard:

```python
# app/api/feed.py — _congress_sidecars_for_page (beside _trial_change_sidecars_for_page)
def _congress_sidecars_for_page(db, articles):
    nct_by_article = {}
    for a in articles:
        if a.content_type in ("congress", "congress_abstract"):
            nct = congress_feed.extract_nct(a.canonical_url, a.url)   # REUSE the proven extractor
            if nct:
                nct_by_article[a.id] = nct
    if not nct_by_article:
        return {}
    sidecars = congress_feed.sidecars_for_ncts(db, list(nct_by_article.values()))   # gated (see §3)
    return {aid: sidecars[nct] for aid, nct in nct_by_article.items() if nct in sidecars}
```

**Model correction (replaces v2 §C.1 `CongressAbstract` identity):**
- `nct_id String(32)` **indexed = PRIMARY lookup column** (mirrors `trial_changes.nct_id`).
- `meeting_code` + `abstract_number` = indexed-but-**secondary descriptive/provenance** columns (populated from the
  Tier-1 abstract library, NOT parsed from the news article).
- Unique key: `(nct_id, meeting_code, abstract_number, field, version_to)`.
- `sidecars_for_ncts(db, ncts)` filters `WHERE nct_id IN (...)` + materiality + the embargo gate (§3).
- **Asset + meeting-name fuzzy match = tertiary**, confidence-gated, surfaced as "possibly related" (reuse the
  `indication_source`/`indication_confidence` provenance pattern already on `FeedNewsItem`), never the authoritative diff.
- **Recall caveat:** NCT-less abstracts (preclinical/RWE/posters) and NCT-omitting PRs get no inline attach under
  NCT-only. **Quantify NCT-presence on a real sample first**; treat fuzzy as labeled secondary recall, not a blocker.

---

## 3. Embargo gate — centralized, article-layer (corrected against real code)

The v2 sidecar-only gate is insufficient. Real ungated leak surfaces (verified this session):
- `feed.py:179-203 _row_to_item` — `so_what`, `summary`, `materiality`, `title` (no gate).
- `feed.py:209-240 duplicates_for` — the "also reported by" cluster (title+URL of every clustered source).
- `articles.py:108 get_article` — `ArticleDetail.model_validate(article)` includes `cleaned_text` (full body).
- `articles.py:114` — full `ArticleAIAnalysisRead` (summary/key_facts/competitive_implications/business_impact).
- `articles.py:135-153` — the duplicates/primary cluster on the article page.
- `fetch_article_fulltext` (`articles.py:280-323`) — on-demand scrape+store of the full body.

**Design (replaces v2 §F):**

```python
# app/congress_embargo.py  (one decision, called everywhere)
def embargo_hidden(db, article, now) -> bool:
    """True if this article is linked to a congress abstract whose numbers are still embargoed.
    Fail-closed: a congress-linked article with an unresolved/future embargo_at is hidden."""
    if article.content_type not in ("congress", "congress_abstract"):
        return False
    nct = congress_feed.extract_nct(article.canonical_url, article.url)
    if not nct:
        return False
    emb = congress_feed.earliest_unlifted_embargo(db, nct, now)   # min(embargo_at) of numeric fields not yet lifted
    return emb is not None        # None only when all numeric fields are cleared

def redact_for_embargo(item_or_detail):
    """Blank result-bearing fields while embargoed: summary, so_what, key_facts, materiality,
    competitive_implications, business_impact; keep title/session metadata; drop the sidecar's numeric rows
    and any embargoed-linked duplicates. Used by both feed and article paths."""
```

**Wiring (5 chokepoints):**
1. **Enrich stage** — do NOT feed embargoed abstract text to the LLM until lift; enrich only title/non-embargoed
   metadata for congress-linked items (so the inference is never *computed* early).
2. **`feed.py:_feed_rows`** — add to the `conditions` list (beside `feed.py:289-293`) an exclusion/redaction for
   embargo-hidden congress items; pass surviving items through `redact_for_embargo` in the `_row_to_item` loop (333-336).
3. **`feed.py:duplicates_for`** — exclude RelatedArticles whose linked abstract is still embargoed; never let an
   embargoed-linked article be the dedup PRIMARY.
4. **`articles.py:get_article`** — call `embargo_hidden`; if true, `redact_for_embargo(detail)` (blank `cleaned_text`,
   `ai_analysis` result fields, suppress duplicates) before returning.
5. **`fetch_article_fulltext`** — refuse the on-demand fetch+store while `embargo_hidden` is true.

**Parity test:** the same embargoed article returns no result-bearing fields on `/feed/{ind}` AND `/articles/{id}`,
and fetch-fulltext refuses. Default fail-closed (unknown/`NULL embargo_at` → hidden).

**Scoping nuance (keep the design sane):** a publicly-released sponsor PR is the sponsor's own disclosure — we don't
hide legitimately public content. The gate governs **congress-abstract-derived data WE add/extract/cluster**: never
surface the *abstract's* numbers (or an inference over them) before lift, and never let our dedup/enrichment
re-disseminate a third-party embargo breach. (In practice: only the Tier-1 structured-abstract path carries embargoed
numbers we control; the Tier-2 narrative path rides public PRs that the sponsor already chose to release.)

---

## 4. Corrected effort & sequencing (final)

| | v2/v3 | Corrected (v5/v6) |
|---|---|---|
| Phase 1 — narrative inline (BC_HRP + MASH) | ~1 wk | **~2-3 wks** |
| Phase 2 — structured vertical (nct_id key + central gate; pilot SABCS/ASH Tier 1) | ~5-7 wks | **~12-18 wks** |
| Total to rich vertical | ~8-11 wks | **~3.5-5 months (1 eng)** |

- **Phase 1 is the reliable value for the client's TAs** (sponsor PR + trade, deduped, ranked, so-what) and ships first.
- **Phase 2 structured pilot → SABCS (Tier 1, breast) and ASH/EHA (Tier 1, heme)** where Crossref carries bodies;
  Tier-2 (ESMO/ASCO/EASL/AASLD) structured cards arrive at embargo-lift only.
- Seasonal testing tax: time the MVP to land just before a flagship congress; capture raw snapshots for an offline
  replay corpus. Calendar/embargo curation = ongoing human-owned opex.
- Verify items carried forward: content_type has TWO writers (`enrich_tasks.py:334` + `scripts/backfill_feed_phase0.py:58`);
  drop `_surfaced_via_congress_tab` (routing_basis carries no tab); `llm_vocab_block` is a function not a field.

---

## 5. Honest client framing (final)

Yes — congress coverage ships as: **timely, de-duplicated, materiality-ranked congress readout monitoring inline in
your BC/MASH feeds (robust, weeks), with full structured endpoint cards where the data is machine-available — strongest
for SABCS (breast) and the hematology congresses, and at embargo-lift elsewhere.** Embargo-safe, ToS-clean,
no parsed numbers promised for every abstract. That claim survives a knowledgeable client's scrutiny.
