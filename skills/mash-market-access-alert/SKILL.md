---
name: mash-market-access-alert
indications: ["*"]
description: >
  Generate production-grade MASH Competitive Intelligence (CI) Alerts for the "Market Access & Reimbursement"
  category, branded for Boehringer Ingelheim. Use whenever the user provides market-access news for a MASH/MASLD
  player — a reimbursement or HTA decision (HAS, NICE, ICER, G-BA, PBS), pricing, formulary/coverage, patient
  access or subscription programs, payer or QOL evidence, or a physician/market survey on uptake potential.
  Triggers on: "market access CI alert", "reimbursement alert", "HAS/NICE/ICER decision", "pricing alert",
  "payer/coverage alert", "physician survey", "market potential", or pasting a reimbursement/pricing/survey item.
  Produces a branded .docx matching the house template — teal masthead, grey labels, Boehringer Forward Text 10pt,
  Summary → Insights → Details (or "Physician survey details") → Background → Reference, blue links, green tables.
---

# MASH Market Access & Reimbursement CI Alert Skill

Turn a market-access / reimbursement / survey item into the firm's exact CI alert. Always output a branded `.docx`
via `scripts/build_alert.py` on `templates/ci-alert-template.docx`. Specific here: the **access framing** (pricing,
reimbursement %, payer dynamics, market potential) and a survey-detail variant of the Details section.

## Step 0 — CLOSED-CORPUS RULE (non-negotiable)
Context comes only from `references/companies/`, `_Landscape.md`, and prior CI alerts — plus the triggering
release/decision/survey. **No open internet / web search / training knowledge.** Reuse corpus links; missing →
`[[NEEDS SOURCE: …]]`.

## Step 1 — Pull background (closed corpus)
Read the affected company file(s) word by word (e.g., Madrigal/Rezdiffra, Novo/Wegovy) and pull prior pricing/access
milestones and exact links. Frame read-through for the client (Boehringer Ingelheim / survodutide) factually.

## Step 2 — Section structure (this category)
```
Masthead + date · "Detailed News" · Headline · Summary · Insights · Details (or "Physician survey details") · Background · Reference
```
- **Headline** — sentence case, naming the body/decision and the asset ("The French Haute Autorité de Santé (HAS)
  recommends 35% reimbursement for Madrigal's Rezdiffra in MASH").
- **Summary** — 1–2 sentences: who decided what, for which asset, at what level (%, price, coverage). Facts only.
- **Insights** — 3–6 **bold lead-in:** bullets: access implication, pricing benchmark/precedent, payer signal,
  effect on uptake, and read-through for the client and competitors. No hype.
- **Details** — bold sub-labels: "**Decision/level:**", "**Population/indication:**", "**Conditions:**",
  "**Pricing context:**". For a survey item, use the label **"Physician survey details"** instead and report
  methodology + key findings (a **green-header table** for survey numbers / segments where useful).
- **Background** — dated, hyperlinked timeline of prior access/pricing milestones for the asset, from the corpus.
- **Reference(s)** — decision/source/survey link; cross-link the prior related CI alert with a date note.

## Step 3 — Voice
Senior CI analyst, precise, implication-forward, no hype. Reimbursement bodies in full + acronym on first mention
(Haute Autorité de Santé (HAS), National Institute for Health and Care Excellence (NICE)). Percentages, prices,
and patient figures exact; drug naming `Name (INN, mechanism, route)`; data paired; US spelling; past tense.

## Step 4 — Hyperlink map (corpus + source only)
Decision/source → issuing body; asset → corpus link; survey → corpus source; milestone dates → corpus; prior CI
alert → BI MASH Library. Reuse corpus links; only the triggering item may add a new link; else flag.

## Step 5 — Build the .docx
`python scripts/build_alert.py <spec>.json <output>.docx templates/ci-alert-template.docx`, `sections` form:
```json
{"date":"28th Apr 2026","headline":"The French Haute Autorité de Santé (HAS) recommends 35% reimbursement for Madrigal's Rezdiffra in MASH","reference_label":"Reference",
 "sections":[
   {"label":"Summary","blocks":[{"runs":[{"t":"The Haute Autorité de Santé (HAS) has recommended … for "},{"link":"Rezdiffra","url":"https://…"},{"t":" …"}]}]},
   {"label":"Insights","blocks":[{"bullet":0,"runs":[{"t":"Pricing benchmark set: ","b":true},{"t":"…"}]}]},
   {"label":"Details","blocks":[{"bullet":0,"runs":[{"t":"Decision/level: ","b":true},{"t":"35% reimbursement (SMR/ASMR …)"}]}]},
   {"label":"Background","blocks":[{"bullet":0,"runs":[{"link":"…","url":"…"},{"t":": …"}]}]}
 ],
 "references":[{"text":"HAS decision","url":"https://…"}]}
```
For a survey alert, swap the Details label to `"Physician survey details"`. Segment/table rules as in the other skills.

## QUALITY CHECKLIST
- [ ] Order: Masthead → Detailed News → Headline → Summary → Insights → Details/Physician survey details → Background → Reference
- [ ] Access specifics exact (%, price, coverage, population, conditions); survey methodology + findings where relevant
- [ ] Insights tie the decision to pricing benchmarks, payer signals, uptake, client/competitor read-through
- [ ] Bodies named in full + acronym; drugs (INN, mechanism, route); data paired; US spelling; no hype
- [ ] **Closed corpus only**; gaps flagged `[[NEEDS SOURCE: …]]`; prior CI alert cross-linked
- [ ] Built from template (branding intact); date set; links blue and resolve; .docx opens cleanly
