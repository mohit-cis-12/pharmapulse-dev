---
name: stemline-clinical-data-readouts
description: >-
  Stemline – Clinical Data & Trial Readouts. Turn a pasted clinical/trial item about a breast-cancer
  competitor into the client-ready Menarini Stemline Oncology CI alert (.docx AND .pdf) — boxed house
  layout (gold-fidelity by default: no category banner), insight-first Commentary, yellow-
  highlighted topline results, and live hyperlinks. Use for Phase 1/2/3 topline or
  interim readouts, primary/secondary endpoint outcomes (PFS/OS/ORR/HR), positive or negative studies,
  data presentations (ASCO/ESMO/SABCS/AACR), trial initiations, design/enrollment/endpoint changes, or
  discontinuations. Triggers: "Stemline Clinical alert", "clinical alert", "trial readout", "Phase 3
  results", "topline data", "PFS/OS readout", "SERENA-6 / VIKTORIA-1 / EMBER / postMONARCH data", or
  pasting a clinical press release or ClinicalTrials.gov update. Draws Background from the bundled
  Stemline CI corpus.
indications: [BC_HRP]
spec_format: boxed_readout
build_script: scripts/build_boxed_alert.py
corpus_dir: references/corpus
---

# Stemline – Clinical Data & Trial Readouts

Produce the client-ready **boxed** CI alert for a clinical/trial item, exporting **.docx + .pdf**.
Client = Menarini Stemline Oncology; lead asset ORSERDU (Elacestrant), oral SERD for ER+, HER2-,
ESR1-mutated mBC. Written from Stemline's competitive point of view. Engine:
`scripts/build_boxed_alert.py` (category-aware — set `category` to "Clinical Data & Trial Readouts").

## Workflow
1. Read the item. Extract: **brand + INN + modality**, **company**, **trial name + NCT + phase**,
   **line/setting & population** (e.g., 1L/2L HR+, HER2-; ESR1m; PIK3CA-mutant), **endpoints** (primary/
   secondary), the **topline result with paired numbers** (mPFS, HR + CI, OS, ORR, DoR), the **safety verdict**,
   the **event type** (topline / interim / final / presentation / initiation / design change / discontinuation),
   the **venue & date** (ASCO / ESMO / SABCS / AACR / journal), quotes, and the **source URL**.
2. **Pull Background from `references/corpus/`** (rules below) — the trial's prior readouts, related trials in
   the program, and the asset's development history, with their source links.
3. Build the spec JSON (schema below) and run:
   `python3 scripts/build_boxed_alert.py <spec>.json "Clinical - <short title>"` → `.docx` + `.pdf`.
   **OMIT the `category` field by default** — the house gold has *no* teal banner. The engine renders the
   banner only if `category` is set, so simply leaving it out gives the gold shape. Set it only when a
   banner is explicitly wanted.
4. Deliver both.


- Run the **Analyst Panel Insight Pass** (`references/analyst_panel_insight.md`) to sharpen the Commentary. It is an **internal thinking pass** — it does NOT have to emit a Forward View block (the gold has none).

## Category-specific structure  (house standard = the MONARCH-3 / Lilly client gold)
- **Headline** — red = **`Brand/INN (modality) / Company:`** e.g. `Verzenio/Abemaciclib (CDK4/6i) / Eli Lilly:`.
  `rest` = the **VERBATIM press-release title** (do NOT rewrite it analytically), with the **lead trial hyperlinked**
  inside it. `click:true` → target the **drug-line bookmark** (`"click_target":"#drug"`).
- **`cis_label` = `"CIS Commentary:"`** (long form).
- **CIS Commentary** — **descriptive and measured, ~4 top-level bullets, NO sub-bullets, NO bold**, and
  **no ORSERDU read-through / no cross-trial analysis**. Close with the abstract-slate count
  ("Along with MONARCH 3, Lilly will present 5 more abstracts on Verzenio and 1 for Imlunestrant").
  Bullets render as **round `•`** (native Word list).
- **Detailed News flow:** red drug line (`Brand/INN (modality) / Company: population`) → **blue bold zero-padded
  date-headline** (`"Dec 05, 2023:"`, `label_color:"0070C0"`) with the event title in black bold →
  **▪ design bullet** (what the trial evaluated; `"sq":true` = square Wingdings glyph) →
  **▪ bold sub-header `Upcoming data of <TRIAL>:`** (`"sq":true`) → the data bullets as `lvl:1` (`o`) →
  quotes → **the abstract table** → `Source(s):` → back to top (`#_top`).
  **There is NO `Trial details:` bullet in this house**, no "alpha-controlled endpoint" bullet, and no
  "presentation timing" bullet — the abstract table carries all of that.
- **Number punctuation uses commas:** `HR, 0.804; 95% CI, 0.637-1.015; p=0.0664`.
- **Highlight (yellow) — only ~2 spans:** the **positive result** (keep the "not significant" caveat *outside*
  the highlight) and the **key clause of the lead quote**. Yellow only, never bold.
- **Quotes:** attribution **inline in the same paragraph** (`… breast cancer.” - said Stephen Johnston, …`),
  **hyphen** dash, source-faithful titles and casing (`chief medical officer, Lilly` — lower-case).

## Spec JSON  (house template)
```json
{ "banner": true,
  "program":"ORSERDU (Elacestrant) (SERD) – [[Approved|url]] ER+/HER2- ESR1-mutated mBC; [[Phase 2|https://classic.clinicaltrials.gov/ct2/show/NCT05596409]] ER+/HER2- mBC",
  "headline":{"red":"Verzenio/Abemaciclib (CDK4/6i) / Eli Lilly:",
              "rest":"<VERBATIM PR title with the [[lead trial|NCT]] hyperlinked>",
              "click":true,"click_target":"#drug"},
  "cis_label":"CIS Commentary:",
  "cis":[ {"color":"0070C0","italic":true,"text":"descriptive bullet — no bold, no sub-bullets, no ORSERDU"} ],
  "detailed":[
    {"marker":false,"color":"C00000","bold":true,"text":"Verzenio/Abemaciclib (CDK4/6i) / Eli Lilly: HR+, HER2- advanced or metastatic Breast Cancer"},
    {"marker":false,"label":"Dec 05, 2023:","label_color":"0070C0","bold":true,"text":"<verbatim PR title>"},
    {"marker":true,"sq":true,"text":"<design bullet: what the trial evaluated>"},
    {"marker":true,"sq":true,"bold":true,"text":"Upcoming data of MONARCH 3:"},
    {"marker":true,"lvl":1,"text":"…median OS … – ==an increase of 13.1 months … (66.8 vs 53.7 months)==, although statistical significance … was not reached (HR, 0.804; 95% CI, 0.637-1.015; p=0.0664)"},
    {"marker":true,"lvl":2,"text":"HR, 0.758; 95% CI, 0.578-0.994"},
    {"marker":false,"color":"0070C0","italic":true,"text":"“==key clause==…” - said <Name>, <Title>"},
    {"marker":false,"bold":true,"text":"Abstracts to be presented at <Congress>:"},
    {"type":"table","colw":[794,1560,6512,1871],"rows":[["S. No","Molecule","Abstract title","NCT / Acronym"],["1","Verzenio","…","[[MONARCH 3|…]]"],[null,null,"…","[[monarchE|…]]"]]},
    {"marker":false,"label":"Source(s):","label_bold":false,"text":"[[Press release|url]]"},
    {"marker":false,"text":"[[(↑Back to top)|#_top]]"} ]
}
```
**Engine defaults now match the gold:** A4 with **1″ margins**, **black 1pt** borders, banner **inside** the box,
body **11pt** (Index **12pt**, program 11pt), **native Word lists** (round `•` default; `"sq":true` → square `▪`;
`lvl:1` → `o`), hyperlinks inherit the **default blue** Hyperlink style. Do **not** set link colours in markup.
The table auto-scales to the text column (the gold's own 7.46″ table overflows its 1″ margins — we fit it).

**Fixtures:** `examples/gold_faithful_monarch3_roundup.json` (**the house reference**).
`examples/gold_faithful_serena6.json` is retained as a **legacy/alternate-era sample only** — its conventions
(short "Commentary:", `▪` flat list, `Trial details:` bullet, 4–8 highlights) are **superseded** by this gold.

## File naming
`Clinical - <concise headline>.docx/.pdf`

## Family
The **Clinical Data & Trial Readouts** member of the "Stemline – <category>" alert family (boxed engine).
Sibling boxed skills: Partnerships & Deals, Regulatory Approvals & Designations, Conference & Congress.

---

## CI-quality rules (mandatory — this is what makes the alert client-ready)
- **Insight-first, not fact-first.** Every CIS bullet states an *implication* — the "why it matters" (efficacy magnitude, practice change, line/sequencing, competitive positioning, maturity/caveats) — not a restated fact.
- **Human, advisory voice.** Write flowing, measured sentences ("may / could / potentially / positions … to"). Avoid robotic "Label:" bullets, arrows (→) and telegraphic shorthand in the CIS Commentary.
- **Commentary is plain italic — NO bold emphasis and NO verdict lead-in labels inside Commentary bullets.** (The house gold has zero bold in the Commentary.)
- **Asset-relevance guardrail.** Identify the actual asset + mechanism + clinical thrust. Invoke the ORSERDU / oral-SERD read-through ONLY when genuinely relevant, and say whether it is **direct** or **indirect**. NEVER force an ESR1/ORSERDU overlap for non-SERD news.
- **ORSERDU read-through is OPTIONAL, not the mandatory closer.** Include it only when it materially adds signal; the house frequently omits it entirely on a competitor-topline item. **Never force it.**
- **Detailed News = a flat ▪ list** (topline → `Trial details:` → design/mechanism → secondary/maturity → safety → next steps → quotes → source). **Yellow-highlight ~4–8 load-bearing facts, yellow only (no bold), including inside quotes.** Keep numbers paired.
- **Background is OPTIONAL — omit by default.** Add a dated prior-readout timeline only when the item carries real prior context AND the house sample includes one. **Topline announcements normally omit it** (the SERENA-6 gold has none).


- **Analyst Panel Insight Pass (internal).** Run the 5-lens / 3-round panel in `references/analyst_panel_insight.md` to sharpen the Commentary — but it is a **thinking pass, not an output section**. Keep every claim corpus-tagged (GROUNDING RAIL); never overwrite a matched gold (FIDELITY RAIL).
- **Forward View is OPTIONAL — omit by default.** Fold near-term catalysts into **Commentary `lvl:1` sub-bullets** as the gold does. Emit a standalone "Forward View" block only when the item is catalyst-heavy and the client asks for it.

## Background retrieval — closed corpus (`references/corpus/`)
Before writing, pull prior context from the bundled corpus:
1. Find the drug/company in `references/corpus/_index.md` and open the **File** it lists (path `references/corpus/companies/`). Read the company file's `### Alerts on record` and the appended `## Second-pass harvest` section for prior readouts and links.
2. Weave the **load-bearing prior context** (prior interim/topline readouts, related trials, development history) into **Background** and to deepen **CIS Commentary / Details**.
3. **Reuse the exact source links** already published for that entity. Use `references/corpus/_assets.json` for the asset profile (MoA, modality, phase, biomarker).
4. **Closed-corpus rule:** use ONLY the corpus or the pasted release; never web-source; flag gaps `[[NEEDS SOURCE]]`.

---

### `table` block (boxed engine primitive — both modes may use it)
```json
{"type":"table",
 "colw":[794,1560,6512,1871],
 "rows":[["S. No","Molecule","Abstract title","NCT / Acronym"],
         ["1","Verzenio","<abstract title>","[[MONARCH 3|https://clinicaltrials.gov/study/NCT02246621]]"],
         [null,null,"<next abstract>","[[monarchE|…]]"],
         ["2","Imlunestrant","<EMBER abstract>","[[EMBER|https://clinicaltrials.gov/study/NCT04188548]]"]]}
```
- Header row auto-shades **navy `#002060` with white bold text**; cells get **black single 1pt borders**.
- **`null` = vertically merged with the cell above** — use it to span the S.No + Molecule columns across an
  asset's abstracts (`1 / Verzenio` spans its six rows).
- Cell text supports the full markup (`[[link|url]]`, `**bold**`, `==highlight==`).
- **EMBER is `NCT04188548`** — the house links it; it is now corpus-approved, do not leave it unlinked.

## SUB-TYPE SPLIT — readout vs roundup (corrective directive; read FIRST)
**Root cause:** the MONARCH-3 house standard is calibrated to a *conference roundup*, which carries trial
identity inside its **abstract table** and highlights a **single** result. A *topline / interim / final readout*
has **no abstract table** and **multiple positive signals** — so trial metadata and scan-ability silently fall
through. Classify the item before writing:

| | **Readout** (topline / interim / final; positive or negative) | **Roundup** (congress abstract slate) |
|---|---|---|
| Abstract table | **none** | **mandatory** |
| `Trial details:` bullet | **MANDATORY** | **omit** (table carries identity) |
| Highlights | **4–6 spans** (one per distinct signal) | **~2 spans** |

### FIX 1 — `Trial details:` is MANDATORY for readouts
- **Placement:** top-level **square** bullet (`"sq":true,"lvl":0`), inside the trial-description group — after the
  design/mechanism bullets and **immediately before** the `Interim/Topline results:` sub-header. Describe *what
  the trial is* before *what it showed*.
- **Field template (keep order, semicolon-separated):**
  `Trial details: <Phase>; [[<Trial>|<ClinicalTrials.gov URL>]]; n=<enrollment>; <status>; <experimental arm> vs <comparator arm>; <population/biomarker/line>; Primary outcome: <endpoint>; PCD: <Mon YYYY>; Locations: <geography>`
- **Sourcing (closed-corpus):** trial metadata comes from the **ClinicalTrials.gov record**, never the press
  release. Any field not in the corpus → render `[[NEEDS SOURCE]]`. **Never invent n, PCD, or status.**

### FIX 2 — BRAND names in prose (not the source's INNs)
Press releases use INNs; the client thinks in brands. In **Commentary and Detailed-News prose bullets**, name any
*marketed, house-tracked* agent by **brand**. Keep investigational assets and generic AIs/chemo as INN. In the
**`Trial details:` arms string only**, follow the ClinicalTrials.gov arm labels (usually INN) — matches the gold.

| INN (as in PR) | Brand (use in prose) | Owner |
|---|---|---|
| palbociclib | **IBRANCE** | Pfizer |
| ribociclib | **KISQALI** | Novartis |
| abemaciclib | **VERZENIO** | Eli Lilly |
| elacestrant | **ORSERDU** | Menarini/Stemline (client) |
| fulvestrant | **FASLODEX** | AstraZeneca |
| capivasertib | **TRUQAP** | AstraZeneca |
| trastuzumab deruxtecan | **ENHERTU** | AZ / Daiichi Sankyo |
| datopotamab deruxtecan | **DATROWAY** | AZ / Daiichi Sankyo |
| olaparib | **LYNPARZA** | AZ / MSD |
| goserelin | **ZOLADEX** | AstraZeneca |
| camizestrant / imlunestrant / vepdegestrant | *investigational — keep INN, capitalised* | — |
| anastrozole / letrozole / exemestane | *generic AI — keep INN* | — |
Extend from `references/corpus/_assets.json` for any other agent.

### FIX 3 — Highlight count follows the signal count
- **Roundup / single result:** ~2 spans (result + lead-quote clause).
- **Multi-signal readout:** **4–6 spans** — one per distinct positive signal (PFS, PFS2, ORR, OS, HR), the
  **safety verdict**, and the **load-bearing clause of the lead quote(s)**.
- **Yellow only, never bold.** Every caveat — "not statistically significant", "immature", "did not reach
  significance", negative-trend qualifiers — stays **OUTSIDE** the yellow span.

### GUARDRAILS — do not revert these toward the legacy SERENA-6 gold
1. `CIS Commentary:` label — never legacy `Commentary:`.
2. **Hierarchical** Detailed-News body: square `▪` design bullets → **bold `▪` results sub-header**
   (`Interim results from <TRIAL>:` / `Topline results:`) → `o` data bullets. **Never a flat `▪` list.**
3. `Source(s):` (not bold), link text **"Press release"**.
4. Typography: Index **12pt**, body **11pt**, A4, **1″ margins**, black **1pt** borders, banner **inside** the box.
5. Program-line links carry **no colour override** (`[[Approved|url]]`, not `|0070C0`).
6. Ship clean — no stray `)`, no spacer rows, no orphan glyphs. Never reproduce the gold's authoring accidents.

### HEADLINE RULE (resolved: **verbatim**)
`rest` = the **verbatim press-release title** with the lead trial hyperlinked. (The concise analytical rewrite is
the retired SERENA-6 style. If the director later chooses concise (≤~20 words), change this one rule.)

### PRE-FLIGHT CHECKLIST — run before every export
- [ ] Sub-type identified: readout (no slate) → `Trial details:` present; roundup (has table) → omitted.
- [ ] `Trial details:` complete: Phase; NCT-linked trial; n; status; arms; population/line; primary endpoint; PCD; locations — missing fields flagged `[[NEEDS SOURCE]]`.
- [ ] Trial metadata sourced from ClinicalTrials.gov (corpus) — nothing invented.
- [ ] Brands (not INNs) for every marketed house-tracked agent in prose/commentary.
- [ ] Highlight count matches signal count (4–6 for multi-signal readouts); caveats outside the yellow.
- [ ] `CIS Commentary:` label + hierarchical bullets (not flat).
- [ ] `Source(s):` / "Press release"; Index 12pt; program links un-coloured.
- [ ] Output clean — no `)` artifact, no spacer rows, no orphan glyphs.
- [ ] Headline = verbatim PR title with lead trial hyperlinked.

## House-fidelity rules — Clinical Data & Trial Readouts (MONARCH-3 client gold = the standard)
Calibrated to the director-approved **Lilly / MONARCH-3 (SABCS 2023)** client gold. Every value below is
measured from that file.

1. **Do NOT write the program label** — the engine auto-prepends `Stemline’s Program: `. Program line is
   **11pt, label AND body both bold, green**. Links inherit default blue (no `|0070C0` overrides).
2. **No category banner** — omit the `category` field (the gold has none).
3. **Headline = the VERBATIM PR title** with the lead trial hyperlinked (resolved house rule — see HEADLINE
   RULE). Never rewrite it into an analytical verdict. Red segment = `Brand/INN (modality) / Company:`.
4. **CIS = "CIS Commentary:"**, ~4 descriptive top-level bullets, **no bold, no sub-bullets, no ORSERDU
   read-through, no cross-trial comparison**. Round `•` bullets.
5. **Detailed News is HIERARCHICAL, and its shape depends on the sub-type:**
   - **Roundup:** design bullet → **`Upcoming data of <TRIAL>:`** sub-header (both square `▪`) → `o` data
     bullets. **No `Trial details:` bullet** (the abstract table carries trial identity).
   - **Readout:** design/mechanism bullet(s) → **`Trial details:` bullet** (square `▪`, MANDATORY — see FIX 1)
     → **`Interim results from <TRIAL>:` / `Topline results:`** bold square sub-header → `o` data bullets.
6. **The abstract table is MANDATORY for roundups** (a release carrying an abstract slate) and **absent for
   readouts**. Every abstract gets a row; `null` cells vertically merge the S.No + Molecule columns per asset.
   Navy `#002060` header, white bold text, black 1pt cell borders. **EMBER = `NCT04188548`** (corpus-approved).
7. **Highlight count follows the signal count** (FIX 3), yellow-only (never bold): **~2 spans** for a
   roundup/single result; **4–6 spans** for a multi-signal readout (one per signal + safety verdict + lead-quote
   clause). Caveats ("not statistically significant", "immature") always stay OUTSIDE the yellow span.
8. **Quotes: inline attribution**, hyphen dash, source-faithful title & casing. Reproduce; never invent.
9. **Numbers use commas:** `HR, 0.804; 95% CI, 0.637-1.015; p=0.0664`.
10. **Reproduce the source's substance ONLY** — no epidemiology/market-opportunity bullets, no superlatives
    ("first registrational Phase 3") the release does not state.
11. **`Source(s):` label (not bold), link text "Press release", single link.** Back-to-top = `(↑Back to top)`
    → `#_top`; "(Click for details)" → the drug-line bookmark `#drug`.
12. **Typography (engine-enforced):** A4, **1″ margins**; body **11pt**, **Index 12pt**, Detailed-News bar 11pt;
    **black 1pt** borders; banner **inside** the box as row 0; cell padding L/R 108, top/bottom 0.
13. **Do NOT replicate the gold's two artifacts** — the stray `)` in the program line and the invisible white
    spacer row are authoring accidents (director-confirmed: keep the output clean).
