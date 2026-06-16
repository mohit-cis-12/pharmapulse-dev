---
name: mash-guidelines-alert
indications: ["*"]
description: >
  Generate production-grade MASH Competitive Intelligence (CI) Alerts for the "Guidelines & Medical Affairs"
  category, branded for Boehringer Ingelheim. Use whenever the user provides a medical-society guideline or
  clinical-care-pathway update, a diagnosis/NIT or treatment-recommendation change, or medical-affairs guidance in
  MASH/MASLD/liver disease (e.g., AGA, AASLD, EASL, NICE clinical guidance, regulatory NIT reflection papers).
  Triggers on: "guideline CI alert", "clinical care pathway", "AGA/AASLD/EASL guidance", "guideline update",
  "standard of care update", "NIT guidance", or pasting a guideline/medical-society announcement. Produces a
  branded .docx matching the house template — teal masthead, grey labels, Boehringer Forward Text 10pt, a
  Summary → "Key updates …" (with a New-vs-prior comparison table) → Details → Reference structure, blue links.
---

# MASH Guidelines & Medical Affairs CI Alert Skill

Turn a guideline / medical-affairs update into the firm's exact CI alert. Always output a branded `.docx` via
`scripts/build_alert.py` on `templates/ci-alert-template.docx`. The signature of this category is a **"Key updates"
section built around a comparison table** (what's New vs what's changed from the prior version), with green headers.

## Step 0 — CLOSED-CORPUS RULE (non-negotiable)
Context comes only from `references/companies/`, `_Landscape.md`, and prior CI alerts — plus the triggering
guidance document itself. **No open internet / web search / training knowledge.** Reuse corpus links; missing →
`[[NEEDS SOURCE: …]]`. (Guideline-body landscape context often lives in `_Landscape.md`.)

## Step 1 — Pull background (closed corpus)
Read `_Landscape.md` and any affected company files (assets named in the guidance — resmetirom/Rezdiffra,
semaglutide, etc.) word by word; pull the prior-version context and exact links. Frame read-through for the client
(Boehringer Ingelheim / survodutide) factually — what the guidance means for its asset's positioning/access.

## Step 2 — Section structure (this category)
```
Masthead + date · "Detailed News" · Headline · Summary · Key updates in <body>'s <year> guidance · Details · Reference
```
- **Headline** — sentence case naming the body, the document, and the year ("AGA released its 2026 MASLD/MASH Clinical Care Pathway").
- **Summary** — 1–2 sentences: which body, which document/version, scope, and the single biggest change. Facts only.
- **Key updates in <body>'s <year> guidance** — lead with a **green-header comparison table**, columns
  `Aspect | New in <year> | Updated vs <prior year>` (one row per domain: diagnosis/NITs, treatment, monitoring,
  staging, referral). Follow with brief bullets calling out the most consequential shifts.
- **Details** — the specifics behind the table: thresholds, NIT cutoffs, recommended agents, populations; then the
  **implication for MASH assets / the client** (does the pathway favor, gate, or expand access for relevant drugs).
- **Reference(s)** — the guideline document / society page; cross-link the prior related CI alert with a date note.
(There is usually no separate "Insights" label here — the analytical read sits inside Key updates and Details. Add
an Insights section only if the analysis is substantial enough to stand alone.)

## Step 3 — Voice
Senior CI / medical-affairs analyst: precise, implication-forward, no hype. Name societies/bodies in full +
acronym on first mention (American Gastroenterological Association (AGA), EASL, AASLD). Drug naming
`Name (INN, mechanism, route)`; trials ALL CAPS; data paired; fibrosis nomenclature F2-F3 / cF4; US spelling.

## Step 4 — Hyperlink map (corpus + document only)
Guideline document → society/source; assets → corpus link; prior society version or related alert → corpus / BI
MASH Library. Reuse corpus links; only the triggering document may add a new link; else flag.

## Step 5 — Build the .docx
`python scripts/build_alert.py <spec>.json <output>.docx templates/ci-alert-template.docx`, `sections` form:
```json
{"date":"11th Mar 2026","headline":"AGA released its 2026 MASLD/MASH Clinical Care Pathway","reference_label":"Reference",
 "sections":[
   {"label":"Summary","blocks":[{"runs":[{"t":"The American Gastroenterological Association (AGA) released its 2026 … "}]}]},
   {"label":"Key updates in AGA's 2026 guidance","blocks":[
       {"table":{"header":["Aspect","New in 2026","Updated vs. 2021"],
                 "rows":[["NIT-first screening","…","…"],["Treatment","Resmetirom incorporated","Not present in 2021"]]}},
       {"bullet":0,"runs":[{"t":"…most consequential shift…"}]}]},
   {"label":"Details","blocks":[{"bullet":0,"runs":[{"t":"Implication for MASH assets: ","b":true},{"t":"…"}]}]}
 ],
 "references":[{"text":"AGA Clinical Care Pathway","url":"https://…"}]}
```
Segment forms: `{"t":"text"}` · `{"t":"…","b":true}` · `{"link":"anchor","url":"…"}`. Tables use the green header.

## QUALITY CHECKLIST
- [ ] Order: Masthead → Detailed News → Headline → Summary → **Key updates (comparison table)** → Details → Reference
- [ ] Key updates leads with the New-vs-prior table (green headers) covering the changed domains
- [ ] Details gives the specifics + the implication for MASH assets / the client
- [ ] Society/body named in full + acronym; drugs (INN, mechanism, route); data paired; US spelling; no hype
- [ ] **Closed corpus only**; gaps flagged `[[NEEDS SOURCE: …]]`; prior related alert cross-linked
- [ ] Built from template (branding intact); date set; links blue and resolve; .docx opens cleanly
