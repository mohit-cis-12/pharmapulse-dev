---
name: mash-partnerships-alert
indications: ["*"]
description: >
  Generate production-grade MASH Competitive Intelligence (CI) Alerts for the "Partnerships & M&A" category,
  branded for Boehringer Ingelheim. Use whenever the user provides deal news touching a MASH/MASLD player — an
  acquisition or merger, an in- or out-licensing deal, a collaboration or co-development/co-promotion, a
  distribution/commercialization agreement, or an option/asset purchase. Triggers on: "partnership CI alert",
  "M&A alert", "acquisition alert", "licensing deal", "collaboration alert", "distribution agreement", "deal alert",
  or pasting a deal/M&A press release. Produces a branded .docx matching the house template — teal masthead, grey
  labels, Boehringer Forward Text 10pt, Summary → Insights → Details → Background → Reference, blue hyperlinks.
---

# MASH Partnerships & M&A CI Alert Skill

Turn a MASH deal/M&A development into the firm's exact CI alert. Always output a branded `.docx` via
`scripts/build_alert.py` on `templates/ci-alert-template.docx`. Specific here: the **deal framing** — terms,
structure, counterparties, rationale, and the prior-deal/collaboration history that changes how the deal reads.

## Step 0 — CLOSED-CORPUS RULE (non-negotiable)
Context comes only from `references/companies/`, `_Landscape.md`, and prior CI alerts — plus the triggering deal
release. **No open internet / web search / training knowledge.** Reuse corpus links; missing → `[[NEEDS SOURCE: …]]`.

## Step 1 — Pull background (closed corpus)
Read the files for BOTH counterparties where present (acquirer and target, licensor and licensee — e.g., Roche and
PathAI, Madrigal and Arrowhead) word by word; pull each company's overview, the asset history, and any prior
collaboration between them, with exact links. Frame read-through for the client (Boehringer Ingelheim / survodutide).

## Step 2 — Section structure (this category)
```
Masthead + date · "Detailed News" · Headline · Summary · Insights · Details · Background · Reference
```
- **Headline** — sentence case, naming the parties and the strategic move ("Roche expands MASH diagnostics footprint
  with PathAI acquisition"; "Madrigal expands MASH pipeline with PNPLA3-targeting siRNA from Arrowhead").
- **Summary** — 1–2 sentences: who is acquiring/licensing what from whom, the headline value, and the strategic aim. Facts only.
- **Insights** — 3–6 **bold lead-in:** bullets: strategic rationale, capability/portfolio fit, competitive
  implication, pricing/benchmark or pipeline read-through, and what it signals for the client and rivals. No hype.
- **Details** — bold sub-labels: "**Deal structure:**" (upfront, milestones, royalties, CVR), "**Assets/scope:**",
  "**Counterparty overview:**" (HQ, focus, capabilities — from the corpus), "**Closing/conditions:**". Use a
  **green-header table** for multi-deal or terms breakdowns where useful.
- **Background** — dated, hyperlinked history: prior collaboration between the parties, the asset's prior partner
  history (rights returned/terminated), and the lead company's recent deal pattern as a reverse-chronological timeline.
- **Reference(s)** — deal release / source; cross-link the prior related CI alert with a date note.

## Step 3 — Voice
Senior CI analyst, precise, implication-forward, no hype. Deal value/terms exact ("$1.05 B, $750 M upfront, up to
$300 M in milestones", "CVR of $6/share"). Company names on first mention; drug naming `Name (INN, mechanism,
route)`; data paired; US spelling; past tense. Avoid hype adjectives.

## Step 4 — Hyperlink map (corpus + release only)
Deal release → company/source; each counterparty → its site/corpus link; assets → corpus link; prior collaboration
dates → corpus sources; prior CI alert → BI MASH Library. Reuse corpus links; only the release may add a new one; else flag.

## Step 5 — Build the .docx
`python scripts/build_alert.py <spec>.json <output>.docx templates/ci-alert-template.docx`, `sections` form:
```json
{"date":"8th May 2026","headline":"Roche expands MASH diagnostics footprint with PathAI acquisition","reference_label":"Reference",
 "sections":[
   {"label":"Summary","blocks":[{"runs":[{"t":"Roche announced a definitive agreement to acquire "},{"link":"PathAI","url":"https://www.pathai.com/"},{"t":" for $1.05B …"}]}]},
   {"label":"Insights","blocks":[{"bullet":0,"runs":[{"t":"Endpoint leadership & regulatory influence: ","b":true},{"t":"…"}]}]},
   {"label":"Details","blocks":[
       {"bullet":0,"runs":[{"t":"Deal structure: ","b":true},{"t":"$1.05B total — $750M upfront, up to $300M in milestones; close expected H2 2026"}]},
       {"bullet":0,"runs":[{"t":"Counterparty overview: ","b":true},{"t":"PathAI — US digital-pathology / AI company …"}]}]},
   {"label":"Background","blocks":[{"bullet":0,"runs":[{"link":"2021","url":"https://…"},{"t":": Roche–PathAI collaboration established; broadened in 2024"}]}]}
 ],
 "references":[{"text":"Press Release","url":"https://www.roche.com/media/releases/med-cor-2026-05-07"}]}
```
Segment/table rules as in the other skills.

## QUALITY CHECKLIST
- [ ] Order: Masthead → Detailed News → Headline → Summary → Insights → Details → Background → Reference
- [ ] Deal terms exact (upfront/milestones/royalties/CVR/close); counterparty overview from the corpus
- [ ] Insights cover rationale, fit, competitive/pricing/pipeline read-through, client implication
- [ ] Background captures prior collaboration / asset prior-partner history / deal pattern as a dated timeline
- [ ] Company & drug naming correct; values exact; US spelling; no hype
- [ ] **Closed corpus only**; gaps flagged `[[NEEDS SOURCE: …]]`; prior CI alert cross-linked
- [ ] Built from template (branding intact); date set; links blue and resolve; .docx opens cleanly
