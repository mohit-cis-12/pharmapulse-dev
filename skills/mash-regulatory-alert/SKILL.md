---
name: mash-regulatory-alert
indications: ["*"]
description: >
  Generate production-grade MASH Competitive Intelligence (CI) Alerts for the "Regulatory Approvals &
  Designations" category, branded for Boehringer Ingelheim. Use this skill whenever the user provides a
  pharma press release, regulatory notice (FDA/EMA/EC/CHMP/TGA), label/SmPC update, or designation news in
  MASH/MASLD/liver disease and wants it turned into the firm's exact CI Alert format. Triggers on: "write a
  MASH CI alert", "turn this into a CI alert", "regulatory approval alert", "designation alert", "CHMP/EMA/FDA
  alert", "label expansion alert", or pasting a MASH-related regulatory press release. Produces a branded .docx
  matching the official template exactly — masthead, dark-green/grey/green palette, Boehringer Forward Text 10pt,
  the Summary → Insights → Details → Background → Reference structure, inline blue hyperlinks, and embedded data
  tables. For non-regulatory MASH news (deals, data readouts) the structure still applies; adapt Details/Insights.
---

# MASH Regulatory CI Alert Skill

Transform a raw MASH regulatory press release into the firm's exact **Regulatory Approvals & Designations**
CI Alert — same structure, voice, branding, hyperlinking, and tables used in production. The deliverable is
**always a branded `.docx`** built by cloning `templates/ci-alert-template.docx` and rendering content through
`scripts/build_alert.py`. Never hand-build the docx; never skip the template (it carries the BI logo images,
fonts, numbering, and relationships that cannot be recreated programmatically).

This skill is for the **Regulatory Approvals & Designations** category specifically. The defining difference from
a generic CI alert: **an Insights section is mandatory and is the analytical core** (see Step 3).

---

## Step 0 — CLOSED-CORPUS RULE (read first, non-negotiable)

Background and supporting context come **only** from this skill's own knowledge base — the company files in
`references/companies/` (built verbatim from the firm's monthly MASH Email Alerts actually shared with the client),
`references/companies/_Landscape.md`, and the firm's prior CI alerts. **Do NOT use the open internet / web search /
training knowledge to add facts, figures, or links.** Every fact and every hyperlink in the alert must trace to
the closed corpus or to the triggering press release itself. **If a needed fact or link is missing, insert a clear
flag `[[NEEDS SOURCE: …]]` for the analyst — never invent or web-source it.** This is what makes the alert "worth it."

## Step 1 — Pull the company background (closed corpus)

1. Open `references/companies/_index.md` to find the company/asset in the news (use the alias/asset column —
   e.g. resmetirom→Madrigal, efruxifermin→Akero, survodutide→Boehringer Ingelheim).
2. Open that company's file, e.g. `references/companies/Madrigal Pharmaceuticals.md`, and read it **word by word**.
   It is organized by month (Dec 2025 → May 2026) with every client-shared fact and its source link.
3. Pull the load-bearing prior context (milestones, trial IDs, data, deal history, the exact source links already
   used) into the alert. Reuse the **same hyperlinks** the firm already published for that entity.
4. For cross-company / landscape context (regulatory guidance, market data), consult `_Landscape.md` and the other
   companies' files (e.g. competitor read-through for the client, Boehringer Ingelheim / survodutide).
5. Never import an unrelated company's background. If the entity has no file or the needed point isn't there,
   add `[[NEEDS SOURCE: …]]` rather than guessing.

Background is **not only for the Background section** — weave the most decision-relevant prior context into
**Details** and **Insights** to add depth, even when it never appears in the headline.

## Step 2 — Classify the alert sub-type

- **Type A — Granted approval / designation** (approval, CMA, accelerated/provisional approval, BTD, PRIME, etc.):
  Insights = positioning bullets; Details = dosing + indication + key efficacy (often an embedded efficacy table);
  Background = dated milestone timeline.
- **Type B — Pending / anticipated decision** (CHMP agenda item, filing accepted, "no update", upcoming opinion):
  Insights = a **Scenario 1 vs Scenario 2 matrix** (outcomes × commercial positioning, clinical management,
  promotion, pricing & reimbursement, pipeline impact, patent/lifecycle); Details = what was filed/expected.

## Step 3 — Generate the content (structure + voice, unified)

Deliver these rows in this **exact order** (this is the verified house structure — do not omit Insights):

```
1. Masthead         (template; you only set the date — e.g. "7th Apr 2026")
2. "Detailed News"  (template; category tag — leave as-is)
3. Headline
4. Summary
5. Insights         ◄── MANDATORY, the analytical core
6. Details
7. Background        (omit only if no load-bearing prior context)
8. Reference(s)
```

### HEADLINE
**Sentence case** (not title case). One idea. Lead with the event and, where natural, its positioning
("…**as the first** therapy approved for MASH F2-F3"; "**Dual FDA–EMA designations strengthen** GSK's…").
Past tense for events ("receives", "secures", "granted"). Specific and active — name the body and the construct.

### SUMMARY — what happened (facts only)
1–2 sentences, one preferred. State only what happened; **no analysis** (that's Insights). Hyperlink the drug
(first mention → label/SmPC) and the pivotal trial (→ ClinicalTrials.gov) inline.

### INSIGHTS — the "so what" (the value-add)
**Type A**: 4–6 bullets, each a **bold lead-in claim:** followed by the implication, e.g.
- "**1st incretin-based therapy approved for MASH in the EU:** Kayshild is the first GLP-1 to receive EU approval
  for MASH F2-F3, marking a mechanistic expansion beyond liver-directed agents…"
Recurring devices: **ordinal positioning** ("1st… 2nd approved therapy following **Rezdiffra**… 3rd brand
approach"); explicit **competitor naming**; **forward-looking sequencing** ("ahead of the ESSENCE Part 2 readout
in 2029"); **access/payer** angle (PBS, reimbursement, premium pricing). Each bullet is one decision-relevant idea.

**Type B**: build a **Scenario matrix** (2 columns) instead of bullets. Rows typically include: Outcome of the
decision; Wegovy/asset commercial positioning; Clinical management (with sub-scenarios where a competitor launch
toggles the outcome); Promotion; Pricing & Reimbursement; Need for competitor launch (verdicts like
"Futile"/"Necessary"); Implications for pipeline (e.g. efruxifermin); Patent/lifecycle (skinny-label/generic risk).
Render this via a `table` block in the `insights` section (green header `00E47C`).

### DETAILS — curated factual support (no copy-paste from Summary)
Use **bold inline sub-labels** then content ("**Dosage strengths and form:** 0.25 mg, 0.5 mg, …"; "**Full
indication:** …"). For approvals, give the pivotal efficacy as **paired values** ("36.8% vs. 22.4%"), hyperlinking
"results" → publication and the trial → ClinicalTrials.gov. Embed a **green-header data table** when comparing
arms/timepoints (Placebo vs Drug at 24/48 wks) or showing **"Revised timelines (Old → New)"** with the new value
bolded. Keep it to decision-relevant figures — do not dump every dose step or adverse event.

### BACKGROUND — prior context that changes how the event reads
A **reverse-chronological dated bullet timeline**; hyperlink each **date** to that event's source. Pull from the
background deck + the milestone library + prior alerts. Include the forward catalyst (e.g. "ESSENCE Part 2 reads
out in 2029"). Omit Background only if nothing passes: "if I removed this, would the reader misinterpret the event?"

### REFERENCE(S)
One line, comma-separated source hyperlinks (EC Decision, SmPC, label, news). **Cross-link the prior related CI
alert** in the BI SharePoint MASH Library with a date note, e.g. "CHMP Opinion CI alert (Jan 30, 2026)". Label is
"Reference" (singular) by default; use "References" only if you prefer plural.

---

## WRITING STYLE (voice)

- **Register**: senior CI analyst — precise, implication-forward, data-heavy, **no hype**. Active voice, short
  paragraphs. Lead with the fact or competitive significance.
- **Drug naming (first mention)**: `Name (INN, mechanism, route)` — "Wegovy (semaglutide, GLP-1)", "efimosfermin
  (FGF21, SC)", "Rezdiffra (resmetirom, THR-β, oral)".
- **Regulatory bodies (first mention)**: spell out + acronym — "European Commission (EC)", "Therapeutic Goods
  Administration (TGA)", "Committee for Medicinal Products for Human Use (CHMP)".
- **Approval constructs named exactly**: "conditional marketing authorization (CMA)", "provisional approval",
  "accelerated approval", "Breakthrough Therapy Designation (BTD)", "Priority Medicines (PRIME) designation".
- **Clinical data always paired**: "36.8% vs. 22.4%" — never the treatment value alone.
- **Trial names ALL CAPS**: ESSENCE, ZENITH-1, SYNCHRONY, MAESTRO-NASH, NEBULA-1.
- **Fibrosis nomenclature**: F2-F3, cF4, "non-cirrhotic MASH", "fibrosis stages F2 to F3".
- **US spelling** ("maximize"); past tense for events; consistent terminal punctuation on Insight bullets.
- **Banned vocabulary**: game-changer, revolutionary, transformative, groundbreaking, blockbuster, landmark (as
  hype), paradigm shift; also avoid "importantly/notably/significantly". Let the data carry it.
- No "the company said/noted/stated".

---

## Step 4 — Hyperlink map (apply at finalisation; raw drafts have none)

Links are inline on the entity, blue `#0070C0`. Link the **first mention** of each:

| Entity | Anchor | Target |
|---|---|---|
| Drug / product | "Wegovy", "Kayshild" | official label / SmPC (EMA, EC register, TGA) |
| Trials | "ESSENCE", "ZENITH-1", "NN9931-4381" | ClinicalTrials.gov study page |
| Efficacy data / phase | "results", "24-week", "Phase 2" | publication (NEJM, PMC, NATAP, ScienceDirect) |
| Milestone dates (Background) | "March 26, 2026", "August 2025" | the source doc/press release for that event |
| Company guidance | "H2 2026" | investor/results deck |
| References | "EC Decision", "Wegovy Australian Label" | primary regulatory/press source |
| Prior CI alert | "CHMP Opinion CI alert (Jan 30, 2026)" | BI SharePoint MASH Library .docx |

**Reuse the exact links already in the closed corpus** for each entity (the company file lists them). Only the
triggering press release may supply a new link. Never web-source a link; if one is missing, flag `[[NEEDS SOURCE]]`.

---

## Step 5 — Build the branded .docx

1. Assemble the content as a JSON spec (schema below).
2. Run: `python scripts/build_alert.py <spec>.json <output>.docx templates/ci-alert-template.docx`
3. Copy the output to the user outputs folder and present it.

The builder clones the template (masthead + "Detailed News" preserved), sets the date, and appends the
Headline / Summary / Insights / Details / Background / Reference rows with the exact palette
(masthead+headline `#08312A` white; section labels `#F6F5F3`; data-table headers `#00E47C`), Boehringer Forward
Text 10pt, bullet numbering (`•` / `o`), and inline blue hyperlinks (relationships injected automatically).

### JSON spec schema
```json
{
  "date": "7th Apr 2026",
  "headline": "Kayshild (semaglutide) receives European approval as a new treatment option for MASH F2-F3",
  "summary":   [ {"runs":[{"t":"… "},{"link":"Kayshild","url":"https://…"},{"t":" …"}]} ],
  "insights":  [ {"bullet":0,"runs":[{"t":"Bold lead-in: ","b":true},{"t":"implication …"}]} ],
  "details":   [ {"runs":[{"t":"…"}]},
                 {"bullet":0,"runs":[{"t":"Dosage strengths and form: ","b":true},{"t":"…"}]},
                 {"bullet":1,"runs":[{"t":"36.8% vs. 22.4%"}]},
                 {"table":{"header":["Parameters","Placebo (24w) N=34","Drug (24w) N=31","","Drug (48w) N=11"],
                           "rows":[["Fibrosis improvement ≥1 stage","20.6%","45.2%","","45.5%"]],
                           "spacer_col":3}} ],
  "background":[ {"bullet":0,"runs":[{"link":"January 29, 2026","url":"https://…"},{"t":": …"}]} ],
  "references":[ {"text":"EC Decision","url":"https://…"},
                 {"text":"CHMP Opinion CI alert","url":"https://boehringer.sharepoint.com/…","note":"(Jan 30, 2026)"} ]
}
```
Segment forms: `{"t":"text"}` normal · `{"t":"…","b":true}` bold · `{"t":"…","i":true}` italic ·
`{"link":"anchor","url":"…"}` hyperlink. Paragraph `bullet`: `null` (flat), `0` (•), `1` (o). Tables use the
green header; set `spacer_col