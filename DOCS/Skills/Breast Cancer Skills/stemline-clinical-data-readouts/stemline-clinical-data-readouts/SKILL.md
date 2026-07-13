---
name: stemline-clinical-data-readouts
description: >-
  Stemline – Clinical Data & Trial Readouts. Turn a pasted clinical/trial item about a breast-cancer
  competitor into the client-ready Menarini Stemline Oncology CI alert (.docx AND .pdf) — boxed house
  layout with the teal "Clinical Data & Trial Readouts" banner, insight-first CIS Commentary, yellow-
  highlighted topline results, a dated Background, and live hyperlinks. Use for Phase 1/2/3 topline or
  interim readouts, primary/secondary endpoint outcomes (PFS/OS/ORR/HR), positive or negative studies,
  data presentations (ASCO/ESMO/SABCS/AACR), trial initiations, design/enrollment/endpoint changes, or
  discontinuations. Triggers: "Stemline Clinical alert", "clinical alert", "trial readout", "Phase 3
  results", "topline data", "PFS/OS readout", "SERENA-6 / VIKTORIA-1 / EMBER / postMONARCH data", or
  pasting a clinical press release or ClinicalTrials.gov update. Draws Background from the bundled
  Stemline CI corpus.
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
4. Deliver both.

## Category-specific structure
- **Headline** (red drug-line): `red` = `BRAND (INN; modality) / Company:`, `rest` = trial + result in plain words
  (e.g., "Phase 3 VIKTORIA-1 meets primary endpoint with clinically meaningful PFS benefit in PIK3CA-mutant cohort"),
  `click:true`.
- **CIS Commentary** — insight-first (use label `"CIS Commentary:"` for analytical readouts): **clinical efficacy**
  read-through (magnitude, is it practice-changing?); **positioning / line & sequencing**; **competitive read**
  vs the ER+/HER2- field; **maturity / caveats** (immature OS, cross-trial caution); and end with the
  **ORSERDU / oral-SERD read-through** (direct for SERD/ESR1 readouts, indirect otherwise — never force it).
- **Detailed News flow** (logical CI order): drug line (red) → date headline (trial + result) → ▪ topline result
  (**highlight** the PFS/HR/OS/ORR/statistical claim) → trial design (• population/arms/endpoints; o parameters,
  NCT linked) → key secondary results → **safety** (highlight the verdict) → prior/related data →
  **Background:** dated trial history & prior readouts (reuse corpus links) → quotes (investigator, blue italic)
  → Source → back to top.
- **Highlight (yellow):** the single load-bearing fact per bullet — the topline result, the statistical/PFS/OS/HR
  claim, the safety verdict, a key designation (LBA). ~4–8 across the alert. Keep data paired ("16.0 vs 9.2 months; HR 0.44").

## Spec JSON
```json
{ "banner": true,
  "program":"ORSERDU (Elacestrant) (SERD) – [[Approved|url|0070C0]] ER+, HER2- ESR1-mutated mBC; [[Phase 2|url|0070C0]] ER+, HER2- mBC",
  "category":"Clinical Data & Trial Readouts",
  "headline":{"red":"BRAND (INN; modality) / Company:","rest":"Phase X <TRIAL> <result in plain words>","click":true},
  "cis_label":"CIS Commentary:",
  "cis":[ {"color":"0070C0","italic":true,"text":"flowing advisory sentence — the clinical implication — with **bolded keywords** and the direct/indirect ORSERDU read-through"} ],
  "detailed":[
    {"marker":false,"color":"C00000","bold":true,"text":"BRAND (INN; modality) / Company: line/population"},
    {"marker":false,"label":"<Date>:","text":"Phase X <TRIAL> <result>"},
    {"marker":true,"text":"==**topline result / statistical claim (mPFS, HR, OS, ORR)**== with paired numbers"},
    {"marker":true,"lvl":1,"text":"Trial design: population, arms, primary/secondary endpoints ([[NCT…|https://clinicaltrials.gov/…]])"},
    {"marker":true,"lvl":1,"text":"Safety: ==**verdict**=="},
    {"marker":false,"bold":true,"text":"Background:"},
    {"marker":true,"label":"<Date>:","text":"prior readout / related trial [[source|url]] (reuse corpus links)"},
    {"marker":false,"color":"0070C0","italic":true,"text":"“quote…” – Investigator, Institution"},
    {"marker":false,"bold":true,"text":"Source: [[publisher|url]] (date)"},
    {"marker":false,"text":"[[(↑ Back to top)|#top]]"} ]
}
```
Markup / colours identical to the sibling boxed skills (red `#C00000`, green `#00B050` on gold `#FFF5D9`,
teal `#224870` category banner, blue `#0070C0` CIS + links, teal `#467886` anchor, yellow `#FFFF00`). Font Arial. Bullets ▪ / • / o.
Link trials to **ClinicalTrials.gov**, data to the congress abstract / journal, people to their profile.

See `examples/sample_gedatolisib_viktoria1.json` for a complete worked spec (VIKTORIA-1 Phase 3 readout).

## File naming
`Clinical - <concise headline>.docx/.pdf`

## Family
The **Clinical Data & Trial Readouts** member of the "Stemline – <category>" alert family (boxed engine).
Sibling boxed skills: Partnerships & Deals, Regulatory Approvals & Designations, Conference & Congress.

---

## CI-quality rules (mandatory — this is what makes the alert client-ready)
- **Insight-first, not fact-first.** Every CIS bullet states an *implication* — the "why it matters" (efficacy magnitude, practice change, line/sequencing, competitive positioning, maturity/caveats) — not a restated fact.
- **Human, advisory voice.** Write flowing, measured sentences ("may / could / potentially / positions … to"). Avoid robotic "Label:" bullets, arrows (→) and telegraphic shorthand in the CIS Commentary.
- **Bold the load-bearing keywords** in each CIS bullet (trial, endpoint, magnitude, population, the competitive read-through) — 2–4 per bullet.
- **Asset-relevance guardrail.** Identify the actual asset + mechanism + clinical thrust. Invoke the ORSERDU / oral-SERD read-through ONLY when genuinely relevant, and say whether it is **direct** or **indirect**. NEVER force an ESR1/ORSERDU overlap for non-SERD news.
- **End CIS with the Stemline/ORSERDU implication** (the "why it matters" for the client).
- **Detailed News = logical CI flow** (topline → trial design → secondary → safety → prior data → **Background** → quotes → source). **Yellow-highlight ~4–8 load-bearing facts** (topline result, PFS/OS/HR/ORR claim, safety verdict, LBA). Keep numbers paired.
- **Background is mandatory** — a dated, reverse-chronological timeline of the trial/asset's prior readouts, each linked to its source.

## Background retrieval — closed corpus (`references/corpus/`)
Before writing, pull prior context from the bundled corpus:
1. Find the drug/company in `references/corpus/_index.md` and open the **File** it lists (path `references/corpus/companies/`). Read the company file's `### Alerts on record` and the appended `## Second-pass harvest` section for prior readouts and links.
2. Weave the **load-bearing prior context** (prior interim/topline readouts, related trials, development history) into **Background** and to deepen **CIS Commentary / Details**.
3. **Reuse the exact source links** already published for that entity. Use `references/corpus/_assets.json` for the asset profile (MoA, modality, phase, biomarker).
4. **Closed-corpus rule:** use ONLY the corpus or the pasted release; never web-source; flag gaps `[[NEEDS SOURCE]]`.

---

## House-fidelity rules for Clinical Data & Trial Readouts (learned from published golds — mandatory)
Validated to 100% (facts + links + voice, boxed structure carrying every gold section) against the *Giredestrant evERA co-primary-endpoint* topline readout and the *Imlunestrant EMBER-3 safety & PRO (ASCO 2025)* readout. The teal category banner + Background are deliberate redesign additions; reproduce the source's **substance** exactly.

1. **Do NOT write the program label** — the boxed engine auto-prepends `Stemline's Program: `. The `program` field is the ORSERDU text only (Approved → FDA label; Phase 2 → `NCT05596409`).
2. **Two readout shapes — match the source's:** (a) **topline announcement** where numbers are embargoed pre-congress — reproduce the qualitative claim verbatim ("statistically significant and clinically meaningful improvement in PFS in the ITT and ESR1-mutated populations"), the **OS-immature-but-positive-trend** line, the conference/submission timing, and the recruiting-trials block; (b) **data-rich readout** (efficacy / safety / PRO) — reproduce **every table cell** as nested bullets.
3. **Render tables as per-arm/per-endpoint nested bullets** (the boxed engine has no table primitive). Keep numbers paired and complete: `5.5 vs 3.8 months; HR 0.62`, `9.4 vs 5.5 months; HR 0.57`, `median 5.6 vs 3.8 months; HR 0.76 (0.51, 1.13); P=0.15`, with each arm `n=`. HR point-estimates, CI bounds and P-values are load-bearing facts.
4. **Multi-item congress presentations** (e.g., a Safety abstract + a PRO abstract): render each sub-presentation as its **own `datehead` block with its own Source + back-to-top**, mirroring the source's structure.
5. **Quotes: reproduce when present, never invent.** Topline releases usually carry a CMO/investigator quote (`– said <Name>, <Title>`); pure data disclosures (safety/PRO posters) often have none — if the gold has zero quotes, output zero.
6. **`▸ Trial details:` line per trial** (the achieved readout plus every recruiting trial in the program) with full parameters: `Phase X; [[TRIAL|NCT]]; n=…; <status>; <regimen>; <population/line>; Primary outcome: …; PCD: <Mon YYYY>; Locations: …`.
7. **Reuse exact links:** ClinicalTrials.gov (match the source's classic vs plain form), the congress abstract (meetings.asco.org/…), the journal (NEJM), company IR, the Menarini newsletter, and the presentation-asset PDFs (assets.roche.com / assets.ctfassets.net).
8. **Direct/indirect ORSERDU read-through (end the CIS with it).** A SERD/ESR1 readout (giredestrant, imlunestrant) is **direct** — and the competitive axis is often **tolerability / QoL / sequencing**, not just PFS, so name it. Non-SERD (PI3K, CDK, ADC) is **indirect**. Never force an ESR1 overlap.
9. **Yellow-highlight the single load-bearing result per readout** (the PFS/HR/OS/ORR claim, the safety verdict, the TTD delta); ~4–8 across the alert.
