---
name: stemline-medium-priority-updates
description: >-
  Stemline – Medium Priority Updates. Compile a week's worth of lower-priority breast-cancer
  competitive items into the Menarini Stemline Oncology weekly "Medium Priority Updates" digest
  (.docx AND .pdf) — the wider banner + disease-area sections, each a navy-header table
  (S.no / Molecule & Highest Phase / Company / News-Update / Sources). Use when the user pastes
  several smaller items for a date range or asks for the weekly medium-priority / medium-impact
  digest. Triggers: "Stemline Medium Priority Updates", "medium priority updates", "medium impact
  updates", "weekly updates", "weekly digest", "(date) to (date) updates", or pasting multiple
  trial/registry/earnings snippets to roll up. NOT for a single high-impact item (use a News
  Flash / category alert for that).
---

# Stemline – Medium Priority Updates

Produce the firm's weekly **Medium Priority Updates** digest (.docx + .pdf): a wider Stemline
banner, a "News/Updates (<date range>)" title, then one **disease-area section** per indication —
each a table with a navy **#002060** header row and the columns
**S.no | Molecule / Highest Phase | Company | News/Update | Sources**. Engine:
`scripts/build_medium_priority.py`.

## Workflow
1. **Group** the pasted items by disease area (e.g., "Metastatic Breast Cancer (ER+/HER2-)",
   "Early Breast Cancer", "HER2+ mBC", "TNBC").
2. For each item, capture: **Molecule / Highest Phase** (+ mechanism in parentheses), **Company**,
   the **News/Update** (a bold dated lead "**7 Aug:** …", then • / o bullets with paired results),
   and the **Sources** (linked labels: "Clinical trial", "JAMA Oncology", "Earnings press release",
   "Presentation").
3. Build the spec JSON (schema below) and run
   `python3 scripts/build_medium_priority.py <spec>.json "Medium Priority Updates - <date range>"`.
4. Deliver both files.

## Format (fixed)
- Wider banner `assets/medium_priority_header.jpeg`; font **Arial ~8.5 pt** (dense table).
- Disease-area section header: bold navy **#002060** on a gold **#FFF2CC** bar.
- Table header row: **#002060** fill, white bold; thin **#BFBFBF** gridlines; header repeats on page breaks.
- News/Update markup: `**bold**`, `==yellow highlight==` (on the load-bearing change/result),
  `[[anchor|url]]`; lines starting `- ` = • bullet, `o ` = o sub-bullet. Keep data paired
  ("16.5 vs 5.6 months; HR 0.37").
- Sources: list of `{"text","url"}` rendered as teal underlined links (or plain text if no URL).

## Spec JSON
```json
{ "date_range":"Aug 2, 2025 – Aug 08, 2025",
  "sections":[
    { "area":"Metastatic Breast Cancer (ER+/HER2-)",
      "rows":[
        { "sno":1,
          "molecule":"Vepdegestrant / Phase 3\n(ER-targeting PROTAC protein degrader)",
          "company":"Arvinas / Pfizer",
          "news":[ "**7 Aug:** Phase 1/2 TACTIVE-U (Sub-Study B) ER+, HER2- mBC (2L)",
                   "- ==**Status change: Recruiting → Active, not recruiting**==",
                   "- ==**Enrolment change: 47 → 20**==",
                   "Arvinas and Pfizer are winding down the Phase-3 program …" ],
          "sources":[ {"text":"Clinical trial","url":"https://clinicaltrials.gov/"} ] }
      ] }
  ] }
```
`\n` in `molecule`/`company` makes a new line. Multiple `sections` → multiple disease-area tables.
See `examples/sample_medium_priority_aug2025.json`.

## File naming
`Medium Priority Updates - <date range>.docx/.pdf`

## Family
The table-format member of the **Stemline – <category>** alert family (siblings: News Flash,
Earnings Call Summary, Investor Call Summary, Social Media Alert — News Flash engine).

---

## CI-quality rules (mandatory — this is what makes the alert client-ready)
- **Insight-first, not fact-first.** Every CIS Summary/Commentary bullet states an *implication* — the "why it matters" (commercial expansion, physician adoption, patient access, competitive positioning, franchise impact, reimbursement, market entry, sequencing) — not a restated press-release fact.
- **Human, advisory voice.** Write flowing, measured sentences ("may / could / potentially / positions … to"). Avoid robotic "Label:" bullets, arrows (→) and telegraphic shorthand in the CIS Summary.
- **Bold the load-bearing keywords** in each CIS bullet (parties, deal terms, franchise, reimbursement, the competitive read-through) — 2–4 per bullet, not over-bolded.
- **Asset-relevance guardrail.** Identify the actual asset + mechanism + strategic thrust of the news. Invoke the ORSERDU / oral-SERD read-through ONLY when genuinely relevant, and say whether it is **direct or indirect** (e.g., "does not directly alter the SERD landscape, but…"). NEVER force an ESR1/ORSERDU overlap for non-SERD news.
- **End CIS with the Stemline/ORSERDU implication** (the "why it matters" for the client).
- **Detailed News = logical CI flow** (event → parties/responsibilities → indication/label → reimbursement/access → deal terms/data → **strategic rationale** → quotes → source), and include a strategic-rationale line. **Yellow-highlight ~4–8 load-bearing facts** (topline result, statistical/PFS claim, safety verdict, regulatory action, key designation, deal scale).
- **Background is mandatory** — a dated, reverse-chronological timeline of the asset/company's prior milestones, each linked to its source.

## Background retrieval — closed corpus (`references/corpus/`)
Before writing, pull prior context from the bundled corpus:
1. Find the drug/company in `references/corpus/_index.md` and open the **File** it lists (path `references/corpus/companies/`). Filenames are ASCII-safe.
2. Weave the **load-bearing prior context** (milestones, prior alerts, reimbursement/approval history, related assets) into **Background** and to deepen **CIS Summary / Details**.
3. **Reuse the exact source links** already published for that entity (listed in the company file). Use `references/corpus/_assets.json` for the asset profile (MoA, modality, phase, biomarker).
4. **Closed-corpus rule:** use ONLY the corpus or the pasted release; never web-source; flag gaps `[[NEEDS SOURCE]]`.

---

## House-fidelity rules for Medium Priority Updates (learned from published golds — mandatory)
Validated to 100% (structure + facts + links + table-format) against the real *02–08 Aug 2025* and *25 Jul–01 Aug 2025* weekly digests. (The bundled example was upgraded to the faithful, fully-linked Aug 2–8 spec.)

1. **Spec shape:** `{ "date_range": "...", "sections": [ { "area": "...", "rows": [ {sno, molecule, company, news:[...], sources:[{text,url}]} ] } ] }`. Header row is fixed (S.no | Molecule / Highest Phase | Company | News/Update | Sources).
2. **Molecule cell** = `Name / [[<Highest Phase>|<lead-trial NCT>]]\n(<MoA / modality>)` — link the phase word to the asset's lead/registrational trial; MoA in parentheses on line 2.
3. **News cell** = dated entries `**N Mon:** …` with `- ` (•) and `o ` (o) nesting. Link **every** trial (NCT), congress, deck page (`…pdf#page=N`) and press release inline with `[[text|url]]`. **Yellow-highlight** (`==**…**==`) the single load-bearing change per item — status/enrolment/phase/PCD change, or the headline PFS/ORR/HR.
4. **Sources cell** = one `{text,url}` per source (Clinical trial / JAMA / Press release / Presentation / Earnings press release); every row needs ≥1 real source link — never a placeholder like `clinicaltrials.gov/`.
5. **Group rows by disease-area section** ("Metastatic Breast Cancer (ER+/HER2-)", etc.); S.no sequential within the digest.
6. **Reuse exact links** — match the source's ClinicalTrials.gov form (classic `/ct2/show/…` vs plain `/study/…`) and link specific deck slides via `#page=N`.
7. **Factual digest — no CIS Commentary / ORSERDU read-through.** Keep entries terse and numbers paired ("16.5 vs 5.6 months; HR 0.37"; "ORR 45.6% vs 12.9%").
8. **Reproduce inline quotes** in the news cell when an item carries one (e.g., a CEO on FDA feedback), attributed `– Name, Title`.
