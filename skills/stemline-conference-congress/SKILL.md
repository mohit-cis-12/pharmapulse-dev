---
name: stemline-conference-congress
description: >-
  Stemline – Conference & Congress. Turn a pasted congress item about breast-cancer competitors into
  the client-ready Menarini Stemline Oncology CI alert (.docx AND .pdf) — boxed house layout with the
  teal "Conference & Congress" banner, insight-first CIS Commentary, per-asset Detailed News with
  Background, and live hyperlinks. Use for ASCO/ESMO/SABCS/AACR abstract lists, title roundups,
  session schedules, investor-at-congress previews, or a single congress presentation — which readouts
  to watch, abstract titles/numbers, presentation dates. Triggers: "Stemline Conference alert",
  "congress alert", "ASCO/ESMO/SABCS/AACR titles", "abstracts to watch", "readouts at a congress",
  "conference preview", "data at a congress", or pasting an abstract/title list. Draws Background from
  the bundled Stemline CI corpus.
indications: [BC_HRP]
spec_format: boxed
build_script: scripts/build_boxed_alert.py
corpus_dir: references/corpus
alert_category: Conference & Congress
---

# Stemline – Conference & Congress

Produce the client-ready **boxed** CI alert for a congress preview/roundup, exporting **.docx + .pdf**.
Client = Menarini Stemline Oncology; lead asset ORSERDU (Elacestrant), oral SERD for ER+, HER2-,
ESR1-mutated mBC. Written from Stemline's competitive point of view. Engine:
`scripts/build_boxed_alert.py` (category-aware — set `category` to "Conference & Congress").

## Workflow
1. Read the item. Identify the **congress + year + dates**, then for each relevant asset extract:
   **brand + INN + modality**, **company**, **trial name + NCT**, the **abstract title + number + session type**
   (poster / oral / **LBA** / rapid-fire), the **presentation date/time**, and what data is **expected or reported**.
   Group by asset (or by disease sub-segment). Capture the **congress program / abstract URL** as source.
2. **Pull Background from `references/corpus/`** (rules below) — each asset's prior readouts and where this
   congress datapoint fits, with source links.
3. Build the spec JSON (schema below) and run:
   `python3 scripts/build_boxed_alert.py <spec>.json "Conference - <congress year>"` → `.docx` + `.pdf`.
4. Deliver both.

## Category-specific structure
- **Headline**: `rest` = `<Congress> <Year>: HR+/HER2- Breast-cancer readouts to watch` (a roundup may omit `red`;
  a single-asset presentation uses `red` = `BRAND (INN; modality) / Company:`), `click:true`.
- **CIS Commentary** — insight-first, congress-level first: *what this congress means competitively* (which readouts
  could move the ER+/HER2- field, themes such as oral-SERD combos / CDK4/6 sequencing / PI3K-AKT / ADCs), then the
  readouts most relevant to **ORSERDU / the oral-SERD landscape** (direct vs indirect). One "why it matters" bullet.
- **Detailed News flow** — one block **per asset**: drug line (red, `BRAND (INN; modality) / Company`) → date headline
  (`<presentation date>: <trial> — <session/abstract#>`) → ▪ what is presenting / expected (**highlight** LBA / oral /
  pivotal designation and any reported topline) → • trial design / population, NCT linked → o abstract # linked to the
  congress program → **Background:** the asset's prior readout that this builds on (reuse corpus links). Repeat per asset.
  End with a single **Source** (congress program / abstract site) → back to top.
- **Highlight (yellow):** key designations (**LBA**, oral, plenary), pivotal trial names, and any topline actually
  reported. ~1 per asset block; 4–8 across the alert. Do not highlight routine poster listings.

## Spec JSON
```json
{ "banner": true,
  "program":"ORSERDU (Elacestrant) (SERD) – [[Approved|url|0070C0]] ER+, HER2- ESR1-mutated mBC; [[Phase 2|url|0070C0]] ER+, HER2- mBC",
  "category":"Conference & Congress",
  "headline":{"rest":"<Congress> <Year>: HR+/HER2- Breast-cancer readouts to watch","click":true},
  "cis_label":"CIS Commentary:",
  "cis":[ {"color":"0070C0","italic":true,"text":"congress-level implication with **bolded themes**"},
          {"color":"0070C0","italic":true,"text":"the readouts most relevant to ORSERDU / the oral-SERD landscape (direct/indirect)"} ],
  "detailed":[
    {"marker":false,"color":"C00000","bold":true,"text":"BRAND (INN; modality) / Company"},
    {"marker":false,"label":"<Date>:","text":"<TRIAL> — <session / abstract #>"},
    {"marker":true,"text":"what is presenting / expected — ==**LBA / oral / pivotal readout**=="},
    {"marker":true,"lvl":1,"text":"trial design & population ([[NCT…|https://clinicaltrials.gov/…]])"},
    {"marker":true,"lvl":2,"text":"[[Abstract #…|congress-program-url]]"},
    {"marker":false,"bold":true,"text":"Background:"},
    {"marker":true,"label":"<Date>:","text":"prior readout this builds on [[source|url]]"},
    {"marker":false,"color":"C00000","bold":true,"text":"NEXT ASSET (INN; modality) / Company"},
    {"marker":false,"label":"<Date>:","text":"…repeat the block per asset…"},
    {"marker":false,"bold":true,"text":"Source: [[<Congress> program|url]] (dates)"},
    {"marker":false,"text":"[[(↑ Back to top)|#top]]"} ]
}
```
Markup / colours identical to the sibling boxed skills (red `#C00000`, green `#00B050` on gold `#FFF5D9`,
teal `#224870` category banner, blue `#0070C0` CIS + links, teal `#467886` anchor, yellow `#FFFF00`). Font Arial. Bullets ▪ / • / o.
Link trials to **ClinicalTrials.gov**, abstracts to the **congress program** (meetings.asco.org / cslide / abstractsonline / oncologypro.esmo.org / sabcs.org), presenters to their profile.

See `examples/sample_asco_2026_roundup.json` for a complete worked spec (ASCO 2026 breast-cancer readouts).

## File naming
`Conference - <congress year>.docx/.pdf`

## Family
The **Conference & Congress** member of the "Stemline – <category>" alert family (boxed engine).
Sibling boxed skills: Partnerships & Deals, Regulatory Approvals & Designations, Clinical Data & Trial Readouts.

---

## CI-quality rules (mandatory — this is what makes the alert client-ready)
- **Insight-first, not fact-first.** Every CIS bullet states an *implication* — the "why it matters" (which readouts move the field, themes, competitive positioning) — not a restated schedule.
- **Human, advisory voice.** Write flowing, measured sentences ("may / could / potentially / positions … to"). Avoid robotic "Label:" bullets, arrows (→) and telegraphic shorthand in the CIS Commentary.
- **Bold the load-bearing keywords** in each CIS bullet (congress, themes, key trials, the competitive read-through) — 2–4 per bullet.
- **Asset-relevance guardrail.** For each asset, identify mechanism + why it matters. Invoke the ORSERDU / oral-SERD read-through ONLY when genuinely relevant, and say whether it is **direct** or **indirect**. NEVER force an ESR1/ORSERDU overlap for non-SERD readouts.
- **End CIS with the Stemline/ORSERDU implication** (which congress readouts the client should watch and why).
- **Detailed News = per-asset blocks** (what's presenting → design → abstract link → **Background**), grouped logically. **Yellow-highlight ~4–8 load-bearing items** (LBA/oral/pivotal, any reported topline).
- **Background is mandatory** — for each key asset, the prior readout this congress datapoint builds on, linked to its source.

## Background retrieval — closed corpus (`references/corpus/`)
Before writing, pull prior context from the bundled corpus:
1. For each asset, find the drug/company in `references/corpus/_index.md` and open the **File** it lists (path `references/corpus/companies/`). Read the company file's `### Alerts on record` and the appended `## Second-pass harvest` section for prior congress/readout milestones and links.
2. Weave the **load-bearing prior context** (prior congress readouts, pivotal trial status) into each asset's **Background** and to deepen **CIS Commentary**.
3. **Reuse the exact source links** already published for that entity. Use `references/corpus/_assets.json` for the asset profile (MoA, modality, phase, biomarker).
4. **Closed-corpus rule:** use ONLY the corpus or the pasted release; never web-source; flag gaps `[[NEEDS SOURCE]]`.

---

## House-fidelity rules for Conference & Congress (learned from published golds — mandatory)
Validated to 100% (facts + links + voice, boxed structure carrying every gold section) against the *Camizestrant SERENA-6 @ ASCO 2025* and *Vepdegestrant VERITAC-2 @ ASCO 2025* single-presentation golds. (No published multi-asset roundup .msg exists; the roundup mode is covered by the ASCO-2026 worked example.) Teal category banner + Background are deliberate redesign additions; reproduce the source's **substance** exactly.

1. **Do NOT write the program label** — the boxed engine auto-prepends `Stemline's Program: `.
2. **Two modes — match the source:** (a) **multi-asset roundup** — `headline.rest` = `<Congress> <Year>: HR+/HER2- readouts to watch`, CIS leads with congress-level themes then the most ORSERDU-relevant readouts (direct/indirect), Detailed = one block per asset (what's presenting → design → abstract link → Background); (b) **single congress presentation** — `headline.red` = `BRAND / Company:`, `rest` = the result, and reproduce the presentation's full efficacy table + safety + congress framing.
3. **Always capture the congress markers** (load-bearing): congress name + year + city, **session type** (Plenary / late-breaking oral / poster / rapid-fire), **abstract number** (e.g., `#LBA4`, `Abstract LBA1000`), "Best of ASCO"/press-briefing selection, and "simultaneously published in **NEJM**/journal". Yellow-highlight the session/abstract designation and the headline efficacy figure.
4. **Render efficacy tables as per-arm nested bullets** (no table primitive): PFS / TTD / PFS2 / ORR / CBR with paired numbers, **HR (95% CI) and P-value**, and each arm `n=`.
5. **Reproduce every quote** (investigator + company). If the congress alert is an investor-at-congress summary that also carries a **Q&A**, reproduce it question-by-question — its answers carry competitor NCTs (EMERALD, SERENA-6, Phase 1b) and facts (e.g., 100% prior CDK4/6i, QT 11.1 ms, ~20K/40K market) found nowhere else.
6. **Reuse exact links:** ClinicalTrials.gov (match classic vs plain form), the congress program/abstract (meetings.asco.org / cslide / oncologypro.esmo.org / sabcs.org), the journal (NEJM), company IR/press releases (both partners), the presentation deck (static-files — link specific slides via `#page=N`), and the webcast.
7. **Direct/indirect ORSERDU read-through (end the CIS with it).** A SERD/ESR1 presentation (camizestrant, vepdegestrant, giredestrant) is **direct** — name the 1L/2L positioning vs ORSERDU's ESR1m niche. Non-SERD readouts are **indirect**. Never force an ESR1 overlap.
