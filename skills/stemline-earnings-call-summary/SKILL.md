---
name: stemline-earnings-call-summary
description: >-
  Stemline – Earnings Call Summary. Turn a pasted quarterly earnings release, results summary, or earnings-call transcript for a breast-cancer competitor into the Menarini Stemline Oncology Earnings Call Summary alert (.docx AND .pdf) in the News Flash house format. Triggers: "Stemline Earnings Call Summary", "earnings call summary", "Q1/Q2/Q3/Q4 earnings", "quarterly results alert", or pasting an earnings press release / transcript for a tracked company (Arvinas, AstraZeneca, Novartis, Pfizer, Lilly, Roche, Gilead, Daiichi, Celcuity, Olema, etc.).
indications: [BC_HRP]
spec_format: blocks_framed
build_script: scripts/build_newsflash.py
corpus_dir: references/corpus
---

# Stemline – Earnings Call Summary

Produce the client-ready Menarini Stemline Oncology **Earnings Call Summary** alert (.docx + .pdf) in the
News Flash house format (Stemline banner → Index → Stemline's Program → headline → CIS Commentary →
Detailed News → Source → Back to top). Client = Menarini Stemline Oncology; lead asset ORSERDU
(Elacestrant). Written from Stemline's competitive point of view. Engine: `scripts/build_newsflash.py`.

## Earnings-specific structure
- **Headline** (black bold, no red): `<Company> Q<x> 20YY Earnings Call` + `(Click for details)` — set `headline` with **no `red`**, `rest` = the call title, `click:true`.
- **CIS Commentary** — deep, multi-theme financial + clinical read-through centred on the *client-relevant competitor asset* (e.g. giredestrant for a Roche call), ending with the competitive implication for ORSERDU / the SERD landscape. Uses nested ▪/•/o bullets with ***bold-italic lead-in labels*** and a closing "Overall…" synthesis bullet.
- **Detailed News** — a disease-area subheader (`plain` bold, e.g. "HR+, HER2- metastatic Breast Cancer"), then `<Company> Q<x> Earnings Call (date, time)` (`plain` bold), then:
  - `**Key Financial Results**` with ▪ → • → o → ▸ deep nesting for revenue/expense/cash detail. Keep figures **paired YoY** ("$41.9M vs $102.4M"); use **dual-currency** where the source does (CER/CHF/USD) and add the **conversion-rate note** + **forecasted peak sales** as their own yellow-highlighted lines.
  - **Embedded presentation charts** — paste the actual earnings-deck slides (pipeline wheel, "Expected regulatory submissions", "Major pending approvals") at **~7.2–7.4″ wide** (near full content width; banner is ~9.2″ full-bleed). **Annotate each embedded slide with a red dashed rectangle around the client-relevant asset** (e.g. box the giredestrant rows/segment) so the reader's eye lands on the competitor drug.
  - `**Pipeline Updates:** <asset>` per asset with ▪ (asset+MoA+indication) → • sub-headers **`Key milestones achieved in Q<x> 20YY / YTD 20YY:`** and **`Upcoming milestones:`**, each with dated o-bullets (regulatory action / filing / readout, every trial + date hyperlinked), the load-bearing milestone line yellow-highlighted, then a `▸ Trial details:` line (Phase; TRIAL(NCT); N=; status; regimen; population/line; PEs; PCD; Locations). Intersperse **management quotes** (blue-italic block + `said <Name>, <Title>`) after the relevant bullet, yellow-highlighting the load-bearing phrase inside the quote.
  - **Negative / discontinued assets** — state it plainly ("**removed** from pipeline", "did not **meet** the primary endpoint"), still give the `▸ Trial details:` line and any "Anticipated data readout … at <congress>" upcoming line; carry the management spin quote.
- **Q&A Session:** (see condensation rule below) — `Q&A Session:` header, then recomposed `Q#:`/`A.` pairs rendered in **blue italic**.
- **Source(s) line** — multiple hyperlinked sources on one line: `Source(s): Press Release, Presentation, Appendix, Appendix tables, Webcast`.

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
`dbullet`{text,lvl 0/1/2/3} · `quote`{text} · `plain`{text} · `source`{text,label?} · `backtop`
`table`{colw,rows,header_fill?,green_pct?} · `figure`{path,width?,caption?} · `spacer` · top-level `"framed": true`
Put `"bookmark":"top"` on the Index bar and `"bookmark":"detailed"` on the Detailed News bar.
`▪`=lvl0 · `•`=lvl1 · `o`=lvl2 · `▸`=lvl3.

## Highlighting rule (yellow)
Bold + yellow only the single load-bearing fact in a Detailed-News bullet (key figure, regulatory
action, topline result, designation). ~1 per bullet; not in CIS Commentary or the headline.

## Build & deliver
`python3 scripts/build_newsflash.py <spec>.json "<output base>"` → `.docx` + `.pdf` (both delivered). **Earnings alerts set top-level `"framed": true`** — the engine then renders the boxed one-panel layout (1pt-black outer frame, grey/gold shaded bar rows, `Earnings Call Summary` masthead at 9.2″, 10.63×15.75″ canvas) with the `table`/`figure` primitives. Flat skills (news-flash/investor/social) omit the flag and are unaffected.
Never invent facts; link real URLs (press release, ClinicalTrials.gov, agency). Full visual spec in
`reference/formatting_rules.md`. Part of the **Stemline – <category>** alert family (News Flash engine).


## File naming
`Earnings Call Summary - <subject>.docx/.pdf`

---

## CI-quality rules (mandatory — this is what makes the alert client-ready)
- **Insight-first, not fact-first.** Every CIS Summary/Commentary bullet states an *implication* — the "why it matters" (commercial expansion, physician adoption, patient access, competitive positioning, franchise impact, reimbursement, market entry, sequencing) — not a restated press-release fact.
- **Human, advisory voice.** Write flowing, measured sentences ("may / could / potentially / positions … to"). Avoid robotic "Label:" bullets, arrows (→) and telegraphic shorthand in the CIS Summary.
- **Bold the load-bearing keywords** in each CIS bullet (parties, deal terms, franchise, reimbursement, the competitive read-through) — 2–4 per bullet, not over-bolded.
- **Asset-relevance guardrail.** Identify the actual asset + mechanism + strategic thrust of the news. Invoke the ORSERDU / oral-SERD read-through ONLY when genuinely relevant, and say whether it is **direct or indirect** (e.g., "does not directly alter the SERD landscape, but…"). NEVER force an ESR1/ORSERDU overlap for non-SERD news.
- **End CIS with the Stemline/ORSERDU implication** (the "why it matters" for the client).
- **Detailed News = logical CI flow** (event → parties/responsibilities → indication/label → reimbursement/access → deal terms/data → **strategic rationale** → quotes → source), and include a strategic-rationale line. **Yellow-highlight ~4–8 load-bearing facts** (topline result, statistical/PFS claim, safety verdict, regulatory action, key designation, deal scale).
- **Background is mandatory** — a dated, reverse-chronological timeline of the asset/company's prior milestones, each linked to its source.


- **Analyst Panel Insight Pass (mandatory).** Before finalizing the CIS Commentary, run the 5-lens / 3-round Analyst Panel in `references/analyst_panel_insight.md` and score every bullet on its 7 strength tests. Ship verdicts, not descriptions; keep every claim corpus-tagged (GROUNDING RAIL); never overwrite a matched gold (FIDELITY RAIL).
- **Forward View (mandatory, grounded).** After Background, add a dated "Forward View — what to watch" watch-list (2–4 items; fold into the NOTE on a thin/Tier-B item; on a social alert keep to 1–2 signals), each tied to a corpus catalyst/source — never an invented forecast.

## Background retrieval — closed corpus (`references/corpus/`)
Before writing, pull prior context from the bundled corpus:
1. Find the drug/company in `references/corpus/_index.md` and open the **File** it lists (path `references/corpus/companies/`). Filenames are ASCII-safe.
2. Weave the **load-bearing prior context** (milestones, prior alerts, reimbursement/approval history, related assets) into **Background** and to deepen **CIS Summary / Details**.
3. **Reuse the exact source links** already published for that entity (listed in the company file). Use `references/corpus/_assets.json` for the asset profile (MoA, modality, phase, biomarker).
4. **Closed-corpus rule:** use ONLY the corpus or the pasted release; never web-source; flag gaps `[[NEEDS SOURCE]]`.

## House-fidelity rules for Earnings Call Summaries (learned from the published-alert archive)
1. **Headline is black** (no red drug-line): `<Company> Q<x> 20YY Earnings Call` + `(Click for details)`.
2. **Detailed News opens** with a bold disease-area subheader (e.g., "HR+/HER2- Metastatic Breast Cancer"), then `<Company> Q<x> Earnings call (<date>, <time>)`.
3. **Key Financial Results** deep-nest ▪→•→o→▸; keep every figure **paired YoY** ("$44 M vs $24.3 M"); include **net loss + per-share**, cash/runway, and break down major movements; yellow-highlight the load-bearing figures (opex, net loss, cash).
8. **Financial ranges** — write each endpoint fully denominated ("$61.0 B to $64.0 B", "$2.90 to $3.10"), not compressed ("$61-64 B").
4. **Pipeline Updates per asset:** a `Trial details:` line for each trial (NCT, n, arms, endpoint, PCD, geography); efficacy as **paired bullets** (arm vs comparator: mPFS / HR / p-value) since the engine has no table; designations & milestones with links. For a **multi-arm trial**, add an `Arms:` sub-line after the trial-details line breaking out each arm (Novartis ECI830: "Arm A: … Arm B: … Arm C: …").
- **CIS per-asset sub-labels (big-pharma multi-asset calls).** For a company reporting several BC-relevant assets (AstraZeneca: TRUQAP / Camizestrant / ENHERTU / DATROWAY), give each its own ***bold-italic asset sub-label*** in the CIS with nested o/▸ read-through bullets, and reserve the sharpest **direct** SERD read-through for the oral-SERD competitor (camizestrant "potential paradigm-shifting therapy … SERENA-6 … ~$5B+ potential"). Close the whole CIS with an "Overall…" synthesis bullet.
6. **CIS = themed sections** with ***bold-italic lead-in labels***; end with the **ORSERDU / Elacestrant competitive read-through** (e.g., "could threaten the mutation-specific positioning ORSERDU leverages").
7. **Reuse the exact IR links** — deep press-release links (including `#:~:text=` and `?qmodStoryID=`), the webcast/media-server URL, and designation/source pages.

## Q&A condensation methodology (Roche Q1 2026 gold — mandatory)
The Q&A is **condensed, not transcribed verbatim, and not compressed to bullets.** Keep every **breast-cancer-relevant** Q&A pair as its own `Q#:` / `A.` block; process each pair as follows:
1. **Keep only the client-relevant content.** An analyst often asks a multi-topic question (e.g. giredestrant **and** obesity/petrelintide). **Drop the off-topic halves entirely** from both the question and the answer — keep only the breast-cancer / SERD / competitor-asset portion. A question with no BC content is dropped completely (do not renumber gaps in a way that loses a BC pair).
2. **Strip attribution and pleasantries.** Remove the banker's name/firm and thanks ("James Gordon from Barclays. Thanks for taking the question"), the answerer's warm-up ("Yep. Great. Thanks, James. Let's start with…"), and the closing check ("did this answer all your questions? / Yes. Thank you."). No speaker names, no "Speaker 5".
3. **Recompose the question into one clean written sentence** that folds the analyst's rambling sub-clauses into a single crisp (often multi-part) question — e.g. "…how do you reconcile the differences in outcomes—are they driven by background CDK4/6 therapy or prior patient exposure to hormonal therapies in [[persevERA]] vs [[lidERA]]?" Hyperlink every trial name in the question.
4. **Render the answer as blue-italic paragraph lines** (one idea per line), tightening spoken grammar into clean written sentences **while keeping the wording close to verbatim and preserving first-person voice and sentiment** ("We are confident in its potential, particularly in early Breast cancer"). Do **not** paraphrase into third-person analyst prose.
5. **Yellow-highlight the load-bearing data / sentiment sentences** inside each answer — the numbers, confidence statements, and strategic admissions (e.g. ==a numerical improvement was observed==, ==perse­vERA covered 60% of the 1L setting, while pionERA covers the remaining 40%==). Multiple highlights per answer are expected.
6. **Hyperlink every trial name** in both question and answer (persevERA, evERA, pionERA, lidERA, CAMBRIA-1, EMBER-4 → their NCT/source).
7. Header the section `Q&A Session:` (blue bold-italic, underlined); `Q#:` in blue bold-italic; `A.` in blue bold-italic followed by the blue-italic answer lines.
8. **Filter by the company's BC-relevance.** A diversified company's call has 8–12 questions across many franchises — keep only the **breast-cancer / SERD / client-asset** slice (Roche kept 7; Arvinas kept 3 of 11, dropping every ARV-806/KRAS, LRRK2 and neuro question; BeOne kept 1). A **pure-breast-cancer company keeps nearly all of them** (Celcuity kept ~17). Renumber the kept pairs Q1…Qn sequentially.
9. **Group many pairs under thematic sub-headers.** When a large number of pairs are kept, organise them under blue bold-italic underlined **theme sub-headers that mirror the CIS sub-labels** — e.g. `Commercial & market strategy`, `Clinical data & competitive differentiation`, `Regulatory & development strategy` — with Q-numbering running **continuously across groups** (Celcuity: `Commercial & market strategy` → Q15, Q16, Q17). A short Q&A (≤~5 pairs) stays flat with no sub-headers.

## Cross-gold validation (Roche Q1 2026 + Arvinas Q1 2026)
- **Capture ALL material call disclosures, not just financials + pipeline.** When the call discloses a **deal** (Arvinas↔Rigel VEPPANU out-license — $70M upfront, $15M, up to $320M milestones, mid-teens–mid-20s royalties) or a **corporate change** (CEO transition), fold it into Detailed News as its own ▪ section (`Transaction with …` / `Corporate updates:`) with fully highlighted terms — the earnings alert doubles as the deal/corporate record for that quarter.
- **Red-dashed asset callouts are mandatory on every embedded slide** (validated twice): box the client-relevant row(s)/segment — including the **client's own asset** where it appears (in the Arvinas NCCN table, both Vepdegestrant *and* Elacestrant/Imlunestrant ESR1 rows are boxed).
- **Quote attribution has two accepted house forms** — `said <Name>, <Title>` (Roche) or `– <Name>, <Title>, <Company>` (Arvinas). Match the tone of the doc; always blue-italic quote block with the load-bearing phrase yellow-highlighted.
- **Dual-currency only when the source uses it** (Roche CHF/CER + conversion-rate note + forecasted peak sales); USD-only companies (Arvinas) stay single-currency.
- **Guidance / comparison data may be a native Word table** (BeOne validated) — a **Prior vs Current FY guidance** table with a dark-blue header row + white bold header text is the house style; use it when the company restates guidance line-by-line, otherwise keep guidance as highlighted bullets. Embedded "key catalysts / anticipated-milestones" deck tables also get the red-dashed box around the breast-cancer row.
- **Q&A filtering scales to the asset's relevance** — Roche (giredestrant is a whole franchise) kept 7 pairs; Arvinas kept 3; BeOne (one early BC catalyst) kept just 1. Keep as few or as many as have real BC/SERD content, never zero if any exists.

## Multi-company alerts (Gilead + LeonaBio Q1 2026 validated)
When one alert covers **two or more companies**, title it plural **"Earnings Call Summaries"** and structure it as **numbered per-company sections**:
1. Index lists each company as a numbered entry: `1. <Company> Q<x> 20YY Earnings call (Click for details)`, `2. <Company> Q<x> 20YY Earnings update (Click for details)`.
2. Each company gets its **own `CIS Commentary:` block** immediately under its numbered heading (do not merge companies' CIS).
3. Detailed News then repeats **per company** — its own date-headline, financials, pipeline, corporate updates, quote(s), and its **own `Source:` line** (each company links to its own press release).
4. **Q&A is per-availability:** a company with an earnings **call** (Gilead) carries a Q&A Session; a status/guidance **update** with no analyst call (LeonaBio) has **no Q&A**. Never fabricate a Q&A.
5. **Embedded charts are optional** — big-pharma decks (Roche, Arvinas, BeOne) get red-dashed-annotated slides; text-only updates (this Gilead/LeonaBio alert) carry none. Use charts when the company's deck materially supports the BC read-through, otherwise stay text + tables.
6. **Regional / marketed-product sales table** (house style): columns `Product ($M) | Region | Q<x> 20YY | Q<x> 20YY-prior | % change` with US/EU/RoW/**Global** rows and the **% change column in green bold**. Use for a key marketed product's regional split (e.g. TRODELVY).
7. **Efficacy as paired o-bullets** (no table): `mPFS 5.6 months vs. 3.7 months`, `ORR 13.3% vs. 2.9%`, `CBR 65.5%` — arm vs comparator, one metric per line, under the trial's • bullet with its `▸ Trial details:` line.

## Two house conventions (Eli Lilly Q1 2026 validated)
- **Empty-Q&A statement (mandatory when applicable).** If the call *had* a Q&A but **none of it touched breast cancer / the client asset**, do **not** silently drop the section — write the exact house line in blue bold-italic: **`Q&A sessions: No Q&As relevant to the scope of the project were discussed`**. (Only omit the Q&A entirely when there was no analyst call at all, e.g. a written status update — see multi-company rule 4.)
- **`Note:` caveat line (blue bold-italic).** When the company's reporting has a definitional caveat that affects how figures read — e.g. *"Note: Eli Lilly currently defines key products as EBGLYSS, INLURIYO, JAYPIRCA, KISUNLA, MOUNJARO, OMVOH, and ZEPBOUND & VERZENIO is excluded from key products"* — add a `Note:` line (bold-italic, key product names bolded) just before the Q&A/Source. Use it for "key products" definitions, currency/CER caveats, or accounting reclassifications.

## Headline & source variants (Pfizer / Celcuity / Gilead / Olema validated)
- **Headline flexes to the event type:** `<Company> Q<x> 20YY Earnings Call` for a company with a formal call; **`<Company> Q<x> 20YY financial results`** for a small-cap that only files results (Olema); `… Earnings update` for a status update (LeonaBio). Match the disclosure.
- **Source(s) line lists every real source the company posted**, hyperlinked, comma-separated: any of `Press Release, Presentation, Prepared remarks, Appendix, Appendix tables, Condensed financial report, Epidemiology data, Clinical trial appendix, Webcast`, plus **trial-specific press releases** in parentheses (`Press release (VIKTORIA-2)`). Only list sources that exist for that company; singular `Source:` for a one-source company.
- **Pipeline sub-headers observed** (all fit the Key/Upcoming milestone pattern): `Achieved milestones`, `Upcoming milestones for <asset>`, `Key near-term catalysts`, `Key amendments to the protocol include:` (use when a trial's protocol was am
- **Pipeline sub-headers observed** (all fit the Key/Upcoming milestone pattern): `Achieved milestones`, `Upcoming milestones for <asset>`, `Key near-term catalysts`, `Key amendments to the protocol include:` (use when a trial's protocol was amended). CIS strategic sub-labels can mirror the company's own call themes (Pfizer: `Maximize value of key transactions`, `Deliver on critical R&D milestones`).

## CI-grade gates (learned from grading a skill build vs the Roche gold — mandatory)
A build that reproduces every fact still under-performs the house standard on four measurable axes. Enforce these before delivering:

1. **Highlight to house density (~1 highlighted run per 1–2 sentences of Q&A / per load-bearing bullet).** The published golds yellow-highlight *nearly every load-bearing sentence* in the Q&A and Details, not just one phrase per answer (Roche gold ≈ 194 highlighted runs across 5 pages; a one-phrase-per-answer build ≈ 56 — far too sparse). Highlight every number, every regulatory action/date, every confidence/strategic-admission sentence, and every competitive-read-through clause. Under-highlighting is the #1 way a build reads like a transcript instead of a scannable CI alert.
2. **Link every trial mention and verify every NCT.** Hyperlink **each** occurrence of a trial name (not just the first), and **verify each NCT against ClinicalTrials.gov** before shipping — never infer a trial↔NCT mapping. Give **ASCO and SABCS distinct abstract URLs** (do not reuse one congress link for both). Target the gold's link breadth (Roche gold ≈ 24 unique URLs) by also linking regulatory-action words ("accepted", "approval", "filing", PDUFA) and every source/background page. Flag any unverified link `[[NEEDS SOURCE]]`.
3. **Quantify the ORSERDU / Elacestrant benchmark — don't just name it.** The CIS must put a *number* on the competitive threat: contrast the competitor asset's data against ORSERDU's own (e.g. elacestrant EMERALD mPFS/label position vs giredestrant evERA/lidERA outcomes, ESR1m niche overlap, line-of-therapy and sequencing implications). "Poses a competitive risk to ORSERDU" is table-stakes; the client pays for the head-to-head magnitude and the "so-what for our positioning".
4. **Always add Background + Forward-View, even when the source (transcript) omits them.** A transcript-faithful reproduction is not a CI product. After Detailed News, add a dated reverse-chronological **Background** timeline (prior milestones with corpus links) and a **Forward View — what to watch** catalyst list (e.g. Dec 18 2026 evERA PDUFA, ASCO 2026 persevERA readout, pionERA 2027 readout) — each tied to a corpus/source date, never invented. Run the **Analyst Panel Insight Pass** to regenerate the CIS as independent verdicts, not a paraphrase of the prepared remarks.

5. **Ground every competitor benchmark number in a verifiable primary source.** When you quantify the ORSERDU / competitor read-through, cite the figure to the drug's **FDA label, the trial registry, or the pivotal publication** — e.g. elacestrant EMERALD ESR1m ==mPFS 3.8 vs 1.9 months== linked to the [[ORSERDU label]] + [[EMERALD]]. Do **not** assert an enriched-subgroup number (e.g. "~8.6 months in the ≥12-month prior-CDK4/6i subset") unless you can link its source; if you can't, drop to the label figure and describe the subgroup qualitatively. Verify competitor efficacy numbers against the **closed corpus first**, then the FDA label / ClinicalTrials.gov — never from memory alone.
6. **Use the exact IR results deep-links, not hub pages.** The `Source(s)` line must point to the specific FYxx / Qx documents (results PDF, earnings-deck PDF, reference-data PDF, IR-news page), not `…/investors/` landing pages. If you don't have them, **web-search the company's own IR domain** (`allowed_domains:[company-ir-domain]`, query "<Company> FYxx results press release / presentation") and take the real file URLs. Cross-check one headline figure against the reference-data PDF (e.g. a prior-year base × growth % = the reported number) to confirm you have the right filing. Flag any link you cannot verify `[[NEEDS SOURCE]]` rather than guessing a dated URL.

**Self-score before delivery (target ≥ 90%).** Rate the draft on: structure, factual completeness, CIS insight, link fidelity (count + verified), highlight density (vs ~1 per 1–2 sentences), and analyst value-add (benchmark + Background + Forward View). If highlight density or link fidelity is below the gold, densify/verify before shipping — those two are where builds silently lose 10–20 points.

## Framed engine & earnings content gates (Lilly-gold structural upgrade — mandatory)
The Earnings Call Summary is a **boxed one-panel** document, not a flat stream. Set `"framed": true` at spec top level. The engine (`build_newsflash.py`) provides three primitives the flat path lacks; use them:

- **Outer frame** (automatic in framed mode): a 1-column table, **1pt solid black border** (sz=8, `000000`), no inner rules, width 13250 dxa (~9.2″), cell inset 108 dxa L/R. The `header`/`bar`/`program`/`spacer` blocks become full-width **shaded rows** (grey `EDEDED` bars, gold `FFF5D9` program row, white content rows); all other blocks flow inside a shared white content cell. Do **not** add the teal category banner (that belongs to the boxed *category* engine, not earnings).
- **`table`** — native Word grid: `{"type":"table","colw":[1435,1573,1406,1407,1407],"rows":[[...],[...]]}`. Row 0 is the header (bold black, **no fill**, full grid borders sz=8 auto). Default `% change` column is **plain black**. Only set `"header_fill":"224870"` + `"green_pct":true` for the **multi-company regional-split** convention — a single-company earnings sales table stays plain black (do not green-wash it).
- **`figure`** — deck slide in a 1-cell bordered box: `{"type":"figure","path":"slide.png","width":7.36,"caption":"…"}`. The **red-dashed callout around the client BC asset is baked into the PNG** (draw it on the image before embedding — the engine adds no annotation). Chart width ~7.36″.
- **`spacer`** — the thin white row the gold places between CIS and the Detailed-News bar.
- **`source`** now takes an optional `"label"` — use `"label":"Source(s): "` (the gold uses the plural).

### Content gates (fill the structure — this is where builds lose points)
1. **Mandatory regional sales `table`** for every marketed BC asset with disclosed sales: `Product ($M) | Region | Q<x> current | Q<x> prior | % change`, with US / International / **Global** rows. This is the single biggest content omission — never narrate sales that belong in a table.
2. **Mandatory key-products `figure`** — embed the deck's key-products/sales slide as a PNG with the red-dashed box already drawn around the BC asset.
3. **Full income-statement walk for a profitable big-pharma filer** (not the small-cap revenue+cash framing): revenue → **US vs ex-US split** (volume/price drivers) → R&D, Acquired IPR&D, M&SA → **net income + EPS** → **full guidance** (revenue, performance margin, tax rate, EPS). Highlight every disclosed figure.
4. **Cover every BC-relevant asset the deck discloses, including non-SERD MoAs** — PI3Kα, AKT, CDK, ADC competitors (e.g. Lilly: VERZENIO + INLURIYO + **Tersolisib/PI3Kα with PIKALO-1/-2**), each with its own `▸ Trial details:` line. Aim for ≥3 BC assets when the deck supports it.
5. **Highlight-density gate for earnings: ~50 highlighted runs** (published gold ≈ 51). Highlight **every** disclosed number, regulatory action/date, and guidance figure — a ~17-run build reads like a transcript.
6. **Factual gate — "excluded from key products ≠ sales undisclosed."** Before writing that a product's sales are undisclosed, pull its line-item from the **detailed sales table** (e.g. VERZENIO was reported at $1.3B, +12% with a regional split even though it was dropped from the "key products" highlight). Dropping from the highlight list never means the number is missing.
7. **Numeric-consistency lint (do better than the gold):** flag a guidance range whose **floor equals the prior floor while the ceiling moved** (a stale-floor raise), and flag any **"initiated / approved / filed" verb attached to a date later than the earnings-call date**. The published Lilly gold contains both errors ($33.50–$37.00 stale floor; preEMBER "initiated Dec 2026" on an April-2026 call) — catch them, don't reproduce them.
8. **Keep the tool's sharper CIS + dedicated Forward View** on top of the boxed structure (the gold buries catalysts inside "upcoming milestones") — this is how the output ends up *better* than the gold, not merely equal.

## Validation ledger (11 client golds studied)
Deep page-by-page: **Roche, Arvinas, BeOne, Gilead+LeonaBio (multi), Eli Lilly, Novartis, AstraZeneca.** Text-confirmed (no new pattern): **Pfizer, Celcuity, Gilead (single), Olema.** AbbVie & Daiichi supplied transcript PDFs only (raw inputs, no client gold). Every structural behavior above is drawn from and cross-checked against these published client documents.
