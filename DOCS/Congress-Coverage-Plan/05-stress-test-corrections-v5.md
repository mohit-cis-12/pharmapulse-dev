# Congress Plan — Stress-Test Corrections (v5)

**Date:** 2026-07-01 · **Status:** Corrected build-ready plan after adversarial verify + red-team (iteration 4).
Supersedes the relevant parts of v2/v3 where noted. The architecture still holds; three load-bearing
assumptions were wrong and are corrected here. Most code claims verified CONFIRMED against real source.

---

## 0. Verify corrections (fold into the build docs)

- **`content_type` has TWO writers, not one.** Confirmed at `workers/enrich_tasks.py:334` AND
  `scripts/backfill_feed_phase0.py:58`. The Phase-1 `derive_content_type` host-branch fix covers both
  IF backfill also routes through `derive_content_type`; verify and patch both call sites.
- **`llm_vocab_block` is a FUNCTION, not a model field** (`app/indications.py:247`, injected at
  `app/llm.py:55,373` and `enrich_tasks.py:200`). Auto-injection of tracked-area vocab is real
  (mechanism confirmed); only the wording in v2 was off.
- **`routing_basis` does NOT carry a tab prefix; tab is not recovered via `matched_rule_id` anywhere.**
  Confirms the earlier caveat: DROP `_surfaced_via_congress_tab`; rely on the `event_type` + host branches.
- **All read-side anchors CONFIRMED:** `feed.py:243/331/335` sidecar wiring, `schemas/feed.py:24/37/87`
  (`TrialChangeField`/`TrialChangeSidecar`/`FeedNewsItem.trial_change`), `trial_change_feed.py:34/39/50/76`
  (`DEFAULT_MIN_MATERIALITY=50`, `extract_nct`, `_sidecar_from_rows`, `sidecars_for_ncts`),
  `main.py:40/124` router registration. `source_type_enum` name confirmed (`source.py:65`).
  Alembic head confirmed: `revision='0002_matched_company'`, `down_revision='0001_initial'`.

---

## 1. DATA SOURCING — the backbone is NOT uniform (plan-changing, HIGH)

Empirically tested against the live Crossref API. Abstract-body deposit splits cleanly by society:

| Tier | Society / journal | Crossref `abstract` body? | Consequence |
|---|---|---|---|
| **Tier 1 (works)** | **ASH / Blood** (7/8 sampled had full Background/Methods/Results/Conclusion + abstract #); **EHA / HemaSphere** (4/8) | **Yes** — machine-readable structured text, license-clean via Crossref deposit | Structured endpoint extraction is viable |
| **Tier 2 (title-only)** | **ESMO / Annals of Oncology** (0/5); **AASLD / Hepatology** (0/8); **ASCO / JCO** (mixed, ~3/6, legacy-skewed) | **No** — DOI + title + authors only | **No text to extract structured facts from** |

**The problem:** the recommended starter set — BC_HRP (ESMO/ASCO/SABCS) and MASH (EASL/AASLD) — is
almost entirely **Tier 2**. The hematology congresses where the backbone actually works (ASH/EHA) were the
*optional* ones. **PubMed/MEDLINE does not index conference abstracts at all**, and EuropePMC inherits that
gap, so they do **not** rescue the oncology/hepatology bodies. And by **embargo design**, only *titles* exist
in any compliant channel pre-session anyway.

**Corrections:**
1. **Stop claiming a uniform "license-clean structured-facts backbone."** Tier it by verified deposit
   behavior. "License-clean via Crossref deposit" applies ONLY to Tier 1 (Blood, HemaSphere). Tier-2 bodies
   live on the society/Elsevier portal under stricter licensing — that is NOT covered by the Crossref TDM grant.
2. **For BC_HRP / MASH (Tier 2), the reliable structured-fact source is the sponsor PR + trade synthesis**
   (Endpoints/Fierce/STAT) — i.e. the **Phase-1 narrative path is the real value engine for these TAs**, not
   abstract bodies. Abstract bodies for Tier 2 arrive only at/after embargo lift, via the portal (separate
   licensing) or the eventual full paper.
3. **If a structured-abstract showcase is wanted, pilot it on ASH/EHA** (Tier 1) where Crossref carries bodies.
4. **Verify AACR (Cancer Research) and EASL (J Hepatology) ISSNs** with the same `select=abstract` Crossref
   probe before committing them to any tier.
5. **Instrument coverage:** count items-with-title vs items-with-body per congress; show a coverage % in admin;
   render title-only items as an explicit "metadata-only / awaiting body" state, never silently dropped.

---

## 2. JOIN KEY — must be `nct_id`, not `meeting_code+abstract_number` (plan-changing, HIGH)

The trial-change vertical works because **NCT is regex-extracted at READ time from the article's own URL/text**
(`trial_change_feed.extract_nct`, `feed.py:253`, `articles.py:129`) — there is **no producer-side tagging**.
A sponsor PR / trade article **almost never prints an abstract number**, and its URL is an outlet URL, so an
`extract_abstract_number(url,title)` returns null on ~all feed articles → **the sidecar would attach to nothing**
(the silent-empty-feed failure mode this codebase has hit twice).

**Corrections (revises v2 §C.1 and §F.3):**
- **Primary attach key = `nct_id`.** Reuse `extract_nct` verbatim; build `sidecars_for_ncts`-equivalent that
  filters `WHERE nct_id IN (...)`. The abstract record carries its NCT; the PR/trade piece usually mentions it.
- **`meeting_code` + `abstract_number` become STORED secondary/display columns** on `congress_change`
  (provenance, populated from the abstract library — NOT parsed from the news article).
- **Model:** `nct_id String(32)` **indexed = primary lookup**; `meeting_code`/`abstract_number` indexed-but-secondary;
  unique key `(nct_id, meeting_code, abstract_number, field, version_to)`.
- **Asset + meeting-name fuzzy match = tertiary**, confidence-gated, surfaced as "possibly related" (mirror the
  existing `indication_source`/`indication_confidence` provenance), **never** the authoritative inline diff.
- **Caveat (size before build):** some abstracts have no NCT (preclinical/RWE/posters) and some PRs omit it →
  NCT-only under-covers. Quantify NCT-presence on a real sample of target congress PRs first; use fuzzy recall as
  a labeled, lower-trust secondary for the NCT-less remainder.

---

## 3. EMBARGO GATE — must be article-layer + centralized, not sidecar-only (plan-changing, HIGH)

The v2 fail-closed gate wraps only the CongressAbstract sidecar — but in this codebase the sidecar is the
**least** leaky surface. Confirmed ungated leak paths around it:
- **(a) host article body** — `ArticleDetail.cleaned_text` rendered at `ArticlePage.tsx:503`, and feed `summary`,
  pass through zero embargo check.
- **(b) dedup "also reported by N sources" cluster** — `duplicates_for` (`feed.py:209-240`) /
  `articles.py:144-153` list every clustered source incl. an embargo-breaking leaker's title+URL; worse, if the
  leaker is scraped first it becomes the cluster PRIMARY.
- **(c) cached LLM `summary`/`so_what`/`materiality`** in `ArticleAIAnalysis` (`feed.py:179,201-203`,
  `articles.py:114`) — a materiality 95 + "strongly positive readout" so_what communicates the embargoed result
  even without the verbatim number, and persists across requests.
- **(d) titles** — `_row_to_item` always sets `title`/`headline` with no gate; outcome-bearing titles exist.
- **(e) `fetch_article_fulltext`** (`articles.py:280-323`) — on-demand scrape+store of the FULL body, a fresh
  ungated path; and feed vs article are separate code paths that can drift (false-green).

**Corrections (revises v2 §F):**
1. **Do not feed embargoed abstract text to the enrichment LLM until lift** — gate at the enrich/worker stage so
   the inference is never computed early.
2. **Centralize ONE decision** `embargo_hidden(article, now)` / `redact_for_embargo(detail)` and call it from
   `_feed_rows`, `get_article`, **and** `fetch_article_fulltext` (block the on-demand fetch while embargoed). Add
   an `embargo_at` predicate to the same WHERE that already excludes filtered_out/duplicate (`feed.py:289-293`).
3. **While embargoed, blank** `summary`/`so_what`/`key_facts`/`materiality` in BOTH `_row_to_item` and
   `get_article`; treat `ArticleAIAnalysis` fields as embargoed data; re-enrich/unblank after lift.
4. **Filter the dedup cluster by embargo** — exclude embargoed-linked RelatedArticles; never let an embargoed-linked
   article be chosen as the dedup PRIMARY.
5. **Don't blanket-trust titles** — simplest: hold the whole abstract-linked item until lift; or run an
   outcome-bearing-title classifier (numbers/p-values/"meets|misses primary endpoint"/"% reduction"), fail-closed.
6. **Parity test:** assert the same embargoed article returns no result-bearing fields on `/feed/{ind}` AND
   `/articles/{id}`, and that fetch-fulltext refuses.

**Important scoping nuance:** a publicly-released sponsor PR is the sponsor's own disclosure — we do not embargo
legitimately public content. The gate governs **congress-abstract-derived data WE add/extract/cluster**: never
surface the *abstract's* structured numbers (or an inference over them) before lift, and never let our dedup or
enrichment re-disseminate a third-party embargo breach. This keeps the design sane (we don't hide public PRs) while
closing the real holes above.

---

## 4. EFFORT — re-priced ~2-2.5x (plan-changing, HIGH)

The "low risk because it clones the trial-change vertical" framing is the biggest estimate flaw. Trial-change was
cheap for reasons that **do not transfer**: the diff/grade ENGINE already existed (the shipped ticket was only a
~130-line read-side bridge + UI); it rode ONE free, structured, versioned API (CT.gov v2 JSON); and it had a
perfect, free, globally-unique join key (NCT) in every URL. Congress is **greenfield**: bespoke per-society
connectors (this codebase already documents ~93% of scrapy sources extracting only boilerplate; the live feed runs
on Google Alerts/News, not direct scraping), open-ended LLM abstract extraction + hallucination control, fuzzy
entity resolution (drug code↔INN↔brand, sponsor hierarchies), and a **seasonal testing constraint** (end-to-end
validation only possible during live congress windows).

| | v2/v3 claim | Corrected |
|---|---|---|
| Phase 1 (narrative inline) | ~1 week | **~2-3 weeks** |
| Phase 2 (structured vertical) | ~5-7 weeks | **~12-18 weeks** |
| Total to rich vertical | ~8-11 weeks | **~3.5-5 months (1 engineer)** |

Plus: **calendar/embargo curation is ongoing opex** with human ownership (no clean API; the system already LLM-scrapes
conference dates from news), and **each congress is its own multi-day connector+resolution workstream**, not a config
row. Time the MVP to land **just before a flagship congress** as the live integration gate, and **capture raw
HTML/PDF snapshots during the live window** to build an offline replay corpus so later fixes are regression-testable
off-season.

---

## 5. Revised recommendation

1. **Lead with Phase 1 (narrative inline, ~2-3 wks).** For the client's actual TAs (BC_HRP, MASH = Tier 2), this is
   not a "beachhead" — it is the **primary, reliable structured-fact path** (sponsor PR + trade synthesis,
   de-duplicated, materiality-ranked, so-what), because the abstract bodies aren't machine-available pre/at-embargo.
   This is where the real, defensible value is now.
2. **Phase 2 structured extraction, keyed on `nct_id`, with the centralized article-layer embargo gate.** Pilot the
   structured-abstract showcase on **ASH/EHA (Tier 1)** where Crossref carries bodies, and/or deliver Tier-2
   structured cards **at embargo lift**. Budget **~3-4 months** and gate go-live on a live congress.
3. **Honest client framing:** timely, de-duplicated, ranked congress **readout monitoring inline** (robust now);
   full structured endpoint cards **where the data is machine-available, at embargo lift** — explicitly NOT beating
   embargoes and NOT promising parsed numbers for every abstract.

---

## 6. Remaining unknowns to resolve during build
- NCT-presence rate on a real sample of target-congress PRs/abstracts (sizes the join-key coverage).
- AACR (Cancer Research) + EASL (J Hepatology) Crossref abstract-deposit tier (run the probe).
- Exact PG enum type confirmed `source_type_enum`; the off-season disable path is `check_source_health()` — read its
  consecutive-failure logic to exempt seasonal congress sources.
- Licensing/ToS per target congress for any Tier-2 body acquisition beyond Crossref.
