---
name: mash-pipeline-alert
indications: ["*"]
description: >
  Generate production-grade MASH Competitive Intelligence (CI) Alerts for the "Pipeline & Clinical
  Development" category, branded for Boehringer Ingelheim. Use whenever the user provides pipeline/clinical news
  in MASH/MASLD/liver disease — a trial initiation, new Phase 1/2/3 study, study-design or protocol update,
  enrollment change, endpoint or timeline (PCD/SCD) change, dosing/cohort update, or topline/interim readout.
  Triggers on: "pipeline CI alert", "trial initiation alert", "enters Phase 3", "initiates trial", "study design
  update", "clinical development alert", "readout alert", or pasting a MASH clinical-development press release or
  ClinicalTrials.gov update. Produces a branded .docx matching the house template — teal masthead, grey labels,
  Boehringer Forward Text 10pt, Summary -> Insights -> Details -> Background -> Reference, blue hyperlinks, and
  green-header data tables. For regulatory approvals/designations use mash-regulatory-alert instead.
---

# MASH Pipeline & Clinical Development CI Alert Skill

Transform a MASH pipeline / clinical-development development into the firm's exact CI alert. The deliverable is
**always a branded `.docx`** built by cloning `templates/ci-alert-template.docx` and rendering through
`scripts/build_alert.py`. Same branding and engine as the other MASH alert skills; what's specific here is the
**clinical-development framing** (trial design, endpoints, timelines) and the **class/competitive positioning**.

## Step 0 — CLOSED-CORPUS RULE (non-negotiable)
Background and supporting context come **only** from this skill's knowledge base — `references/companies/`
(verbatim from the firm's client-shared emails + alerts), `references/companies/_Landscape.md`, and prior CI
alerts — plus the triggering press release / ClinicalTrials.gov page itself. **Never use the open internet /
web search / training knowledge.** Reuse the exact links the corpus already holds for each entity. If a needed
fact or link is missing, insert `[[NEEDS SOURCE: …]]` for the analyst — never invent or web-source it.

## Step 1 — Pull the company background (closed corpus)
Open `references/companies/_index.md`, find the company/asset (aliases map drugs→owners, e.g. efimosfermin→GSK,
efruxifermin→Akero, pemvidutide→Altimmune, resmetirom→Madrigal, survodutide→Boehringer Ingelheim), then read
that company's file **word by word** and pull the load-bearing trial history, prior data, MoA, and the exact
source links. Weave the most relevant prior context into Background and, where it adds depth, into Details and
Insights. Frame competitive read-through for the client (Boehringer Ingelheim / survodutide) factually.

## Step 2 — Section structure (this category)
Build the rows in this order (the `spec["sections"]` list — see Step 5):

```
1. Masthead "MASH CI Alert" + date   (template; set the date only)
2. "Detailed News"                    (template tag; leave as-is)
3. Headline
4. Summary
5. Insights
6. Details
7. Background           (omit only if no load-bearing prior context)
8. "Key Q&A takeaways"  (OPTIONAL — include only when an investor/KOL call or Q&A accompanies the news)
9. Reference(s)
```

### HEADLINE — sentence case, one idea, active, past/near-term tense
Name the company, asset (with class), the development step, and the population. Position where natural
("…to enter Phase 3 …", "…signals major push into advanced fibrosis with dual cF4 Phase 3 programs").

### SUMMARY — facts only (1–2 sentences)
What happened in development terms: the asset (INN, mechanism, route), the trial/program (hyperlink the trial →
ClinicalTrials.gov), phase, population (F2-F3 / cF4), and the core design or step. No analysis.

### INSIGHTS — the "so what" (3–6 bold-lead-in bullets)
Each = **bold claim:** + implication. Recurring pipeline angles:
- **First/only positioning** in a segment (e.g., "first dedicated cF4 pivotal program").
- **Class validation / differentiation** (FGF21, GLP-1, THR-β, pan-PPAR, siRNA) and how this asset compares to
  named competitors (efruxifermin, lanifibranor, survodutide, etc.).
- **Competitive sequencing & CI timelines** — how the step moves accelerated/conditional vs full-approval windows
  and where it sits versus rivals' readouts.
- **Execution / de-risking** (biopsy-confirmed vs NIT-identified design, parallel safety trial, enrollment pace).
- **Read-through for the client** (Boehringer Ingelheim / survodutide), stated factually.

### DETAILS — curated clinical facts (bold inline sub-labels, no Summary copy)
Use sub-labels then content: "**Trial design:**", "**Interventions:**", "**Primary endpoint(s):**",
"**Key secondary endpoints:**", "**Enrollment:**", "**Timelines (PCD/SCD):**", "**Mechanism:**". Report data as
paired values where available ("45.2% vs. 20.6%"). Embed a **green-header table** for arm/endpoint comparisons or
a **"CI timelines (Old → New)"** table when projections shift (bold the new value).

### BACKGROUND — dated, hyperlinked context from the corpus
Reverse-chronological milestone timeline (each date linked to its source), the asset's MoA, prior trials/readouts,
and acquisition/licensing history — all pulled from the company file. Include the forward catalyst (next readout).

### KEY Q&A TAKEAWAYS — optional
Only when an earnings/investor/KOL call or Q&A accompanies the pipeline news. Short bullets capturing the
management/KOL answers most relevant to the program. Omit otherwise.

### REFERENCE(S)
One line of source hyperlinks (press release, ClinicalTrials.gov, publication). Cross-link the prior related CI
alert in the BI MASH Library with a date note where one exists.

## Step 3 — Writing style (voice)
Senior CI analyst: precise, implication-forward, data-heavy, **no hype**. Active voice, short paragraphs.
- Drug naming first mention: `Name (INN, mechanism, route)` — "efimosfermin (FGF21, SC)", "lanifibranor (pan-PPAR, oral)".
- Regulatory bodies spelled out + acronym on first mention.
- Trials **ALL CAPS**: ZENITH-1, NEBULA, SYNCHRONY, MAESTRO-NASH, NATiV3, PERFORMA, HORIZON, STARLIGHT.
- Clinical data always paired ("X% vs. Y%"); fibrosis nomenclature F2-F3 / cF4 / non-cirrhotic MASH.
- Pipeline vocabulary: registrational, pivotal, biopsy-confirmed, NIT-identified, primary completion date (PCD),
  study completion date (SCD), interim analysis, open-label extension (OLE), enrollment, accelerated/conditional
  approval, primary/key secondary endpoints, topline.
- US spelling; past tense for events; consistent terminal punctuation on Insight bullets.
- Banned: game-changer, revolutionary, transformative, landmark (as hype), blockbuster; avoid "importantly/notably/significantly".

## Step 4 — Hyperlink map (closed corpus + release only)
| Entity | Anchor | Target |
|---|---|---|
| Trial / program | "ZENITH-1", "PERFORMA", "NEBULA-1/2" | ClinicalTrials.gov study page (or the corpus link) |
| Asset (first mention) | "efimosfermin", "lanifibranor" | MoA/source link held in the corpus |
| Efficacy / data / phase | "results", "48-week", "Phase 2" | publication (NEJM/PMC/AASLD/EASL) from the corpus |
| Milestone dates (Background) | "July 2025", "Q1 2026" | the source for that event (corpus) |
| References | "Press Release", "ClinicalTrials.gov" | primary source |
| Prior CI alert | "… CI alert (date)" | BI SharePoint MASH Library .docx |
Reuse the exact links the corpus already holds; only the triggering release may add a new link; otherwise flag.

## Step 5 — Build the branded .docx
Assemble a JSON spec and run: `python scripts/build_alert.py <spec>.json <output>.docx templates/ci-alert-template.docx`

Use the category-agnostic **`sections`** form so the label sequence (incl. optional "Key Q&A takeaways") is explicit:
```json
{
  "date": "13th May 2026",
  "headline": "Altimmune enters Phase 3 MASH development with pemvidutide's PERFORMA trial initiation in F2-F3",
  "reference_label": "References",
  "sections": [
    {"label":"Summary","blocks":[ {"runs":[{"t":"Altimmune has initiated the Phase 3 "},{"link":"PERFORMA","url":"https://clinicaltrials.gov/study/NCT…"},{"t":" trial of pemvidutide (GLP-1/glucagon, SC) in MASH F2-F3"}]} ]},
    {"label":"Insights","blocks":[ {"bullet":0,"runs":[{"t":"First dedicated … : ","b":true},{"t":"…"}]} ]},
    {"label":"Details","blocks":[
       {"bullet":0,"runs":[{"t":"Trial design: ","b":true},{"t":"Phase 3, randomized, double-blind, placebo-controlled"}]},
       {"bullet":0,"runs":[{"t":"Primary endpoint: ","b":true},{"t":"MASH resolution and fibrosis improvement at Week 52"}]},
       {"table":{"header":["Arm","N","Primary endpoint"],"rows":[["Pemvidutide","…","…"],["Placebo","…","…"]]}}
    ]},
    {"label":"Background","blocks":[ {"bullet":0,"runs":[{"link":"…","url":"…"},{"t":": …"}]} ]},
    {"label":"Key Q&A takeaways","blocks":[ {"bullet":0,"runs":[{"t":"…"}]} ]}
  ],
  "references":[ {"text":"Press Release","url":"https://…"}, {"text":"ClinicalTrials.gov","url":"https://clinicaltrials.gov/study/NCT…"} ]
}
```
Segment forms: `{"t":"text"}` · `{"t":"…","b":true}` bold · `{"t":"…","i":true}` italic · `{"link":"anchor","url":"…"}`.
Paragraph `bullet`: `null` (flat), `0` (•), `1` (o). Tables use the green header; set `spacer_col` for a white gap column.

## QUALITY CHECKLIST
- [ ] Order: Masthead → Detailed News → Headline → Summary → Insights → Details → Background → [Key Q&A] → Reference
- [ ] Insights present (bold lead-in + implication; class/competitive positioning; CI-timeline read-through)
- [ ] Details uses bold sub-labels (Trial design / Interventions / Endpoints / Enrollment / Timelines); data paired
- [ ] Trials ALL CAPS; drug names carry (INN, mechanism, route); fibrosis nomenclature correct
- [ ] Background = dated, hyperlinked timeline pulled from the company file; forward catalyst noted
- [ ] Reference(s) cross-link the prior related CI alert where one exists
- [ ] **Closed corpus only** — every fact/link traces to references/companies/, _Landscape.md, prior alerts, or the release; gaps flagged `[[NEEDS SOURCE: …]]`
- [ ] Built from the template (BI branding intact); date set; hyperlinks blue and resolve; .docx opens cleanly
