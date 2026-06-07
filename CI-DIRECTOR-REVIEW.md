# CI Scientists — Senior CI-Director Feature Review

**Date:** 2026-06-06 · **Environment:** staging (`:8001`) · **Reviewer lens:** senior pharma competitive-intelligence director
**Method:** full Playwright walkthrough of every surface + read-only DB/API probes. **No changes were made** — this is a collation of findings for you to triage.

Legend: 🔴 high (trust/decision-impacting) · 🟠 medium · 🟡 low/polish · 💡 enhancement ("could be").
Each item is **Needs to change** (a defect/risk) or **Could be** (an upgrade). Nothing here is fixed yet.

---

## 1. Executive summary

The platform's *plumbing* is now solid — every surface loaded with **0 HTTP / page / console errors**, the funnel/metrics are honest, the competitor list is de-NIH'd, skills generate, and AI-model selection is consolidated. The remaining gaps are about **the quality and trustworthiness of the intelligence itself** — which is exactly where a CI director judges the product.

Five themes dominate, in priority order:

1. **Enrichment is running degraded — 40% of articles got rule-based (non-LLM) enrichment.** This is the upstream root cause of most entity/quality junk below.
2. **Entity hygiene is not client-grade** — "Placebo", "Colorado", compound codes, MoA classes and junk acronyms appear as tracked companies/products/molecules.
3. **Signals & Catalysts are dominated by low-value academic CT.gov noise and are not differentiated by impact** — the flagship "monitoring → intelligence" outputs don't yet triage.
4. **Numbers disagree across screens** (relevance %, catalyst counts, trial-changes) — erodes trust the moment a director cross-checks.
5. **No visibility/control of real LLM spend, and slow generation** — the expensive cloud calls aren't even costed.

If only three things are fixed: **(a) enrichment reliability, (b) entity hygiene, (c) signal/catalyst impact-ranking.** Everything else is downstream of these.

---

## 2. Cross-cutting themes (the high-leverage ones)

### 🔴 A. Enrichment is 40% degraded (heuristic fallback)
- **Evidence:** `article_ai_analysis.model_version` = `ollama:gemma3:4b` on 124 rows, **`heuristic-fallback` on 82** (40% of 206). LLM Costs screen corroborates (124 LLM calls, 82 heuristic, $0.38/30d).
- **Why it matters:** the 82 heuristic rows get rule-based headlines/summaries/event-type/**entity extraction** — this is almost certainly where `Placebo`, `mrs`, `Colorado`, `GKT1190` etc. come from. The collation model (local Ollama `gemma3:4b`) is evidently not reliably reachable in staging, so two of every five articles are enriched without an LLM.
- **Needs to change:** make collation resilient — (1) a reliable collation model (a cheap cloud model as default or fallback instead of "heuristic"), (2) surface a health indicator + retry/backfill for heuristic-enriched rows, (3) the heuristic NER should not emit junk entities (gate it).
- 💡 **Could be:** a "re-enrich" action on any article/feed once a real model is configured, and a dashboard tile "% enriched by LLM vs heuristic (last 24h)".

### 🔴 B. Entity hygiene is below client-grade
- **Companies (default, commercial-only):** still includes `UW Madison`, `AP-HP`, `Canon Medical Systems`, `Danaher Corporation` (tools/device, not drug devs), `Colorado` (a US state), `GKT1190` (a **compound code** mis-typed as a company), `Community Health Advocates`, and **`N/A`** ranks #10 in Analytics Top Companies.
- **Products:** `Placebo` (8 articles), `PrEP` (2) — placebo arms / prevention regimens extracted as tracked assets.
- **Molecules:** MoA **classes** mixed in (`glp-1`, `glp-1 receptor agonist` listed *separately* — same thing, un-normalized) plus junk acronyms `mrs`, `dti`, `cdt`, `bdnf`.
- **Why it matters:** Competitors, Analytics "Top Companies/Molecules", Insights "share of voice/momentum" all read these tables. A director demoing this sees "Placebo" and "Colorado" as competitors.
- **Needs to change:** (1) extend the non-commercial/junk filter (place names, `^[A-Z]{2,3}\d+$` compound codes, `N/A`/null, tools/device firms), (2) normalize molecule classes vs molecules and merge obvious dupes (`glp-1` ≡ `glp-1 receptor agonist`), (3) drop `Placebo`/`PrEP`/biomarker acronyms from product/molecule extraction. (Most of this disappears once **A** is fixed.)
- 💡 **Could be:** an admin "entity review" queue — surface new entities for one-click confirm/merge/suppress before they hit the competitor list.

### 🔴 C. Signals & Catalysts are noise-dominated and not impact-ranked
- **Signals:** 28 total — **22 `trial_status_change` + 6 `high_impact_event`**; the other signal types the UI advertises (**Coverage spikes, New entrants**) never fire. Scores are clustered **3.8–4.2** (no differentiation) and many are academic/non-competitive (`Lauren Whitehurst — Ethanol PHASE3 AUD`, etc.). The Brief shows all of them at "score 4.2".
- **Catalysts:** **207 of 208 are CT.gov `trial_readout`; 113 (54%) have academic sponsors** (university/hospital/VA/affiliated). Only **1 conference**, **0 PDUFA/regulatory** catalysts. The "catalyst calendar" is mostly academic trial primary-completion dates.
- **Why it matters:** these are the headline "intelligence" deliverables. A director can't act on a flat list where an academic Phase-2 completion and a competitor's Phase-3 readout look identical.
- **Needs to change:** (1) materiality-rank signals/catalysts by phase × sponsor-class × asset-tracked (industry, lead asset, late phase = high), (2) actually generate the missing signal types (coverage spike, new entrant, deal), (3) default Catalysts to industry/tracked-asset and high-materiality; keep academic behind a toggle, (4) widen the signal score scale so it discriminates.
- 💡 **Could be:** "catalysts in my watchlist / my indications next 30/60/90d" as the default lens; PDUFA/AdComm sourced from FDA calendars, not just CT.gov.

### 🟠 D. Numbers disagree across screens (trust killer)
- **Relevance:** Manage-Keywords says **"0 filtered off-topic · 100% kept"**; Analytics says **on-topic 34%**; ingest pass 97%. Three different "relevance" numbers a director will cross-check.
- **Catalysts:** Brief says **"1 Catalyst (14d)"**; Intelligence→Catalysts says **"208 upcoming"** (different horizons, but unexplained on-screen).
- **Trial changes:** per-feed **"Trial changes — No trial changes yet"** while Signals shows **28 trial changes** and `trial_status_history` has **475 rows**. The per-feed view is reading a different/empty source.
- **Needs to change:** one definition of "relevant/on-topic" surfaced consistently; the per-feed Trial-Changes view must read the same detector that feeds Signals; label time-horizons on every count.

### 🟠 E. LLM spend is invisible where it's expensive; generation is slow
- **Costs screen tracks only collation** (ollama `$0.38` + heuristic `$0`). The **cloud alert/skill/brief/battlecard calls (gpt-5.5)** — the genuinely expensive ones — are **not tracked at all**, so the "$0.38" is reassuring but wrong as a total.
- **Latency:** battlecard **32s**, brief narrative **13s** (measured). Long blocking waits with a spinner.
- **Needs to change:** meter token usage for the alert profile (cloud) too, broken out by feature (alerts/skills/brief/battlecard/agent). **Could be:** stream long generations (battlecard/brief) and/or cache; show a per-feature monthly spend + a budget guardrail.

### 🟠 F. The "Agent" is a search-list, not an analyst (inconsistent)
- "Which competitors had Phase 3 readouts this quarter?" returned **"15 article(s) clinical readout in the last 90 days · most recent: …"** — a templated count + recency list that ignores "Phase 3" and "competitors" and includes academic AUD studies and a T2D (zenagamtide) item. (Other phrasings *do* synthesize well, e.g. the Madrigal-MASH question.)
- **Needs to change:** the structured-query path should respect phase/entity-class filters and synthesize rather than dump a recency list; off-topic/academic items should be excluded from competitive answers.
- 💡 **Could be:** suggested follow-ups, and "answer scoped to my watchlist/indications".

### 🟠 G. Mechanism-of-action classification coverage is low
- In the MASH landscape, **"Other / undisclosed" = 74 of 109 assets (68%)**; similar in AUD/ALD. The Phase×Mechanism matrix — the centerpiece of the landscape — leaves most assets unclassified.
- **Needs to change:** improve MoA classification coverage (LLM-assisted from trial intervention text + asset corpus). 💡 **Could be:** let an analyst assign/override MoA for an asset; persist it.

### 🟠 H. Summarize history is per-browser, not per-user
- "Sync History" is empty in a fresh session even though alerts were generated — it's client-side (SQLite/localStorage). A director switching devices, or the team, loses their generated alerts.
- **Needs to change (or decide):** persist Summarize history server-side per user (it already persists News/article alerts server-side — Summarize is the odd one out).

---

## 3. Feature-by-feature review

### Brief (Morning Brief)
- **Observed:** "since 3 days ago" (the 72h floor works), 6 high-priority / 28 signals / 1 catalyst(14d) / 9 awaiting review; "What changed" = trial status changes. Narrative took **13s** and was still "Writing your brief…" at first paint.
- 🔴 **Needs:** "What changed" is **entirely trial-status-changes at flat score 4.2** — the brief reads as a CT.gov changelog, not a leadership brief. Rank by impact and mix in deals/high-priority news (the 89bio/Roche deal and Madrigal data should out-rank an academic trial suspension).
- 🟠 **Needs:** the 13s narrative blocks the hero panel; stream it or show the structured counts immediately while it writes.
- 💡 **Could be:** "compared to last week" deltas; one-click "email me this brief".

### News — Home & Feed
- **Observed:** Home previews each feed by **recency**, so the first things a director sees are H.C. Wainwright conferences (Low/"Other") and an **Innovent obesity** item (off-topic). Lenses work: Leadership 3 / On-topic 46 / Everything 94.
- 🟠 **Needs:** Home preview should lead with **materiality**, not date — show the Leadership/on-topic items, not conference/obesity noise.
- 🟡 **Needs:** default feed lens vs the count shown ("94 items" = Everything) — make the default On-topic explicit and show "(of 94)".
- 💡 **Could be:** a single cross-indication "All feeds" leadership view on the Home screen.

### News — Article detail
- **Observed:** left rail = feed list; right = analysis; **Run CI Skill** only (Generate CI Alert removed per your request — confirmed gone). So-what, comments, original-body fetch present.
- 🟡 **Needs:** after a skill run the output modal auto-opens, but there's no persistent "Open output" once closed (only Download .docx / re-run). Consider a lightweight "view last output" on the skill row.
- 💡 **Could be:** show the matched background-intel snippet inline so the analyst sees *why* a company was matched.

### News — Feed settings (Sources / Coverage / Filter / Allowlist / Keywords / Criteria / Recipients / Trial-changes / Muted)
- **Observed:** genuinely strong, transparent controls — Source Manager (264 monitored, 6 need attention, health check), Coverage "tick what each lens shows", News Filter (required-topic keywords), Trusted-sources allowlist, Keyword groups, Alert-criteria matrix, Muted shelf (reversible/logged). This is the most mature area.
- 🟠 **Needs:** **Trial changes** screen says "No trial changes yet — run the detector" while 475 history rows + 28 signals exist (see Theme D) — broken/empty view.
- 🟡 **Needs:** Manage-Keywords "0 filtered off-topic / 100% kept" contradicts the 34% on-topic reality (Theme D).
- 🟡 **Needs:** Recipients empty + the one existing Workflow has "no recipients" → **nothing is actually being delivered to anyone**; worth a setup nudge/empty-state CTA.
- 💡 **Could be:** "test send" for a feed's alert; per-source "why is this degraded" detail.

### Summarize (Intelligence Desk / Templates / Background Intel / Alert Debrief)
- **Observed:** skill + template generators, Advanced options, 6 skills, 37-company Background Intel library, Alert Debrief (learns intel from shipped alerts). Skill generation works (verified earlier).
- 🟠 **Needs:** **Sync History is per-browser** (Theme H) — empty in a fresh session.
- 🟡 **Needs:** the "LLM Temperature: 0.1 (Strict)" badge is cosmetic — the configured alert model (gpt-5.5) ignores temperature; the badge implies control that isn't applied.
- 💡 **Could be:** show which Background-Intel company a generation matched, and a "corpus freshness" date per company.

### Competitors (Browse / Watchlist / Insights / Collections / Entity / Battlecard / So-What)
- **Observed:** companies/products/molecules browse, non-commercial toggle (works), entity detail with BY EVENT TYPE / BY INDICATION (now content-derived), trial table, battlecard, So-What, merge, CSV export, follow.
- 🔴 **Needs:** entity junk (Theme B) — most visible here.
- 🟠 **Needs:** **Insights "Competitive momentum" is degenerate** — every entity shows **"+100%"** (prior period was 0) and it includes NLM/NIAAA/NIDA (the non-commercial filter isn't applied here). "Cooling" is empty. As shown it's not usable.
- 🟠 **Needs:** Battlecard **32s** generation with a blocking spinner (Theme E).
- 🟡 **Needs:** asset-profile sponsor list is lowercased and includes NIDDK (non-commercial) — cosmetic + classification.
- 💡 **Could be:** battlecard export to .pptx/.docx; "compare two assets side by side".

### Intelligence (Landscape / Catalysts / Signals / Deals / So-What)
- **Observed:** Landscape is the strongest analytic surface — Phase×Mechanism matrix, Whitespace-vs-my-assets, Trending, academic-hidden counts, indication switch (MASH/AUD/ALD/ALL), CT.gov refresh. Deals correctly captured the 89bio/Roche acquisition.
- 🔴 **Needs:** Signals & Catalysts noise/ranking (Theme C); MoA "Other/undisclosed" 68% (Theme G).
- 🟠 **Needs:** Deals = **only 1 item** — deal/partnership detection is sparse; a director expects licensing/option deals too, not just the one acquisition.
- 💡 **Could be:** Whitespace → "who's in the gap" drilldown; landscape export; alert me when a new asset enters a mechanism I compete in.

### Agent (RAG)
- **Observed:** cites sources; off-topic trials excluded from retrieval (verified earlier).
- 🟠 **Needs:** inconsistent answer quality / list-not-analysis on structured queries (Theme F).
- 💡 **Could be:** scope-to-watchlist, conversation memory, "draft an alert from this answer".

### Workflow
- **Observed:** "Daily CI Digest" (review-first, 07:00 UTC, all indications, **no recipients**); New-workflow form is comprehensive (content/trigger/schedule/indications/event-types/min-priority/window/watchlist/delivery/send-mode).
- 🟠 **Needs:** the only workflow has no recipients and is review-first → it just files a digest into the review queue; **nothing ships**. Plus the digest bundles off-topic items (zenagamtide T2D, academic CT.gov) because it isn't materiality/on-topic gated.
- 💡 **Could be:** workflow "preview last run" inline; per-workflow on-topic/min-materiality gate.

### Pipeline Console (Overview / Analytics / Review / Sources / Search / Alerts / Articles / Costs / Duplicates)
- **Observed:** Overview funnel now honest (raw 211 → articles 211 → on-topic 70 → enriched 206 → alerts 9); Analytics shows both ingest-pass 97% **and** on-topic 34% + "Administrative" event type; Review Queue (9, human-in-loop); Sources registry; keyword+semantic Search; Alerts log; Article stream; Costs; Duplicates.
- 🔴 **Needs:** **Costs blind to cloud spend** (Theme E); Analytics Top Companies still shows `UW Madison`, `AP-HP`, **`N/A`** (Theme B).
- 🟠 **Needs:** **Duplicates over-merges** — three distinct EASL items ("Poster", "Oral", "Late-Breaking") collapsed at 88–90% as duplicates; and the top cluster is the **Madrigal inducement-award** administrative filing (noise that shouldn't be prominent). Tune the dedup threshold / exclude administrative.
- 🟡 **Needs:** Article stream still surfaces clearly off-topic items as "processed" (Movement Disorders, MYELOMATCH myeloid cancer) — expected given 34% on-topic, but a "hide off-topic" default would help.
- 💡 **Could be:** Search saved-queries; per-source cost; funnel drill-through to the articles at each stage.

### Admin (Team & Access / AI Models)
- **Observed:** clean. AI Models = 3 profiles (collation/alert/scrape), provider radios + **model dropdowns with cost hints** + Custom (your recent change), key handling. Audit log clean.
- 🟡 **Needs:** AI Models is admin-only now; a member with `config.ai_models` has no path to it (by design, but note). Consider a read-only "current models" view for non-admins.
- 💡 **Could be:** per-profile "test connection" button (catches the Ollama-down → heuristic-fallback problem in Theme A *before* it silently degrades enrichment).

### Global (Notifications / density+dark mode / Report-an-issue / Command palette / latency)
- **Observed:** bell shows 37 (mostly trial-change notifications), dark/compact toggles, Report-an-issue (now a mailto), command palette + shortcuts.
- 🟠 **Needs:** notifications are **dominated by low-value trial-status changes** (same noise as Signals) — a director's bell at "37" trains them to ignore it. Rank/group notifications by impact.
- 🟡 **Could be:** "mark all read" / per-type notification preferences.

---

## 4. Prioritized index (for your triage — pick what to action)

**P0 — trust & correctness (fix first)**
1. Enrichment reliability — eliminate the 40% heuristic fallback (Theme A).
2. Entity hygiene — companies/products/molecules junk + normalization (Theme B).
3. Signal/Catalyst impact-ranking + de-noise academic CT.gov (Theme C).
4. Metric consistency — relevance %, catalyst counts, per-feed Trial-changes (Theme D).

**P1 — analyst value**
5. LLM cost metering for cloud (alert) profile + budget visibility (Theme E).
6. Agent: synthesize & filter on structured queries (Theme F).
7. MoA classification coverage (Theme G).
8. Insights "momentum" calc (degenerate +100%); Brief impact-ranking.
9. Deals/partnerships detection breadth; Duplicates over-merge.

**P2 — polish / completeness**
10. Summarize history server-side (Theme H).
11. News Home leads with materiality; default-lens labeling.
12. Latency UX (stream battlecard/brief); notification ranking; recipients/delivery setup nudges.
13. AI-models "test connection"; entity-review queue; battlecard export.

---

## 5. Evidence appendix (read-only, this session)
- Enrichment: `model_version` ollama 124 / heuristic-fallback 82 (40%).
- Products: `Placebo` (8), `PrEP` (2) tracked as assets. Molecules: `glp-1`/`glp-1 receptor agonist` un-merged; junk `mrs`/`dti`/`cdt`/`bdnf`.
- Companies (junk): `Colorado`, `GKT1190`, `N/A`, `UW Madison`, `AP-HP`, `Canon Medical Systems`, `Danaher`.
- Signals: 22 trial_status_change (score 3.8–4.2) + 6 high_impact_event (4.0); coverage-spike/new-entrant never fire.
- Catalysts: 207 trial_readout + 1 conference; 113/208 (54%) academic sponsors; 0 PDUFA.
- `trial_status_history` = 475 rows, yet per-feed "Trial changes" view shows none.
- Landscape MASH: 74/109 assets "Other/undisclosed" MoA.
- Latency: brief narrative 13.0s, battlecard 32.0s, feed 4.0s.
- Walkthrough: 0 HTTP≥400, 0 page errors, 0 console errors across ~46 surfaces. Screens captured in `tests/shots-review/`.
