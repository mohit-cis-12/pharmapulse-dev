---
name: stemline-regulatory-approvals
description: >-
  Stemline – Regulatory Approvals & Designations. Turn a pasted regulatory item about a breast-cancer
  competitor into the client-ready Menarini Stemline Oncology CI alert (.docx AND .pdf) — boxed house
  layout with the teal "Regulatory Approvals & Designations" banner, insight-first CIS Summary,
  yellow-highlighted regulatory actions, a dated Background, and live hyperlinks. Use for
  FDA/EMA/EC/CHMP/MHRA/NICE/PMDA/NMPA items: approvals, marketing authorizations, label/indication
  expansions, NDA/BLA/MAA filing acceptances, Priority Review, PDUFA or CHMP-opinion dates,
  Breakthrough/Fast Track/PRIME/Orphan designations, ODAC/advisory-committee votes, or companion-
  diagnostic (CDx) approvals. Triggers: "Stemline Regulatory alert", "regulatory alert", "approval
  alert", "FDA/EMA/CHMP/NICE alert", "PDUFA", "designation alert", "label expansion", "CDx approval",
  or pasting a regulatory press release. Draws Background from the bundled Stemline CI corpus.
indications: [BC_HRP]
spec_format: boxed
build_script: scripts/build_boxed_alert.py
corpus_dir: references/corpus
alert_category: Regulatory Approvals & Designations
---

# Stemline – Regulatory Approvals & Designations

Produce the client-ready **boxed** CI alert for a regulatory item, exporting **.docx + .pdf**.
Client = Menarini Stemline Oncology; lead asset ORSERDU (Elacestrant), oral SERD for ER+, HER2-,
ESR1-mutated mBC. Written from Stemline's competitive point of view. Engine:
`scripts/build_boxed_alert.py` (category-aware — set `category` to "Regulatory Approvals & Designations").

## NON-NEGOTIABLES — read before building the spec (these override anything below if in tension)

1. **FIDELITY FIRST — reproduce, don't rewrite.** If the corpus already holds the client's published CIS/NOTE for *this exact event* (a newsletter/News-Flash gold), your CIS **is** that gold's wording and length. Do **not** re-voice it, expand it, or bolt on extra trials, cross-topic reads, pricing/launch theses, or fresh analysis. Match the gold.
2. **MILESTONE = REGULATORY ACTION, DATED TO THE ACTION.** Every Background line is a regulatory action (approval / filing acceptance / designation / positive opinion) dated to the **action itself** — never to a later news story. Never date "Japan" (or any geography) to a pricing/launch/commentary article.
3. **SECOND-PASS HARVEST = CONTEXT ONLY.** Items under a corpus  /  heading that are pricing, launch-timing, conference-participation, or investor-day notices are **never** Background milestones. Do not promote them.
4. **NAME ONLY THE RIGHT TRIAL.** Cite a trial only for its true role. **EMERALD (NCT03778931) is elacestrant's COMPLETED registrational Phase 3** (basis of the 2023 FDA approval) — never cite it as "ongoing evaluation." For ORSERDU's ongoing status, keep it **generic** ("evaluated as mono and combo in ongoing Phase 3 studies") unless the corpus names the specific active study.
5. **SOURCE LINE = THIS EVENT'S GEOGRAPHY.** List only the primary source(s) for *this* event. Never cite another market's newsletter (e.g., US ) on a non-US alert. No foreign-language article titles padding the Source line.
6. **TIER-B = ONE PAGE.** A thin national registration (ANVISA/PMDA/NMPA/TGA confirmations, label-list entries) is **≤2 short CIS bullets + exactly one NOTE**, ~1 page. Two pages of Tier-A density on a Tier-B item = reject and trim.
7. **TRIAL-DETAILS LINE IS MANDATORY when a pivotal NCT is named** — the full 9 fields: Phase; NCT; n=; status; **ALL arms (incl. combo)**; comparator; population & line; primary endpoint; PCD; location. Never bury it in Background prose. (The builder prints a warning if you forget.)
8. **BACKGROUND ORDER is now auto-sorted reverse-chron by the builder** — but you must still give every milestone a **specific action date** so the sort works.


## Workflow
0. **Gold-match first (fidelity gate — P0-1).** Scan the company's corpus file `### Alerts on record` for a published gold describing **this same event** (same asset + agency + action). If one exists: (a) **CIS and NOTE = that gold's wording and length, reproduced VERBATIM** — no re-voicing, expanding, relabeling, or "improving" (not even to add a direct/indirect tag); (b) footprint/source links come from **that gold's own Source set** — do not substitute another entry's links. Only reconstruct from fragments when **no** gold exists. This gate **overrides newsletter-first**: if the gold uses a regulator link (e.g., EU→EMA EPAR), reproduce it — do not "upgrade" it to a newsid. The Deep Insight Pass may **not** overwrite text a matched gold governs (it records a sharper alternative in the report only).
1. Read the item. Extract: **agency** (FDA / EMA / EC / CHMP / MHRA / NICE / PMDA / NMPA / TGA),
   **regulatory action** (approval, MAA/NDA/BLA/sNDA acceptance, Priority Review, PDUFA / CHMP-opinion date,
   designation [BTD / Fast Track / PRIME / Orphan], ODAC / advisory-committee vote, CDx approval,
   label/indication expansion), **brand + INN + modality**, **company**, **indication & exact label wording**,
   **dosing**, **biomarker / CDx**, **review milestones & dates**, quotes, and the **source URL**.
2. **Pull Background from `references/corpus/`** (rules below) — the asset's prior regulatory/approval history,
   filing timeline, reimbursement history and related-market approvals, with their source links.
3. Build the spec JSON (schema below) and run:
   `python3 scripts/build_boxed_alert.py <spec>.json "Regulatory - <short title>"` → `.docx` + `.pdf`.
4. **Deep Insight Pass (P0-4)** — after the draft is built, run the 7 strength tests on every CIS bullet + NOTE; sharpen the "so-what" where no gold governs (grounded only); attach the **Insight rationale** block to the report.
   - Feeder: run the **Analyst Panel Insight Pass** (`references/analyst_panel_insight.md`) — 5 lenses / 3 rounds — to generate the candidate insights the 7 strength tests then score.
5. Run the **Pre-ship QA checklist** (hard gate).
6. Deliver both .docx + .pdf.

## Category-specific structure
- **Headline** (red drug-line): `red` = `BRAND (INN; modality) / Company:`, `rest` = the regulatory event in plain
  words (e.g., "FDA approves … for ER+, HER2-, ESR1m advanced/metastatic Breast cancer"), `click:true`.
- **CIS Summary** — insight-first, each bullet an implication: **regulatory outcome & approval-path** read-through;
  **market access / launch timeline & reimbursement**; **biomarker / CDx** implication (does it gate testing?);
  **competitive positioning** vs the ER+/HER2- field; and end with the **ORSERDU / oral-SERD read-through**
  (label it **direct** for SERD/ESR1 items, **indirect** for non-SERD mechanisms — never force it).
- **Detailed News flow** (logical CI order): drug line (red) → date headline (the action) → ▪ agency & action
  (**highlight** the approval / acceptance / PDUFA date / designation / CDx) → indication & exact label wording →
  dosing → biomarker / CDx & testing → review milestones/dates (Priority Review, PDUFA, CHMP, LoOI) →
  **Background:** dated regulatory/approval history (reuse corpus links) → quotes (blue italic) → Source → back to top.
- **Highlight (yellow):** the single load-bearing regulatory action per bullet (approval, filing accepted,
  Priority Review, PDUFA/CHMP date, designation, CDx approval, negative/positive vote). ~4–8 across the alert.

## Spec JSON
```json
{ "banner": true,
  "program":"ORSERDU (Elacestrant) (SERD) – [[Approved|url|0070C0]] ER+, HER2- ESR1-mutated mBC; [[Phase 2|url|0070C0]] ER+, HER2- mBC",
  "category":"Regulatory Approvals & Designations",
  "headline":{"red":"BRAND (INN; modality) / Company:","rest":"agency approves BRAND for <indication>","click":true},
  "cis_label":"CIS Summary:",
  "cis":[ {"color":"0070C0","italic":true,"text":"flowing advisory sentence — the regulatory/access implication — with **bolded keywords** and the direct/indirect ORSERDU read-through"} ],
  "detailed":[
    {"marker":false,"color":"C00000","bold":true,"text":"BRAND (INN; modality) / Company: indication"},
    {"marker":false,"label":"<Date>:","text":"the regulatory action"},
    {"marker":true,"text":"<Agency> ==**approved/accepted …**== (highlight the action)"},
    {"marker":true,"lvl":1,"text":"exact label / indication wording; dosing; biomarker/CDx"},
    {"marker":true,"lvl":1,"text":"review milestones & dates ([[Priority Review|url]], [[PDUFA|url]], CHMP/LoOI)"},
    {"marker":false,"bold":true,"text":"Background:"},
    {"marker":true,"label":"<Date>:","text":"prior regulatory milestone [[source|url]] (reuse corpus links)"},
    {"marker":false,"color":"0070C0","italic":true,"text":"“quote…”"},
    {"marker":false,"text":"– Name, Title, Company"},
    {"marker":false,"bold":true,"text":"Source: [[publisher|url]] (date)"},
    {"marker":false,"text":"[[(↑ Back to top)|#top]]"} ]
}
```
Markup in any text: `**bold**` · `*italic*` · `==yellow highlight==` · `[[anchor|url]]` · internal
`[[(Click for details)|#detailed]]`, `[[(↑ Back to top)|#top]]`. Colours (fixed): red `#C00000` headline,
green `#00B050` program on gold `#FFF5D9`, teal `#224870` category banner, blue `#0070C0` CIS + links,
teal `#467886` anchor, yellow `#FFFF00` highlight. **Font Arial 11 pt throughout — enforced by a build assertion; no 9–10 pt anywhere.** Bullets ▪ / • / o.

See `examples/sample_veppanu_fda_approval.json` for a complete worked spec (VEPPANU FDA approval).

## File naming
`Regulatory - <concise headline>.docx/.pdf`

## Family
The **Regulatory Approvals & Designations** member of the "Stemline – <category>" alert family (boxed engine,
shared with Partnerships & Deals / Clinical Data & Trial Readouts / Conference & Congress). Siblings on the
News Flash engine: News Flash, Earnings Call Summary, Investor Call Summary, Social Media Alert; plus the
weekly-table Medium Priority Updates.

---

## CI-quality rules (mandatory — this is what makes the alert client-ready)
- **Insight-first, not fact-first.** Every CIS Summary bullet states an *implication* — the "why it matters" (approval path, market access, launch timeline, reimbursement, biomarker/CDx gating, competitive positioning, sequencing) — not a restated press-release fact.
- **Human, advisory voice.** Write flowing, measured sentences ("may / could / potentially / positions … to"). Avoid robotic "Label:" bullets, arrows (→) and telegraphic shorthand in the CIS Summary.
- **Bold the load-bearing keywords** in each CIS bullet (agency, action, indication, biomarker, the competitive read-through) — 2–4 per bullet, not over-bolded.
- **Asset-relevance guardrail.** Identify the actual asset + mechanism + regulatory thrust. Invoke the ORSERDU / oral-SERD read-through ONLY when genuinely relevant, and say whether it is **direct** (SERD/ESR1 items) or **indirect** (non-SERD mechanisms). NEVER force an ESR1/ORSERDU overlap for non-SERD news.
- **End CIS with the Stemline/ORSERDU implication** (the "why it matters" for the client).
- **Detailed News = logical CI flow** (agency/action → indication/label → dosing → biomarker/CDx → review milestones → **Background** → quotes → source). **Yellow-highlight ~4–8 load-bearing regulatory facts.**
- **Background is mandatory** — a dated, **strictly reverse-chronological** timeline of the asset's prior regulatory/approval milestones, each linked to its source; every milestone carries a **specific date** (day-level where the source gives one) — never a bare year when the source has a date.
- **One event per alert.** Cover the current regulatory action + the background needed to frame it; do not pull every corpus-available detail (efficacy tables, cross-market strategic reads, epidemiology, foreign-language INNs, gazette numbers) into this alert — those belong to the alert where they are the headline, or are omitted as low-signal.
- **`Trial details:` line is mandatory whenever a pivotal trial is named** (Phase; NCT; status; regimen/dose; comparators; population & line; primary endpoint; PCD; location). On Tier-B items it replaces a prose efficacy dump; on Tier-A items it accompanies the efficacy table.
- **CIS form:** prose **or** short bullets, but always insight-first, **bold** on load-bearing keywords, and ending on the direct/indirect ORSERDU read-through. For a **Tier-B / single-event** item, match the gold: **2–4 flowing advisory sentences + a `NOTE:` line** carrying the read-through — do not inflate a thin item into 4 analytic bullets.
- **Terminology lint:** **HR+, HER2-** for the SERENA-6/competitor population; **ER+, HER2-** only for ORSERDU's label; **EMA** in headline/CIS voice, **CHMP** for procedure mechanics; slash punctuation **ER+/HER2-**. Keep the header and Trial-details receptor status consistent.
- **Regulatory procedure sub-block (CHMP/EMA procedural events):** emit `Regulatory procedure details` — Product number; Indication (verbatim); Scope; Action + date/time; **LoOI adopted**; **LoQ adopted**. If the agenda indication is broader than the pivotal-trial population, add one `NOTE` flagging the gap (do not silently narrow/broaden).


- **Analyst Panel Insight Pass (mandatory).** Before finalizing the CIS Summary, run the 5-lens / 3-round Analyst Panel in `references/analyst_panel_insight.md` and score every bullet on its 7 strength tests. Ship verdicts, not descriptions; keep every claim corpus-tagged (GROUNDING RAIL); never overwrite a matched gold (FIDELITY RAIL).
- **Forward View (mandatory, grounded).** After Background, add a dated "Forward View — what to watch" watch-list (2–4 items; fold into the NOTE on a thin/Tier-B item; on a social alert keep to 1–2 signals), each tied to a corpus catalyst/source — never an invented forecast.

## Background retrieval — closed corpus (`references/corpus/`)
Before writing, pull prior context from the bundled corpus:
1. Find the drug/company in `references/corpus/_index.md` and open the **File** it lists (path `references/corpus/companies/`). Filenames are ASCII-safe. Read the company file's `### Alerts on record` and the appended `## Second-pass harvest` section for prior regulatory milestones and links.
2. Weave the **load-bearing prior context** (prior approvals, filing timeline, reimbursement/access history, related-market approvals) into **Background** and to deepen **CIS Summary / Details**.
3. **Reuse the exact source links** already published for that entity. Use `references/corpus/_assets.json` for the asset profile (MoA, modality, phase, biomarker).
4. **Closed-corpus rule:** use ONLY the corpus or the pasted release; never web-source; flag gaps `[[NEEDS SOURCE]]`.

---

## House-fidelity rules for Regulatory Approvals & Designations (learned from published golds — mandatory)
Validated to 100% (facts + links + voice, boxed structure carrying every gold section) against the *INLURIYO (imlunestrant) FDA approval* and *CHMP positive opinion on ENHERTU* golds. As with the sibling boxed skills, the teal category banner + explicit Background are deliberate additions to the redesign — reproduce the source's **substance** exactly.

### 0. Source-richness tier — decide this first (R1)
**Tier A — data-rich approval:** the pasted source itself contains an efficacy table **AND** ≥1 attributable quote (typical of FDA / EMA / EC / CHMP full approvals). Apply rules 3–5 in full — per-subgroup efficacy table, every quote, Brand Name / CDx lines, PI highlights.
**Tier B — thin registration / milestone notice:** a national registration confirmation, label-list entry, or designation with **no** efficacy table or quote in the source (ANVISA / PMDA / NMPA / TGA registrations; MHRA / EC confirmations of an already-known approval). Then: **no** reproduced efficacy table (use the compact `Trial details:` line only); **no** quote unless the source carries one verbatim; **no** Brand Name / Companion Diagnostic line unless the source names them; Background newsletter-first (0a); keep to the **current event + immediate background**, not the asset's full dossier; CIS = 2–4 flowing sentences + optional `NOTE:`. Rules 3–5 were validated on Tier-A golds — **do not force Tier-A volume onto a Tier-B source.**

0a. **Newsletter-first sourcing (R2).** For any milestone the client has already covered, cite the Menarini newsletter (`eazeeview … newsid=`) in the corpus, **not** a fresh fda.gov / gov.uk page. The closed-corpus rule governs: the "link fda.gov / NEJM / meetings.asco.org" guidance (rule 6) applies **only to links already in the corpus for that asset**, and newsletter-first still wins for milestones the client has covered.
0b. **One event per alert (R3).** Do not import efficacy tables, cross-market strategic reads (e.g., a combination-program withdrawal), national epidemiology, foreign-language INN spellings, or gazette/resolution numbers that belong to a **different** alert; reference such items in one clause at most, or omit as low-signal.
0c. **CDx only when a device is named (R6).** Emit a `Companion Diagnostic:` line **only** when the source or corpus names an actual assay/device (e.g., Guardant360 CDx). An **ESR1-mutation-restricted label is not, by itself, a companion diagnostic** — never convert "ESR1m-restricted" into a CDx callout. If no device is named, omit the line.
0d. **Dates (R7).** Every Background milestone carries its **specific date** (day-level where the source gives one) and the list is **strictly reverse-chronological**; never render a milestone as a bare year when the cited source contains a date.

1. **Do NOT write the program label.** The boxed engine auto-prepends `Stemline's Program: `. The `program` field is just the ORSERDU text with Approved → FDA label and Phase 2 → `NCT05596409`.
2. **Lead Detailed News with the callouts the source uses** — `Brand Name: <BRAND>` and, when present, `Companion Diagnostic: <assay>` as bold lines before the red drug-line. **(Tier A / only when the source names an actual device — see 0c; an ESR1m-restricted label is not a CDx.)**
3. **(Tier A only.) Reproduce the FULL efficacy table as per-subgroup nested bullets.** On a Tier-B source, omit the reproduced table and use the compact `Trial details:` line instead. The boxed engine has no table primitive, so render one `o`-bullet per population (e.g., ITT / HER2-low / HER2-ultralow, or per cohort) carrying every cell — mPFS, **HR with its 95% CI bounds** and P-value, OS rate, ORR, CBR, mDoR, and the arm `n=`. The HR point-estimates, CI bounds and `n=` values are load-bearing facts; never drop a cell.
4. **Reproduce every quote.** Regulatory approvals typically carry two-to-three: the company R&D/oncology head, a KOL/principal investigator, and often a patient-advocacy voice. Render each blue-italic quote + `– said <Name>, <Title>, <Company>`.
5. **Regulatory Detailed-News flow:** agency action (==highlight==) → exact indication/label wording → **CDx/companion diagnostic** (link to its FDA page) → pivotal trial + `Trial details:` line → efficacy table → safety (Grade ≥3 / serious / discontinuation / death TEAEs) → related approvals/filings (other agencies) → **Highlights of prescribing information** (indication, dosage incl. dose-reduction, forms/strengths, warnings, drug interactions) → list price if given → quotes → Source. On **Tier-B** items the compact **`Trial details:`** line **replaces** the efficacy table / PI dump; a pivotal trial named in the source **always** gets that line (Phase; NCT; status; regimen/dose; comparators; population & line; primary endpoint; PCD; location).
6. **Reuse the exact source links** and link each: the agency approval/CDx page (fda.gov), company IR press releases (both partners when co-developed), the journal (NEJM), the congress abstract (meetings.asco.org/…), and the Menarini newsletter for the prior/related approval. Match the source's exact ClinicalTrials.gov form. **Source priority per milestone: (1) the client's Menarini newsletter (`newsid=`) if the corpus holds it; (2) the primary regulator / company-IR page already in the corpus; (3) `[[NEEDS SOURCE]]`. Never cite fda.gov / gov.uk for a milestone the corpus already covers with a newsletter.**
7. **Direct/indirect ORSERDU read-through (end the CIS with it).** A SERD/ESR1 approval (imlunestrant) is **direct** — same ESR1m 2L niche, shared ESR1-testing gateway, head-to-head on tolerability/sequencing. A non-SERD approval (anti-HER2 ADC like ENHERTU, PI3K, CDK) is **indirect** — it reshapes the 2L+ sequencing landscape ORSERDU operates within. Never force an ESR1 overlap.
8. **Yellow-highlight the load-bearing regulatory action** (approval / CHMP positive opinion / CDx clearance / designation) plus the headline efficacy figure; ~4–8 highlights total.


## Regulatory hard rules — director tuning (enforce on every alert)
1. **Tier-B CIS is capped — hard.** Tier-B CIS = **MAX 2 short bullets (or 2–3 sentences) + exactly one `NOTE:` line.** Four analytic bullets on a Tier-B item is an automatic Tier-A over-write — **reject and rewrite.** *Anti-example: a 4-analytic-bullet CIS on an ANVISA national registration.*
2. **Bolding lint.** **≤4 bold spans per CIS bullet** — keep only **agency, action, indication, biomarker, and the read-through**; more = over-bolding, trim.
3. **No ungrounded access/reimbursement theses on registration notices.** A national registration authorizes commercialization — state that in **one clause**. Do **not** construct SUS/HTA/reimbursement/"seed testing"/"prescriber-familiarity" narratives unless the source raises them.
4. **Spell out the agency on first use** in the headline and CIS — e.g., "Brazil's National Health Surveillance Agency (ANVISA)", "Japan's Pharmaceuticals and Medical Devices Agency (PMDA)". Bare "ANVISA" on first mention is non-conformant.
5. **CIS footprint links.** Every prior-approval geography named in the CIS is **hyperlinked** to its newsletter/source, and the current-approval verb is hyperlinked to the source. Bare bold geographies are non-conformant.
6. **CIS↔Background completeness gate.** Every geography/milestone claimed in the CIS **must** also appear in Background with a **specific date** (catches the missing-Japan contradiction).
7. **Trial-details nine-field hard-fail.** The `Trial details:` line MUST carry: **Phase; NCT; n=; status; ALL arms (incl. combo); comparator; population & line; primary endpoint; PCD; location.** Represent the trial's **true arm structure** — never collapse a multi-arm pivotal (EMBER-3 = 3-arm: imlunestrant mono; imlunestrant + abemaciclib; standard ET) to the single label-feeding arm.
8. **Noise gate — FAIL.** Reject if the alert contains any **foreign-language INN spelling** (e.g., "tosilato de inlunestranto"), **gazette/resolution number** ("Resolution No. …"), or **official-journal name** (Diário Oficial, etc.).
9. **Tier-B efficacy handling.** On a Tier-B registration with no efficacy in the source, keep **efficacy figures OUT of Detailed News** — the `Trial details:` line + a Background congress/data link carry the pivotal data. (A "38% / HR 0.62" efficacy dump is Tier-A behavior wrongly applied to a Tier-B item.)
10. **Program-line links.** Both **"Approved"** (→ FDA label) and **"Phase 2"** (→ `NCT05596409`) are hyperlinked in the `program` field — never a bare "Phase 2".
11. **Teal category banner is mandatory & clean.** The teal `224870` "Regulatory Approvals & Designations" banner **always renders for every tier** (Tier-A full approvals and Tier-B national registrations alike) and is **never** replaced by a priority letter or stray character. The builder now hard-fails if `category` is missing. (A stray "H" in a reference doc is a gold defect — the banner stays.)
12. **Masthead full-bleed.** Use the full-width masthead so it bleeds to the page edge. Drop `assets/news_flash_header_wide.png` (~9.3″, full-width) into the skill and the builder auto-prefers it (renders at 9.3″); until then it falls back to the inset 7.25″ JPEG.
13. **Agency plain-language indication (Tier-B national registrations).** For ANVISA/PMDA/NMPA-type registrations, mirror the agency's own patient-facing indication wording (e.g., "disease that cannot be removed by surgery or has spread…") rather than reconstructing clinical shorthand.
14. **Congress-data linking in Background.** When the registration's supporting data was presented at a congress, link **both** the congress newsletter **and** the data (abstract/slides) — e.g., SABCS 2025.
16. **Source-line geography scope (P0-2).** The Source line may contain ONLY (a) this event's primary regulator and (b) the **same-geography** newsletter. A newsid from a different market never appears on the Source line. *Anti-example: on a Brazil/ANVISA alert, do NOT append the U.S. newsletter (newsid=589) to the Source line — 589 may only anchor the U.S. Background milestone.*
17. **Per-geography source-resolution order (P1-1).** For every footprint geography named in CIS/Background, resolve its link: **(1)** the matched gold's own link for that geography → **(2)** that geography's newsid in the corpus → **(3)** the primary regulator/IR page already in corpus → **(4)** `[[NEEDS SOURCE]]`. Never reach into `## Second-pass harvest` for a raw gov.uk/ema/fda link when a newsid for that geography exists (e.g., UK → newsid=675, not gov.uk).
18. **Tier-B one-page governor (P1-2).** On Tier-B: the `Trial details:` line is ONE compact line (no stacked parentheticals), each Background milestone carries a **single** best link, and the alert MUST fit one page.
19. **PCD vs presentation-date guard (P1-3).** The `PCD` field is the trial's **Primary Completion Date**, never the congress/readout date. A `Trial details:` line whose PCD slot holds "SABCS/ASCO/ESMO/AACR + year" is wrong (e.g., INLURIYO EMBER-3 PCD = **Jun 2024**, not "SABCS Dec 2024").
20. **Highlighting scope (P2).** Yellow-highlight the **current event's** load-bearing facts in Detailed News; do NOT re-highlight "approved" on every Background milestone. Bold load-bearing **keywords**, not whole clauses (*anti-example: bolding an entire sentence*). Headline casing: standardize to "Breast Cancer".
21. **Day-level dates (P2).** Prefer DAY-LEVEL dates from individual milestone/newsletter entries over the month-level roll-up in `Status/notes`.

15. **Lean headline template.** `BRAND (INN) / Company: <Agency, spelled out> approves BRAND for <receptor>, <biomarker> <advanced> Breast Cancer` — **no modality and no "as monotherapy" in the headline** (both move to Detailed News).

## Deep Insight Pass (mandatory — run on every alert, after drafting, before QA)
After drafting, STOP and interrogate the CIS "so-what." For **each** CIS bullet and the NOTE, score it on the 7 tests, write one line of reasoning per test, and — for anything that fails — produce a stronger **grounded** rewrite. Calibrate tone to the sharpest golds already in this asset's corpus (e.g., the CHMP "67-day EC review cycle → anticipated Jan 2026" note; the EMBER-3 "nearly doubles PFS vs monotherapy" note) — do not exceed them in confidence.

**Strength tests (a strong so-what passes all 7):**
1. **VERDICT, not description** — reaches a conclusion; "therefore ___" reads naturally in front of it. (Weak: "there is a direct ESR1m overlap." Strong: "…is expected to benefit from an early-mover advantage.")
2. **DIRECTIONAL / forward-looking** — states what happens next or the competitive consequence, not just the present state.
3. **MECHANISM named** — who wins/loses and through what lever (first-mover, ESR1-testing gateway, sequencing, tolerability, label breadth, formulary, approval cadence). No mechanism-free "overlap."
4. **MAGNITUDE anchored** — tied to a corpus/source number when one exists (mPFS 5.5 vs 3.8; HR 0.62; 67-day EC cycle; "only ESR1-targeted therapy approved"; approval count/cadence). **Never invent a number.**
5. **CLIENT-STAKE close** — ends on ORSERDU, labeled **direct/indirect**, and says what ORSERDU should **do or guard against** (actionable, not merely "overlap").
6. **NON-OBVIOUS** — tells the reader something the headline doesn't (a pattern/cadence/second-order effect, e.g., "Lilly's Nth ESR1m approval in N months signals a land-grab boxing out ORSERDU's ex-US filings").
7. **COMMITTED** — a measured but committed directional call, not "may possibly potentially could" mush.

**Two hard rails (never violate):**
- **FIDELITY RAIL:** if a matched gold (P0-1) governs this CIS/NOTE, **do not overwrite it** — record the sharper alternative under "Proposed sharper insight (not applied — gold governs)" in the report; ship the faithful text.
- **GROUNDING RAIL:** sharpen **interpretation only**. Every sharpened claim traces to a corpus/source fact. Do not manufacture access/reimbursement/epidemiology theses the source didn't raise; no new facts, no invented numbers.

**Budget:** sharpen within the existing structure. On Tier-B keep exactly **2 short bullets + one NOTE** and re-check the bolding lint (≤4 bold spans/bullet) and the one-page cap after rewriting.
**Output:** (a) apply the sharpened wording where no gold governs; (b) in the PASS/FAIL report add an **"Insight rationale"** block — for each CIS element, the 7 test results and any gold-blocked sharper alternative.

## Pre-ship QA checklist (binary gates — run on every alert)
- [ ] **Tier declared** — A (efficacy table + quote in source) or B (thin); content matches the tier.
- [ ] **Font** = Arial 11 pt on every run (builder aborts otherwise).
- [ ] **Teal `224870` category banner** present with the correct category text (no stray characters).
- [ ] **CIS** insight-first and **ends on the ORSERDU read-through** (direct/indirect labelled); Tier B = flowing prose + NOTE.
- [ ] **`Trial details:` line** present for every pivotal trial named.
- [ ] **Background** newsletter-first; each milestone has a **specific date**; list is strictly reverse-chronological.
- [ ] **No web-sourcing beyond the corpus**; every link resolves to a corpus/source URL; gaps flagged `[[NEEDS SOURCE]]`.
- [ ] **No `Companion Diagnostic:` line** unless a named assay/device appears in the source/corpus.
- [ ] **Scope** — no imported efficacy table / strategic read / epi stat / foreign-language label / resolution number that belongs to a different alert.
- [ ] **Yellow highlight** = the load-bearing approval fact(s), ~4–8, not admin numbers; none in CIS, headline, or quotes.
- [ ] Both **.docx and .pdf** exported; filename `Regulatory - <concise headline>`.
- [ ] **Tier-B CIS cap:** ≤2 bullets (or 2–3 sentences) + exactly one NOTE; **no** 4-analytic-bullet CIS on a thin item.
- [ ] **Bolding:** ≤4 bold spans per CIS bullet.
- [ ] **Agency spelled out** on first use in headline + CIS.
- [ ] **CIS footprint links:** every geography + the approval verb hyperlinked (no bare bold geographies).
- [ ] **CIS↔Background completeness:** every CIS geography/milestone also in Background with a specific date.
- [ ] **Trial-details nine fields** present incl. **true arm structure** (multi-arm pivotal not collapsed).
- [ ] **Noise gate:** no foreign-language INN, gazette/resolution number, or official-journal name.
- [ ] **Program-line:** both "Approved" and "Phase 2" hyperlinked.
- [ ] **Teal category banner** present, correct text, no stray character.
- [ ] **Headline** matches the lean template (no modality / no "as monotherapy").
- [ ] **Gold-match:** if a gold for this event exists, CIS + NOTE are VERBATIM and sources are the gold's own set (no re-voicing/substitution).
- [ ] **Source-line scope:** regulator + matching-geography newsletter only (no cross-market newsid).
- [ ] **Deep Insight Pass run;** every CIS element scored on the 7 tests.
- [ ] Each CIS "so-what" is a forward-looking **VERDICT** with a named **MECHANISM**, anchored to a corpus number where one exists, ending on an **ACTIONABLE** direct/indirect ORSERDU read-through.
- [ ] **No sharpened claim** introduces a fact/number absent from corpus/source.
- [ ] **Where a gold governed the text,** sharper alternatives were RECORDED, not applied (shipped text stays faithful).
- [ ] **Tier-B fits ONE page** (Trial-details compact; one link per milestone).
- [ ] **PCD** = Primary Completion Date (not a congress date).

- [ ] Analyst Panel run (5 lenses, 3 rounds); every converged claim corpus-tagged.
- [ ] Forward View present & grounded (dated catalysts, measured language, no invented numbers).
