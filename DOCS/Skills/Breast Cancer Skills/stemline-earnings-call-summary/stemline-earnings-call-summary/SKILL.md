---
name: stemline-earnings-call-summary
description: >-
  Stemline – Earnings Call Summary. Turn a pasted quarterly earnings release, results summary, or earnings-call transcript for a breast-cancer competitor into the Menarini Stemline Oncology Earnings Call Summary alert (.docx AND .pdf) in the News Flash house format. Triggers: "Stemline Earnings Call Summary", "earnings call summary", "Q1/Q2/Q3/Q4 earnings", "quarterly results alert", or pasting an earnings press release / transcript for a tracked company (Arvinas, AstraZeneca, Novartis, Pfizer, Lilly, Roche, Gilead, Daiichi, Celcuity, Olema, etc.).
---

# Stemline – Earnings Call Summary

Produce the client-ready Menarini Stemline Oncology **Earnings Call Summary** alert (.docx + .pdf) in the
News Flash house format (Stemline banner → Index → Stemline's Program → headline → CIS Commentary →
Detailed News → Source → Back to top). Client = Menarini Stemline Oncology; lead asset ORSERDU
(Elacestrant). Written from Stemline's competitive point of view. Engine: `scripts/build_newsflash.py`.

## Earnings-specific structure
- **Headline** (black bold, no red): `<Company> Q<x> 20YY Earnings Call` + `(Click for details)` — set `headline` with **no `red`**, `rest` = the call title, `click:true`.
- **CIS Commentary** — financial + clinical read-through and the competitive implication for ORSERDU / the SERD landscape.
- **Detailed News** — a disease-area subheader (`plain` bold, e.g. "HR+, HER2- metastatic Breast Cancer"), then `<Company> Q<x> Earnings Call (date, time)` (`plain` bold), then:
  - `**Key Financial Results**` with ▪ → • → o → ▸ deep nesting for revenue/expense/cash detail (paired YoY values).
  - `**Pipeline Updates:** <asset>` with ▪ → • → o; highlight regulatory items (NDA acceptance, PDUFA) in yellow.
- Keep figures paired ("$41.9M vs $102.4M").

See `examples/sample_earnings_arvinas_q3.json` for a complete worked spec.

## Colour system (fixed — handled by builder)
| Element | Colour |
|---|---|
| Index / Detailed News bars | grey **#EDEDED**, black bold text |
| "Stemline's Program" line | green **#00B050** on gold **#FFF5D9** bar |
| Drug headline / Detailed drug line | red **#C00000** |
| CIS Commentary label + bullets | blue **#0070C0** (label bold-italic, body italic) |
| Date in date-headline | blue **#0070C0** bold; rest black bold |
| Hyperlinks / anchor term | blue **#0070C0** / teal **#467886**, underlined |
| Key-data highlight | yellow **#FFFF00** |
| Body text | black **#000000** |
Font **Arial 11**; bullets **▪ / • / o / ▸**.

## Markup (inside any text field)
`**bold**` · `*italic*` · `==yellow highlight==` · `[[anchor|https://url]]` · internal jumps
`[[(Click for details)|#detailed]]`, `[[(↑ Back to top)|#top]]` · optional link colour `[[t|url|0070C0]]`.

## Block types  (spec = `{"blocks":[ ... ]}`)
`header` · `bar`{text,bookmark} · `program`{text} · `headline`{red?,rest,click} ·
`label`{text} · `cbullet`{text,lvl} · `drugline`{text} · `datehead`{date,rest} ·
`dbullet`{text,lvl 0/1/2/3} · `quote`{text} · `plain`{text} · `table`{title,header[],rows[][],green_cols[]} · `source`{text} · `backtop`
Put `"bookmark":"top"` on the Index bar and `"bookmark":"detailed"` on the Detailed News bar.
`table` renders a real bordered Word table (grey bold header row, bold product names, and the columns listed in `green_cols` shown in green **#00B050** — use it for marketed-product sales grids).
`▪`=lvl0 · `•`=lvl1 · `o`=lvl2 · `▸`=lvl3.

## Highlighting rule (yellow)
Bold + yellow the single load-bearing fact in a Detailed-News bullet (key figure, regulatory
action, topline result, designation) — ~1 per bullet. **Also highlight the one load-bearing clause
inside each Q&A answer** (the benchmark, endpoint, competitive comparison or timing the analyst was
digging for — this is where the densest CI lives). Budget **scales with the alert** — ~1 per Detailed-News bullet AND exactly 1 per Q&A answer (small biotech alert ~12–18; a full multi-asset call with a 9-exchange Q&A ~20–30; see the Pre-delivery completeness audit). Never highlight in CIS Commentary, the headline, or prepared-remark quotes.

## Build & deliver
`python3 scripts/build_newsflash.py <spec>.json "<output base>"` → `.docx` + `.pdf` (both delivered).
Never invent facts; link real URLs (press release, ClinicalTrials.gov, agency). Full visual spec in
`reference/formatting_rules.md`. Part of the **Stemline – <category>** alert family (News Flash engine).


## File naming
`Earnings Call Summary - <subject>.docx/.pdf`

---

## CI-quality rules (mandatory — this is what makes the alert client-ready)
- **Insight-first, not fact-first.** Every CIS Summary/Commentary bullet states an *implication* — the "why it matters" (commercial expansion, physician adoption, patient access, competitive positioning, franchise impact, reimbursement, market entry, sequencing) — not a restated press-release fact.
- **Anchor every CIS bullet in a concrete dated catalyst or figure** (e.g. "enrolment completes 4Q24; topline 4Q24/1Q25", "$1.37B VERZENIO, +32%") — NOT generic strategy prose ("positions the franchise to…"). The archived alerts win on specificity: named trials, named comparators (Palbo vs Atirmo), exact dates and dollar figures. Keep the implication AND the hard peg.
- **Human, advisory voice.** Write flowing, measured sentences ("may / could / potentially / positions … to"). Avoid robotic "Label:" bullets, arrows (→) and telegraphic shorthand in the CIS Summary.
- **Bold the load-bearing keywords** in each CIS bullet (parties, deal terms, franchise, reimbursement, the competitive read-through) — 2–4 per bullet, not over-bolded.
- **Asset-relevance guardrail.** Identify the actual asset + mechanism + strategic thrust of the news. Invoke the ORSERDU / oral-SERD read-through ONLY when genuinely relevant, and say whether it is **direct or indirect** (e.g., "does not directly alter the SERD landscape, but…"). NEVER force an ESR1/ORSERDU overlap for non-SERD news.
- **End CIS with the Stemline/ORSERDU implication** (the "why it matters" for the client).
- **Detailed News = the earnings CI flow**: disease-area subheader → `<Company> Q<x> Earnings call (date, time)` → **Key Financial Results** → **Pipeline Updates** (per asset, with Trial-details lines) → prepared-remark **quote** → **full Q&A** → **Source** → back-to-top. (No Background section — see above.) Yellow-highlight load-bearing facts throughout per the Highlighting rule (~12–18 across a full alert, incl. one per Q&A answer).
- **NO Background timeline in earnings alerts.** The earnings format runs financials → pipeline → Q&A → source; it does **not** carry the dated milestone timeline used by approval/data News-Flash alerts (present in only ~2% of the earnings archive). Weave prior context inline into CIS / Details instead of a standalone Background section.

## Source retrieval (live + corpus)
The earnings alert is built from the **live source**, deepened with the corpus. Order of operations:
1. **Primary source = the quarterly earnings press release.** If pasted, use it. If only a URL/company is given, fetch it — IR pages are JS/Cloudflare walls that time out, so retrieve the **wire-service mirror** (globenewswire.com / prnewswire.com / businesswire.com) via web search, or the SEC 8-K sales/earnings exhibit. Financials + pipeline live here.
2. **Q&A = the earnings-call transcript**, NOT the press release. Pull it from `fool.com/earnings/call-transcripts`, Insider Monkey, or Seeking Alpha; if JS-blocked, drive the **webcast replay in a browser** (the webcast/registration URL the user provides IS the replay — drive it, don't just cite it). **Secondary aggregators and WebFetch summaries UNDER-RETURN Q&A — never treat them as complete: first establish the true number of analyst questions, then capture every tracked-asset one.** (See house-fidelity rule 5 and the Pre-delivery completeness audit.)
3. **Trial-detail fields** (n, arms, primary outcome, PCD, geography): use the earnings release's stated values first (point-in-time); otherwise the trial registry (ClinicalTrials.gov / EU CTR). Prefer the **contemporaneous** value ("as of <call date>") over drifted live-registry numbers.
4. **Corpus (`references/corpus/`) = background depth + reused links.** Find the drug/company in `_index.md`, open `companies/<File>.md`, weave load-bearing prior context into CIS/Details, and **reuse the exact source links** already published for that entity. Use `_assets.json` for the asset profile (MoA, modality, phase, biomarker).
5. **Never invent facts.** Link only real URLs; flag any gap `[[NEEDS SOURCE]]` rather than filling it.

## House-fidelity rules for Earnings Call Summaries (learned from the published-alert archive)
> **Before shipping, run the Pre-delivery completeness audit at the end of this file** — the recurring high-severity misses are thin Q&A, incomplete trial-detail fields, missing peak-sales/TAM, and inverted currency order.
1. **Headline is black** (no red drug-line): `<Company> Q<x> 20YY Earnings Call` + `(Click for details)`.
2. **Detailed News opens** with a bold disease-area subheader (e.g., "HR+/HER2- Metastatic Breast Cancer"), then `<Company> Q<x> Earnings call (<date>, <time>)`.
3. **Key Financial Results** deep-nest ▪→•→o→▸; keep every figure **paired YoY** ("$44 M vs $24.3 M"); report BOTH the quarter AND the **year-to-date cumulative** (9-month for a Q3 call, 6-month for Q2, full-year for Q4) — the archived alerts always carry the YTD line alongside the quarter; and **break down the major expense MOVEMENTS** (the $ drivers, not just totals — e.g. "$40.8M R&D increase: $26.7M employee/consulting incl $13.1M commercial headcount, $14.1M clinical + Pfizer milestone"). Yellow-highlight the load-bearing figures (opex, net loss, cash).
   - **Loss-making / pre-commercial issuers** (biotechs — Arvinas, Olema, Atossa, Celcuity, etc.): report **GAAP net loss + EPS AND non-GAAP adjusted net loss + EPS** (both Q and FY), plus **net cash used in operating activities** (the true burn) and cash/runway. These four lines are house-standard for biotechs.
   - **Profitable big pharma:** lead with total/US/ex-US revenue growth **decomposed into volume / price / FX**, segment splits, R&D (as % of revenue), marketing/S&A, net income + GAAP & non-GAAP EPS, and the **full guidance metric set** (revenue, performance margin, tax rate, EPS — every range fully denominated), plus marketed-product sales (rule 3a).
   - **Japanese / non-calendar fiscal reporters** (Daiichi Sankyo, Eisai, Ono — FY ends March): they report **half-year / 9-month CUMULATIVE** figures, not a discrete standalone quarter ("Q2 FY2025" = H1 cumulative). Present the cumulative period vs the prior-year same period, in the **reporting currency (¥) with a USD conversion**, plus the **current-FY per-product revenue forecast** the deck gives (e.g. ENHERTU ¥694.2B) in place of a multi-year peak-sales figure. Report growth at both actual and constant-FX where given.
3a. **Marketed-product sales as a table** — render **every tracked/competitor product**, INCLUDING newly-launched assets even at small $ (e.g. INLURIYO $14M in its first quarter — competitor launch traction is high-value CI, never drop it): `<Product>` × `<region: Global/US/Intl>` × `<Q current / Q prior / % change / FY current / FY prior / % change>`, with **% change in green** — emit a **`table` block** (`green_cols` on the %-change columns; the engine renders a real bordered Word table with a grey bold header). Keep **all** cells (current, prior, %chg, and the FY/YTD pair) — never drop the comparator or a product. (A paired-`o`-bullet fallback is still acceptable for a single product or when a table is overkill.)
   - **When the source discloses only current-period $ + % growth** (no prior-year absolute per product — common in AZ/older big-pharma medicine tables), carry the current $ + the % growth (and constant-FX where given) as the table cells; leave the prior-absolute cell blank rather than fabricating it. Keep whatever comparator the source narrates (e.g. Enhertu's).
8. **Financial ranges** — write each endpoint fully denominated ("$61.0 B to $64.0 B", "$2.90 to $3.10"), not compressed ("$61-64 B").
4. **Pipeline Updates — cover EVERY breast-cancer-relevant asset disclosed on the call**, not just the flagship or a pre-known list: approved products, late-stage pipeline, AND next-generation / early assets (e.g. Lilly's **Tersolisib** mutant-selective PI3Kα, PIKALO-1/-2 — a whole asset the first pass missed). Scan the full release + call for every BC asset and give each its own block. **Asset-sweep checklist (run before finalizing):** list every drug/candidate name that appears anywhere in the release, transcript, or product-sales table, then confirm each BC-relevant one has (a) its own Pipeline block and (b) a sales-table row if marketed. Secondary / next-generation assets are the recurring miss and are exactly the competitive signal — e.g. Novartis **ECI830** (CDK2i) & **Piqray**, Lilly **Tersolisib** (PI3Kα), a competitor's second SERD/ADC/degrader. Don't stop at the flagship. Per asset, one `Trial details:` line **per trial, including every sub-study**, in this exact field order → `Phase <n>; [<Trial acronym>](NCT); n=<N>; <recruitment status>; <arm(s) vs comparator>; <indication + line>; Primary outcome: <endpoint>; PCD: <mon-year>; Location: <geo>`. List ongoing studies not yet reporting under a "**Continue enrolment for the following studies:**" group, each its own full line.
4a. **Pivotal / competitor readouts need full efficacy AND safety.** Efficacy as **paired bullets** (arm vs comparator): mPFS / HR / p-value **plus mDOR, ORR (absolute + relative improvement), and the framing** ("highest reported / unprecedented in 2L HR+/HER2- mBC"). Then a **Safety line**: Grade ≥3 TRAE rates vs comparator (e.g. "neutropenia 62.3% vs 0.8%; stomatitis 19.2%; hyperglycemia 2.3%") and the **discontinuation rate** — safety granularity is core competitive intelligence, don't reduce it to "well tolerated." When the readout was presented at a congress (SABCS/ESMO/ASCO), the Grade 3-4 TRAE table lives in the **conference abstract/presentation, not the earnings PR** — retrieve it there (don't settle for "grade 1-2"). Capture **patent/exclusivity runway** when disclosed ("protected until 2042").
4b. **Capture management's forward commercial figures** — per-asset **peak-sales / market-size forecasts** and TAM when given (e.g. "Giredestrant >$3.6B peak sales; the ER+ market is a $20–30B opportunity, adjuvant ~two-thirds"; per-program "$5B+/$10B+"). A competitor's own peak-sales guidance for a direct rival (giredestrant, imlunestrant, palazestrant vs ORSERDU) is high-value CI — put it in CIS and Details.
5. **Reproduce the FULL Q&A verbatim** (Q1…Qn) — do not truncate, do not paraphrase (lightly clean fillers only). The Q&A routinely carries the alert's densest CI — control-arm benchmarks, endpoint expectations, BICR/OS, ESR1m-vs-ITT reads, combo rationale, share-defense and IRA/pricing reads that never appear in the press release. Render as bold `Q#:` (name the analyst/firm when known) then `A:` (name the exec). **The Q&A is NOT in the press release — retrieve the call transcript** (fool.com/earnings/call-transcripts, Insider Monkey, Seeking Alpha; browser-drive the webcast replay if JS-blocked). If a call's Q&A is genuinely unreachable, keep the section and flag `[[NEEDS SOURCE]]` rather than dropping it. Highlight one load-bearing clause per answer (see Highlighting rule). For multi-company alerts, keep only the Q&A exchanges relevant to the tracked disease area / assets — but **do not subset within scope**: if a BC-focused call has 9 analyst exchanges all touching the tracked assets (as Roche's giredestrant calls do), reproduce **all 9**, not a convenient 4–5. These answers carry the market-sizing, KOL-adoption, filing-strategy and de-risking reads that are the point of the alert. When a call carries **no** BC-relevant Q&A, use the terse house line verbatim — "**Q&A sessions: No Q&As relevant to the scope of the project were discussed**" — not a verbose explanation. When a call has many on-topic exchanges spanning distinct themes, **group the Q&A under thematic subheaders** (Clinical data & differentiation / Commercial & market strategy / Adoption dynamics & safety / Lifecycle & pipeline / Global strategy & partnering), mirroring the CIS themes, rather than a flat Q1…Qn list.
6. **CIS = themed sections** with ***bold-italic lead-in labels*** (Financial position / Regulatory inflection / Commercial strategy / Clinical differentiation / Adoption & safety / Lifecycle & catalysts); anchor each in concrete figures (mPFS/HR, $ sales, dates); end with the **ORSERDU / Elacestrant competitive read-through** (e.g., "could threaten the mutation-specific positioning ORSERDU leverages").
7. **Reuse the exact IR links** — deep press-release links (including `#:~:text=` and `?qmodStoryID=`), the webcast/media-server URL, and designation/source pages.
9. **Recent (this-period) milestones are dated and inline** — weave the quarter's regulatory/clinical events (approvals, PDUFA dates, filings, publications, conference presentations) into the pipeline section as a short dated "Achieved milestones" list (e.g. "Jan 2026: FDA accepted NDA, Priority Review, PDUFA July 17 2026"). This is the earnings-format substitute for a Background timeline — current-period events only, NOT a historical milestone history.

---

## Pre-delivery completeness audit (MANDATORY — every gap below has SHIPPED as a real miss)

_Run this against the draft **before exporting**. Each item failed at least once when this skill was first run on **Roche FY2025** vs the human-authored archive alert (`Earning's call previous word alerts/Roche_Q4 2025.docx`). If a prior human alert for the same company exists in that folder or in the corpus, **bench-test against it** — your draft must match its Q&A count, trial-field completeness, and peak-sales/currency treatment before you ship._

1. **Q&A — capture ALL of it, verbatim (the #1 miss).**
   - **Establish the TRUE number of analyst exchanges first**, then confirm every tracked-asset one is reproduced. A large-cap oncology call (Roche/AZ/Novartis/Lilly) that yields only 1–2 captured BC exchanges is a **RED FLAG that the source was truncated** — Roche's giredestrant block runs ~9. Never conclude "the Q&A is sparse" from a secondary source.
   - **Secondary aggregators (Investing.com, MarketScreener previews) and WebFetch's own summarisation UNDER-RETURN Q&A** — they are NOT an acceptable Q&A source. Use the raw transcript (fool.com, Insider Monkey, Seeking Alpha) OR drive the webcast replay in a browser.
   - **The webcast/registration URL the user supplies IS the replay source — drive it, don't merely cite it.** A paywall / JS wall means escalate to the replay, not ship a note.
   - Only after exhausting transcript AND replay may you flag `[[NEEDS SOURCE]]`. Never silently ship a subset.

2. **Every Trial-details line fills EVERY field — omission is a defect.**
   - Order: `Phase; [acronym](NCT); n=N; recruitment status; arm(s) WITH DOSES vs comparator; indication + line; Primary outcome; PCD: mon-yr; Location`.
   - If the deck/PR doesn't state N, doses, status, PCD or geography, **RETRIEVE from ClinicalTrials.gov** — do not drop the field. The archive always carries them, e.g. `evERA; N=373; Active, not recruiting; Giredestrant 30 mg QD + Everolimus 10 mg QD vs ET + Everolimus; ER+/HER2-, ESR1m mBC (2L+); Primary outcome: PFS; PCD: Jul 2025; Location: Global`.

3. **Forward commercial figures are mandatory when they exist.** Sweep the deck for a "forecasted / peak sales / market opportunity" slide AND harvest any peak-sales/TAM already in the corpus for the asset. A direct ORSERDU rival's own guidance belongs in BOTH CIS and Details, e.g. giredestrant `>$3.6B peak sales; ER+ TAM $20–30B, adjuvant ~two-thirds`. (Missed on Roche FY2025 even though `>$3.6B` sat in the corpus.)

4. **Currency = match the entity's prior alert.** For Roche the house convention is **USD-first with the reporting currency in parentheses and the FX rate footnoted**: `$74.1B (CHF 61.5B)`, `*1 USD = 0.83 CHF`. Do NOT invert to reporting-currency-first. Reuse whatever presentation the corpus/prior alert used for that company.

5. **Asset sweep must hit the recurring blind spots:** sub-studies of a pivotal trial (lidERA's giredestrant + abemaciclib ~100-pt and + ribociclib ~200-pt arms), **trial-in-progress posters** at the quarter's congress (INAVO123 TIP at SABCS), and **ex-US approvals** of a US-tracked asset (Itovebi EU approval). Cross-check every asset name against the corpus roster for that company before finalising.

6. **Corpus = reuse FACTS, not just links.** Lift quantified prior context (peak sales, TAM, PDUFA dates, trial N) from the company file into CIS/Details — don't leave blank what the corpus already holds.

7. **Highlight budget scales with the alert** (supersedes any fixed "12–18"): ~1 load-bearing highlight per Detailed-News bullet **+ exactly 1 per Q&A answer** → a full multi-asset call with a 9-exchange Q&A lands at **~20–30**. Still none in CIS, headline, or prepared-remark quotes.

8. **Export sanity (engine).** The level-1 bullet renders in **Arial (not Symbol)** so it shows a real dot in MS Word/Adobe, and `to_pdf` falls back to MS Word (`docx2pdf`) when LibreOffice is absent. If you hand-edit `scripts/build_newsflash.py`, keep both.
