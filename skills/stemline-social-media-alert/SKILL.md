---
name: stemline-social-media-alert
description: >-
  Stemline – Social Media Alert. Turn a pasted KOL/social item — X (Twitter) thread, OncLive/medical opinion video, tweetorial, LinkedIn post, or conference social buzz — about breast-cancer therapies into the Menarini Stemline Oncology Social Media Alert (.docx AND .pdf) in the News Flash house format. Triggers: "Stemline Social Media Alert", "social media alert", "KOL buzz", "X thread", "#TumorBoardTuesday", "OncLive opinion", or pasting a KOL thread / social post about HR+/HER2- breast cancer, SERDs, CDK4/6i, ADCs, or sequencing.
indications: [BC_HRP]
spec_format: blocks
build_script: scripts/build_newsflash.py
corpus_dir: references/corpus
---

# Stemline – Social Media Alert

Produce the client-ready Menarini Stemline Oncology **Social Media Alert** alert (.docx + .pdf) in the
News Flash house format (Stemline banner → Index → Stemline's Program → headline → CIS Commentary →
Detailed News → Source → Back to top). Client = Menarini Stemline Oncology; lead asset ORSERDU
(Elacestrant). Written from Stemline's competitive point of view. Engine: `scripts/build_newsflash.py`.

## Social-specific structure
- **Headline** (red drug-line, may list multiple drugs separated by `;`): `headline.red` = `BRAND (INN) / Company; BRAND (INN) / Company; …:`, `rest` = the topic/thread title, `click:true`.
- **CIS Commentary** — a ▪ intro line, then themed `•` sub-bullets each with a **bold-italic lead-in label:** (e.g. "Risk-stratified intensification:", "Execution barriers limit uptake:") and `o` detail.
- **Detailed News** — `drugline` (red, multi-drug with modality), `datehead` (`<date>: <topic>`), then ▪ bullets summarizing the thread/discussion, the experts/KOLs named, and trials referenced (monarchE, NATALEE, MAINTAIN, PostMONARCH) linked where possible.
- Source links the OncLive/X/LinkedIn item.

See `examples/sample_social_cdk46_onclive.json` for a complete worked spec.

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
`dbullet`{text,lvl 0/1/2/3} · `quote`{text} · `plain`{text} · `source`{text} · `backtop`
Put `"bookmark":"top"` on the Index bar and `"bookmark":"detailed"` on the Detailed News bar.
`▪`=lvl0 · `•`=lvl1 · `o`=lvl2 · `▸`=lvl3.

## Highlighting rule (yellow)
Bold + yellow only the single load-bearing fact in a Detailed-News bullet (key figure, regulatory
action, topline result, designation). ~1 per bullet; not in CIS Commentary or the headline.

## Build & deliver
`python3 scripts/build_newsflash.py <spec>.json "<output base>"` → `.docx` + `.pdf` (both delivered).
Never invent facts; link real URLs (press release, ClinicalTrials.gov, agency). Full visual spec in
`reference/formatting_rules.md`. Part of the **Stemline – <category>** alert family (News Flash engine).


## File naming
`Social Media Alert - <subject>.docx/.pdf`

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

## House-fidelity rules for Social Media Alerts (learned from the published-alert archive)
1. **Headline** — for a panel / thread / discussion, use a **topic-only** headline (no red drug-line); for a single-KOL or single-asset post, use the red multi-drug line. Always `click:true`.
2. **Detailed drug line is MULTI-DRUG** — list every asset discussed with modality + company, joined by ` / `, ending with the shared indication (e.g., `ORSERDU (SERD) / Stemline / Vepdegestrant (PROTAC) / Arvinas / Pfizer / Camizestrant (SERD) / AZ / Imlunestrant (SERD) / Lilly: HR+, HER2-, ESR1mut mBC`).
3. **CIS Commentary = panel/thread framing** — name the host and the KOLs and how they positioned each asset; themed `•` sub-bullets; **centre the ORSERDU / Elacestrant read-through** (it is usually the point of a social alert) and end with the Stemline implication.
4. **Detailed News flow** — program host (linked) + KOL handles (X / institution, linked) → `**Key highlights:**` episode/theme bullets with takeaways + embedded KOL quotes + trials linked → `**Key Q&As:**` (bold `Q#:` / `A:`) when the source has a Q&A.
5. **KOL quote attribution:** `"…" – Name, MD/PhD` (en-dash + credential), not "said". Reproduce each KOL quote the thread carries.
6. **Link everything:** each KOL → their X handle or institution page; each trial → ClinicalTrials.gov; each data mention → its congress/PR link. **Source** = the program/thread link (Targeted Oncology / OncLive / X / LinkedIn), reused exactly.
7. **Highlight sparingly** — social alerts summarise discussion; yellow-highlight only a genuinely load-bearing datapoint if one is present.
