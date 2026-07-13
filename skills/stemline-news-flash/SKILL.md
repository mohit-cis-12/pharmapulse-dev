---
name: stemline-news-flash
description: >-
  Stemline – News Flash. Turn a pasted single high-impact breast-cancer news item into the client-
  ready Menarini Stemline Oncology News Flash alert (.docx AND .pdf) in the exact house format —
  branded banner, grey Index / Detailed News bars, gold Stemline's Program line, red drug headline,
  blue CIS Commentary, yellow-highlighted key data, and live hyperlinks. Use as the GENERAL / catch-
  all single-item alert. For a specific category, prefer the dedicated sibling skill: Regulatory
  Approvals & Designations (approvals, filings, PDUFA, designations, CDx); Clinical Data & Trial
  Readouts (Phase 1/2/3 topline/interim, PFS/OS/ORR); Partnerships & Deals (licensing, M&A,
  distribution); Conference & Congress (ASCO/ESMO/SABCS roundups); Earnings and Investor Call
  Summaries; Social Media Alert. Triggers: "Stemline News Flash", "make a News Flash", "news flash
  alert", or any single item not covered by the categories above.
indications: [BC_HRP]
spec_format: blocks
build_script: scripts/build_newsflash.py
corpus_dir: references/corpus
---

# Stemline – News Flash

Produce the firm's **client-ready News Flash** from a pasted news item, exporting **.docx + .pdf**.
Client = **Menarini Stemline Oncology**; lead asset **ORSERDU (Elacestrant)**, an oral SERD for
ER+, HER2-, ESR1-mutated mBC. Every alert is written from Stemline's competitive point of view.

The look is produced by `scripts/build_newsflash.py` using a fixed colour system and the real
banner in `assets/news_flash_header.jpeg`. **Do not restyle — only supply content.** Full visual
spec in `reference/formatting_rules.md`.

The alert renders inside **two bordered boxes** — an Index/summary box (banner → Index → Program → headline → CIS → NOTE) and a Detailed News box — split automatically at the `bar` whose `bookmark` is `detailed`. The banner is the full-bleed top row of the Index box. `"newbox": true` on any block forces an extra frame; `BOXED=False` restores the flat layout.

## Workflow
1. **Read the news.** Extract: brand + INN + **modality** (SERD, PROTAC, CDK4/6i, PI3K/AKT/mTOR,
   ADC, CDx…), **company**, **indication**, **event + date**, pivotal **trial** (name/NCT/result),
   **prior milestones**, and the **source URL**.
2. **Build the `blocks` JSON** (schema below) in this order:
   `header → bar:Index → program → headline → label("CIS Commentary:") → CIS bullets →
    [NOTE] → priority(H/M/L) → bar:Detailed News → drugline → datehead → detail bullets (+ sub-bullets) →
    Trial details → [Presentation details] → [quotes] → source → backtop`.
3. **Run:** `python3 scripts/build_newsflash.py <spec>.json "News Flash - <short title>"` → `.docx` + `.pdf`.
   The builder self-verifies (**hard gate**): it aborts unless the `.docx` contains the bordered box(es) and the embedded banner. The JSON `blocks` draft is an *intermediate*, never the deliverable — never hand over flat prose.
4. **Deliver** both files.

**Never invent facts.** Use only what's in the source; omit unknown fields. Add real hyperlinks
where a URL is known (press release, ClinicalTrials.gov, FDA label, agency page).


- Run the **Analyst Panel Insight Pass** (`references/analyst_panel_insight.md`) to generate candidate insights, then score them on the 7 strength tests and add the Forward View.

## As-of-date discipline (mandatory)
First, fix the **event date** from the pasted item. The alert covers that event and only **prior** context. **Background** lists milestones dated **before** the event, reverse-chronological, each linked. Do **not** import any trade name, regulatory opinion/approval, or data readout that **postdates** the event — even if it appears in the corpus for this asset. Corpus files span the asset's full history; select only the entry matching this event and treat later entries as out of scope. Later data (e.g., mature PFS2, a subsequent positive opinion, a proposed trade name tied to a later approval) may be referenced only as a **forward catalyst** ("expected at …"), never as an established fact of this alert.

## Mirror the nearest house alert
Before drafting CIS, open the corpus file for the asset and find the prior alert closest to this event/type. Mirror its **CIS register, bullet count, length, headline phrasing, and section scoping**. Do not exceed its length. **CIS = 5–7 bullets, ~1 sentence (≤35 words) each**; close with a *proportionate* ORSERDU implication (a synthesis line calibrated to the matched alert — a biomarker-tailwind / first-mover note, not a heavy multi-clause read-through). Add a **forward-catalyst** line when a next milestone is known: a dbullet `Next: <milestone> expected <date> [[link]]`.

## Colour system (fixed — handled by builder)
| Element | Colour |
|---|---|
| Index / Detailed News bars | grey **#EDEDED**, black bold text |
| "Stemline's Program" line | green **#00B050** text on gold **#FFF5D9** bar |
| Drug headline / Detailed drug line | red **#C00000** |
| CIS Commentary label + bullets | blue **#0070C0** (label bold-italic, body italic) |
| Date in date-headline | blue **#0070C0** bold; rest black bold |
| Hyperlinks / anchor term | blue **#0070C0** / teal **#467886**, underlined |
| Key-data highlight | yellow **#FFFF00** |
| Body text | black **#000000** |
Font **Arial 11**; bullets **▪ / • / o**.

## Highlighting rule (yellow)
Highlight (bold + yellow) only the single load-bearing fact in a Detailed-News bullet — topline
result, the statistical/PFS claim, the safety verdict, the regulatory action, or a key
designation. Highlight the clause, not the whole sentence. ~1 per bullet, 4–8 per alert. Never
highlight CIS Commentary, the headline, or quotes.

## Bullet hierarchy
▪ level-0 main · • level-1 sub · o level-2 detail. CIS Commentary bullets are ▪ in blue, each
with a **bold-italic lead-in label:** then italic analysis. Dated bullets use a **bold date:** lead-in.

## Markup (inside any text field)
`**bold**` · `*italic*` · `==yellow highlight==` · `[[anchor|https://url]]` · internal jumps
`[[(Click for details)|#detailed]]`, `[[(↑ Back to top)|#top]]` · optional link colour `[[t|url|0070C0]]`.

## Block types  (spec = `{"blocks":[ ... ]}`)
`header` · `bar`{text,bookmark} · `program`{text} · `headline`{red,rest,click} ·
`label`{text} · `cbullet`{text,lvl} · `drugline`{text} · `datehead`{date,rest} ·
`dbullet`{text,lvl 0/1/2} · `quote`{text} · `plain`{text} · `priority`{level:H|M|L} · `source`{text} · `backtop`

`priority` renders the house **rating row** (H/M/L, colour-coded) between CIS and the Detailed News bar; source the level from `references/corpus/_assets.json`. A **forward-catalyst** is just a `dbullet` `Next: …` — no new block type.
Put `"bookmark":"top"` on the Index bar and `"bookmark":"detailed"` on the Detailed News bar.

Layout: a new bordered box opens at `header` and at the `detailed` `bar`; keep those markers intact so the two-box split lands correctly.

See `examples/sample_gedatolisib.json` (clinical readout) and
`examples/sample_inluriyo_brazil_regulatory.json` (regulatory) for complete specs.

## Terminology (house standard — lint before delivery)
| Use | House standard |
|---|---|
| SERENA-6 / camizestrant population | **HR+, HER2-** (not ER+) |
| ORSERDU label population | **ER+, HER2-**, ESR1-mutated |
| Agency, headline & CIS voice | **EMA** ("EMA review", "Oral Explanation stage") |
| Procedure mechanics (agenda, LoOI/LoQ) | **CHMP** |
| Receptor-status punctuation | slash form, **"ER+/HER2-"** |

Keep receptor status consistent between the headline and the Trial-details line (do not mix ER+ and HR+ for the same population).

## Regulatory procedure details (procedure events)
For CHMP/EMA procedural events, add a **Regulatory procedure details** sub-block (as `dbullet`s): Product number; Indication (verbatim as listed); Scope; Action + date/time; **LoOI adopted**; **LoQ adopted** — mirroring the house registry style. Keep the agenda's generic indication wording verbatim; if it is broader than the pivotal-trial population, add one **NOTE** line flagging the gap (do not silently narrow or broaden it).

## Pre-delivery QC checklist (hard gate — confirm all before delivering)
1. **Format:** built via `build_newsflash.py`; the `.docx` opens with the banner image and the bordered box(es); **not** flat paragraphs (the builder now aborts otherwise).
2. **As-of scope:** every Background bullet is dated **before** the event date; no trade name, opinion, approval, or data readout that postdates the event appears anywhere.
3. **Nearest-alert mirror:** CIS structure/length matches the closest prior corpus alert; ≤7 bullets, ~1 sentence each; closes with a proportionate Stemline/ORSERDU implication.
4. **House elements:** priority rating (H/M/L) present; a forward-catalyst / next-milestone line included when known.
5. **Trial-details line:** includes n, status, arms **and comparator**, population (line), primary endpoint, PCD, locations — all that the corpus supports.
6. **Terminology lint:** HR+ for SERENA-6 population; ER+ only for ORSERDU; "EMA" in headline/CIS, "CHMP" for procedure; "ER+/HER2-" slash punctuation.
7. **Sourcing:** every milestone links to a corpus source; unknowns flagged `[[NEEDS SOURCE]]`, never invented.
8. **De-dup:** each fact stated once.

## File naming
`News Flash - <concise headline>.docx/.pdf`

## Family
This is the **News Flash** member of the "Stemline – <category>" alert family. Sibling skills:
Earnings Call Summary, Investor Call Summary, Social Media Alert (same News Flash engine), and
Medium Priority Updates (a separate weekly-table format).

---

## CI-quality rules (mandatory — this is what makes the alert client-ready)
- **Insight-first, not fact-first.** Every CIS Summary/Commentary bullet states an *implication* — the "why it matters" (commercial expansion, physician adoption, patient access, competitive positioning, franchise impact, reimbursement, market entry, sequencing) — not a restated press-release fact.
- **Human, advisory voice.** Write flowing, measured sentences ("may / could / potentially / positions … to"). Avoid robotic "Label:" bullets, arrows (→) and telegraphic shorthand in the CIS Summary.
- **Bold the load-bearing keywords** in each CIS bullet (parties, deal terms, franchise, reimbursement, the competitive read-through) — 2–4 per bullet, not over-bolded.
- **Asset-relevance guardrail.** Identify the actual asset + mechanism + strategic thrust of the news. Invoke the ORSERDU / oral-SERD read-through ONLY when genuinely relevant, and say whether it is **direct or indirect** (e.g., "does not directly alter the SERD landscape, but…"). NEVER force an ESR1/ORSERDU overlap for non-SERD news.
- **End CIS with the Stemline/ORSERDU implication** (the "why it matters" for the client).
- **Detailed News = logical CI flow** (event → parties/responsibilities → indication/label → reimbursement/access → deal terms/data → **strategic rationale** → quotes → source), and include a strategic-rationale line. **Yellow-highlight ~4–8 load-bearing facts** (topline result, statistical/PFS claim, safety verdict, regulatory action, key designation, deal scale).
- **Background is mandatory** — a dated, reverse-chronological timeline of the asset/company's prior milestones, each linked to its source.


- **Analyst Panel Insight Pass (mandatory).** Before finalizing the CIS Commentary, run the 5-lens / 3-round Analyst Panel in `references/analyst_panel_insight.md` and score every bullet on its 7 strength tests. Ship verdicts, not descriptions; keep every claim corpus-tagged (GROUNDING RAIL); never overwrite a matched gold (FIDELITY RAIL).
- **Forward View (mandatory, grounded).** After Background, add a dated "Forward View — what to watch" watch-list (2–4 items; fold into the NOTE on a thin/Tier-B item; on a social alert keep to 1–2 signals), each tied to a corpus catalyst/source — never an invented forecast.

## Background retrieval — closed corpus (`references/corpus/`)
Before writing, pull prior context from the bundled corpus:
1. Find the drug/company in `references/corpus/_index.md` and open the **File** it lists (path `references/corpus/companies/`). Filenames are ASCII-safe.
2. Weave the **load-bearing prior context** (milestones, prior alerts, reimbursement/approval history, related assets) into **Background** and to deepen **CIS Summary / Details**.
3. **Reuse the exact source links** already published for that entity (listed in the company file). Use `references/corpus/_assets.json` for the asset profile (MoA, modality, phase, biomarker).
4. **Closed-corpus rule:** use ONLY the corpus or the pasted release; never web-source; flag gaps `[[NEEDS SOURCE]]`.

## House-fidelity reproduction rules (learned from the published-alert archive)
These close the gap between a generic draft and the exact house News Flash. Apply them every time:
1. **Program line — always two reference links.** `Stemline's Program: ORSERDU (Elacestrant) (SERD) – [[Approved|FDA label URL]] ER+/HER2- ESR1-mutated mBC; [[Phase 2|ClinicalTrials NCT URL]] ER+/HER2- mBC`. Reuse the exact corpus links; never leave these unlinked.
2. **Quotes are verbatim and complete.** Reproduce each source quote in full — do NOT paraphrase or shorten with "…". Attribution format: `"<full quote>" – said <Name, credentials>, <Title>, <Company>` (en-dash "–", the word "said"). One `quote` block per speaker; keep all speakers the release names.
3. **Every prior milestone is a dated, linked bullet.** In Detailed News, precede the current event with the asset's prior milestones as `In <Mon YYYY>, <event> [[anchor|url]]` (e.g., Fast Track / BTD / prior readout / filing). Pull these + their links from `references/corpus/`.
4. **Trial details = one dense line:** `Trial details: Phase X; [[TRIAL|NCT URL]]; n=<N>; <status>; <arms>; <population> (<line>); Primary outcomes: <endpoint>; PCD: <date>; Locations: <geo>`.
5. **Results nested with sub-labels.** Under a `Results` bullet use `Efficacy:` then `Safety:` sub-bullets (o-level). Yellow-highlight the load-bearing efficacy claim, the "not reached in ITT / negative" clause if present, and the safety verdict.
6. **Keep source qualifiers verbatim**, including parentheticals (e.g., "(continue assessment)", "(ITT)", "co-primary").
7. **ER-directed competitors → ORSERDU read-through.** For oral SERDs and ER-degraders (incl. ER PROTAC degraders), include the CIS read-through that they will likely pursue an **ESR1m-specific label, like ORSERDU** (direct). For non-ER mechanisms, keep it indirect or omit (guardrail).
8. **Headline pattern:** `red` = `DRUG (INN; modality) / Company:` · `rest` = the plain event · `click:true`.
9. **Two-box frame.** Output is wrapped in bordered boxes (Index box + Detailed News box). This is automatic in the builder — do not remove the `bar`/`bookmark` markers.
