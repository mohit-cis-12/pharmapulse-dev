---
name: stemline-partnerships-deals
description: >-
  Stemline – Partnerships & Deals. Turn a pasted partnership, licensing, commercialization, M&A,
  co-development or distribution announcement about a breast-cancer competitor into the client-ready
  Menarini Stemline Oncology CI alert (.docx AND .pdf) in the boxed house layout — Stemline banner,
  grey Index / Detailed News bars, gold "Stemline's Program" line, teal category banner, red
  headline, insight-first "CIS Summary" (flowing advisory prose with bolded keywords), yellow-
  highlighted key facts in Detailed News, a dated Background, and live hyperlinks. Use when the user
  pastes a deal/commercial item (partnership, in/out-licensing, acquisition, distribution or
  reimbursement/commercialization agreement) for a tracked company. Triggers: "Stemline Partnerships
  alert", "deal alert", "partnership / licensing / acquisition / commercialization / distribution
  alert", or pasting a deal press release. Draws Background from the bundled Stemline CI corpus.
indications: [BC_HRP]
spec_format: boxed
build_script: scripts/build_boxed_alert.py
corpus_dir: references/corpus
alert_category: Partnerships & Deals
---

# Stemline – Partnerships & Deals

Produce the client-ready **boxed** CI alert for a deal/commercial item, exporting **.docx + .pdf**.
Client = Menarini Stemline Oncology; lead asset ORSERDU (Elacestrant). Written from Stemline's
competitive point of view. Engine: `scripts/build_boxed_alert.py` (category-aware — set `category`
to "Partnerships & Deals").

## Workflow
1. Read the deal. Extract: assets + companies + deal type + terms/scope + geography + reimbursement/
   access + strategic rationale + quotes + source.
2. **Pull Background from `references/corpus/`** (see the retrieval rules below) — prior milestones,
   franchise history, reimbursement/approval history, with their source links.
3. Build the spec JSON (schema below) and run:
   `python3 scripts/build_boxed_alert.py <spec>.json "Partnerships & Deals - <short title>"` → `.docx` + `.pdf`.
4. Deliver both.

## Layout (boxed)
Banner → bordered body: **Index** (grey) → **Stemline's Program** (green on gold) → **category banner**
(teal "Partnerships & Deals") → **headline** (red drug-line + event + "(Click for details)") +
**CIS Summary:** (insight-first flowing bullets) → **Detailed News** (grey) → drug line, date headline,
factual bullets with yellow highlights, strategic rationale, **Background:** dated bullets, quotes,
Source, "(↑ Back to top)".

## Spec JSON
```json
{ "banner": true,
  "program":"ORSERDU (Elacestrant) (SERD) – [[Approved|url|0070C0]] ER+, HER2- ESR1-mutated mBC; [[Phase 2|url|0070C0]] ER+, HER2- mBC",
  "category":"Partnerships & Deals",
  "headline":{"red":"DRUG (INN) / Company & Partner:","rest":"the event in plain words","click":true},
  "cis_label":"CIS Summary:",
  "cis":[ {"color":"0070C0","italic":true,"text":"flowing advisory sentence with **bolded keywords** and the indirect ORSERDU read-through where relevant"} ],
  "detailed":[
    {"marker":false,"color":"C00000","bold":true,"text":"DRUG (INN; modality) / Company & Partner: indication"},
    {"marker":false,"label":"<Date>:","text":"the event"},
    {"marker":true,"text":"factual bullet; highlight the load-bearing fact with ==**…**=="},
    {"marker":true,"lvl":1,"text":"sub-bullet"},
    {"marker":false,"bold":true,"text":"Background:"},
    {"marker":true,"label":"<Date>:","text":"prior milestone [[source|url]] (reuse corpus links)"},
    {"marker":false,"color":"0070C0","italic":true,"text":"“quote…”"},
    {"marker":false,"text":"– Name, Title, Company"},
    {"marker":false,"bold":true,"text":"Source: [[publisher|url]] (date)"},
    {"marker":false,"text":"[[(↑ Back to top)|#top]]"} ]
}
```
Markup in any text: `**bold**` · `*italic*` · `==yellow highlight==` · `[[anchor|url]]` · internal
`[[(Click for details)|#detailed]]`, `[[(↑ Back to top)|#top]]`. Colours (fixed): red `#C00000`
headline, green `#00B050` program on gold `#FFF5D9`, teal `#224870` category banner, blue `#0070C0`
CIS + links, teal `#467886` anchor, yellow `#FFFF00` highlight. Font Arial. Bullets ▪ / • / o.

See `examples/sample_verzenio_innovent_lilly.json` for a complete worked spec (Innovent–Lilly VERZENIO deal).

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

## House-fidelity rules for Partnerships & Deals (learned from published golds — mandatory)
Validated to 100% (facts + links + voice, with the boxed structure carrying every gold section) against the *Arvinas/Pfizer Vepdegestrant out-license* and *Olema/Pfizer Palazestrant + Atirmociclib* golds. Note: the historical published deal alerts were issued in the News-Flash email format; this skill deliberately renders them in the **boxed** layout (teal category banner + explicit Background), so the banner/Background are intentional additions, not the source's — reproduce the source's **substance** exactly.

1. **Do NOT write the program label.** The boxed engine auto-prepends `Stemline's Program: ` (green on gold). The `program` field is just `ORSERDU (Elacestrant) (SERD) – [[Approved|FDA-label]] ER+, HER2- ESR1-mutated mBC; [[Phase 2|NCT05596409]] ER+, HER2- mBC`. (This is the opposite of the News-Flash-engine skills, where you must write the label.)
2. **Reproduce EVERY management quote.** Corporate-action deals usually carry two: the CEO on the deal itself and a Board/CFO voice on the buyback/strategy. Render each as a blue-italic quote block followed by `– said <Name>, <Title>, <Company>`.
3. **Corporate-action deals are fact-dense — keep and highlight every figure:** buyback size (`$100 M`), cost savings (`~$80 M` / `over $100 M vs FY 2024`), workforce change (`15%`), cash-runway date (`H2 2028`), and any PDUFA/approval date. Clinical-trial-collaboration deals instead carry patient counts (`~35 patients`), the pivotal-trial NCTs, and prior-readout efficacy (mPFS, 6-mo PFS %, CBR) — keep those. Yellow-highlight each once; they all live in Detailed News.
4. **Structure Detailed News into the deal's own sub-sections** with ▪/•/o nesting — e.g., *Update on collaboration* → *Strategic plan & cost optimization* → *Share repurchase* → *Cash-runway guidance* (corporate action), or *collaboration terms* → *rights/ownership* → *Background* (trial collaboration) — each a ▪ header with • / o detail lines, mirroring the source's own headings.
5. **Reuse the exact source links** and link each dated prior milestone: press release (Source), prior quarterly-results/IR deck page, the PDUFA/newsletter page, the FDA label, and every trial NCT (matching the source's exact classic vs plain ClinicalTrials.gov form).
6. **Direct/indirect ORSERDU read-through.** An oral ER-targeting competitor — a SERD, a PROTAC ER degrader (vepdegestrant), or an oral-SERD/CERAN (palazestrant) — is **direct**; state the competitive implication for ORSERDU's ESR1m franchise, and note that a competitor's **retreat/de-prioritization is a net-positive** read-through while a new backbone-combination deal **raises the bar**. Non-ER mechanisms are indirect. Never force an ESR1 overlap.
7. **Background is mandatory in the boxed layout** — add a `Background:` block with dated prior milestones (and, for trial deals, the partner asset's pivotal trials + the lead asset's prior efficacy readout) reusing the source's own IR/newsletter links, even when the source wove that context inline.
