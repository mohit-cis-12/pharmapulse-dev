---
name: stemline-earnings-call-summary
description: >-
  Stemline – Earnings Call Summary. Turn a pasted quarterly earnings release, results summary, or earnings-call transcript for a breast-cancer competitor into the Menarini Stemline Oncology Earnings Call Summary alert (.docx AND .pdf) in the News Flash house format. Triggers: "Stemline Earnings Call Summary", "earnings call summary", "Q1/Q2/Q3/Q4 earnings", "quarterly results alert", or pasting an earnings press release / transcript for a tracked company (Arvinas, AstraZeneca, Novartis, Pfizer, Lilly, Roche, Gilead, Daiichi, Celcuity, Olema, etc.).
---

# Stemline – Earnings Call Summary

Produce the client-ready Menarini Stemline Oncology **Earnings Call Summary** alert (.docx + .pdf) in the
News Flash house format (Stemline banner → Index → Stemline's Program → headline → CIS Commentary →
Detailed News → Source → Back to top). Client = Menarini Stemline Oncology; lead asset ORSERDU
(Elacestrant). Written from Stemline's competitive point of view. Engine: `scripts/build_newsflash.py`.

## Earnings-specific structure
- **Headline** (black bold, no red): `<Company> Q<x> 20YY Earnings Call` + `(Click for details)` — set `headline` with **no `red`**, `rest` = the call title, `click:true`.
- **CIS Commentary** — financial + clinical read-through and the competitive implication for ORSERDU / the SERD landscape.
- **Detailed News** — a disease-area subheader (`plain` bold, e.g. "HR+, HER2- metastatic Breast Cancer"), then `<Company> Q<x> Earnings Call (date, time)` (`plain` bold), then:
  - `**Key Financial Results**` with ▪ → • → o → ▸ deep nesting for revenue/expense/cash detail (paired YoY values).
  - `**Pipeline Updates:** <asset>` with ▪ → • → o; highlight regulatory items (NDA acceptance, PDUFA) in yellow.
- Keep figures paired ("$41.9M vs $102.4M").

See `examples/sample_earnings_arvinas_q3.json` for a complete worked spec.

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
Bold + yellow the single load-bearing fact in a Detailed-News bullet (key figure, regulatory
action, topline result, designation) — ~1 per bullet. **Also highlight the one load-bearing clause
inside each Q&A answer** (the benchmark, endpoint, competitive comparison or timing the analyst was
digging for — this is where the densest CI lives). Budget **~12–18 highlights per full earnings
alert**, not 4–8. Never highlight in CIS Commentary, the headline, or prepared-remark quotes.

## Build & deliver
`python3 scripts/build_newsflash.py <spec>.json "<output base>"` → `.docx` + `.pdf` (both delivered).
Never invent facts; link real URLs (press release, ClinicalTrials.gov, agency). Full visual spec in
`reference/formatting_rules.md`. Part of the **Stemline – <category>** alert family (News Flash engine).


## File naming
`Earnings Call Summary - <subject>.docx/.pdf`

---

## CI-quality rules (mandatory — this is what makes the alert client-ready)
- **Insight-first, not fact-first.** Every CIS Summary/Commentary bullet states an *implication* — the "why it matters" (commercial expansion, physician adoption, patient access, competitive positioning, franchise impact, reimbursement, market entry, sequencing) — not a restated press-release fact.
- **Anchor every CIS bullet in a concrete dated catalyst or figure** (e.g. "enrolment completes 4Q24; topline 4Q24/1Q25", "$1.37B VERZENIO, +32%") — NOT generic strategy prose ("positions the franchise to…"). The archived alerts win on specificity: named trials, named comparators (Palbo vs Atirmo), exact dates and dollar figures. Keep the implication AND the hard peg.
- **Human, advisory voice.** Write flowing, measured sentences ("may / could / potentially / positions … to"). Avoid robotic "Label:" bullets, arrows (→) and telegraphic shorthand in the CIS Summary.
- **Bold the load-bearing keywords** in each CIS bullet (parties, deal terms, franchise, reimbursement, the competitive read-through) — 2–4 per bullet, not over-bolded.
- **Asset-relevance guardrail.** Identify the actual asset + mechanism + strategic thrust of the news. Invoke the ORSERDU / oral-SERD read-through ONLY when genuinely relevant, and say whether it is **direct or indirect** (e.g., "does not directly alter the SERD landscape, but…"). NEVER force an ESR1/ORSERDU overlap for non-SERD news.
- **End CIS with the Stemline/ORSERDU implication** (the "why it matters" for the client).
- **Detailed News = the earnings CI flow**: disease-area subheader → `<Company> Q<x> Earnings call (date, time)` → **Key Financial Results** → **Pipeline Updates** (per asset, with Trial-details lines) → prepared-remark **quote** → **full Q&A** → **Source** → back-to-top. (No Background section — see above.) Yellow-highlight load-bearing facts throughout per the Highlighting rule (~12–18 across a full alert, incl. one per Q&A answer).
- **NO Background timeline in earnings alerts.** The earnings format runs financials → pipeline → Q&A → source; it does **not** carry the dated milestone timeline used by approval/data News-Flash alerts (present in only ~2% of the earnings archive). Weave prior context inline into CIS / Details instead of a standalone Background section.

## Source retrieval (live + corpus)
The earnings alert is built from the **live source**, deepened with the corpus. Order of operations:
1. **Primary source = the quarterly earnings press release.** If pasted, use it. If only a URL/company is given, fetch it — IR pages are JS/Cloudflare walls that time out, so retrieve the **wire-service mirror** (globenewswire.com / prnewswire.com / businesswire.com) via web search, or the SEC 8-K sales/earnings exhibit. Financials + pipeline live here.
2. **Q&A = the earnings-call transcript**, NOT the press release. Pull it from `fool.com/earnings/call-transcripts`, Insider Monkey, or Seeking Alpha; if JS-blocked, drive the **webcast replay in a browser**. (See house-fidelity rule 5.)
3. **Trial-detail fields** (n, arms, primary outcome, PCD, geography): use the earnings release's stated values first (point-in-time); otherwise the trial registry (ClinicalTrials.gov / EU CTR). Prefer the **contemporaneous** value ("as of <call date>") over drifted live-registry numbers.
4. **Corpus (`references/corpus/`) = background depth + reused links.** Find the drug/company in `_index.md`, open `companies/<File>.md`, weave load-bearing prior context into CIS/Details, and **reuse the exact source links** already published for that entity. Use `_assets.json` for the asset profile (MoA, modality, phase, biomarker).
5. **Never invent facts.** Link only real URLs; flag any gap `[[NEEDS SOURCE]]` rather than filling it.

## House-fidelity rules for Earnings Call Summaries (learned from the published-alert archive)
1. **Headline is black** (no red drug-line): `<Company> Q<x> 20YY Earnings Call` + `(Click for details)`.
2. **Detailed News opens** with a bold disease-area subheader (e.g., "HR+/HER2- Metastatic Breast Cancer"), then `<Company> Q<x> Earnings call (<date>, <time>)`.
3. **Key Financial Results** deep-nest ▪→•→o→▸; keep every figure **paired YoY** ("$44 M vs $24.3 M"); cash/runway, and break down major movements; yellow-highlight the load-bearing figures (opex, net loss, cash). **Net loss + per-share (EPS) only for loss-making / pre-commercial issuers** (biotechs — Arvinas, Olema, Atossa, Celcuity, etc.); for profitable big pharma lead with total/US/ex-US revenue growth, segment splits and marketed-product sales instead.
3a. **Marketed-product sales as a table** for multi-product big pharma (VERZENIO, TRUQAP, etc.): render `<Product>` × `<Q current / Q prior / % change / 9M current / 9M prior / % change>` with the **% change in green**. Until the engine ships a `table` block, fall back to paired `o`-bullets but keep **all** cells (current, prior, %chg, and the 9-month pair) — never drop the comparator.
8. **Financial ranges** — write each endpoint fully denominated ("$61.0 B to $64.0 B", "$2.90 to $3.10"), not compressed ("$61-64 B").
4. **Pipeline Updates per asset:** one `Trial details:` line **per trial, including every sub-study**, in this exact field order → `Phase <n>; [<Trial acronym>](NCT); n=<N>; <recruitment status>; <arm(s) vs comparator>; <indication + line>; Primary outcome: <endpoint>; PCD: <mon-year>; Location: <geo>`. List ongoing studies not yet reporting under a "**Continue enrolment for the following studies:**" group, each its own full line. Efficacy as **paired bullets** (arm vs comparator: mPFS / HR / p-value) since the engine has no table; designations & milestones with links.
5. **Reproduce the FULL Q&A verbatim** (Q1…Qn) — do not truncate, do not paraphrase (lightly clean fillers only). The Q&A routinely carries the alert's densest CI — control-arm benchmarks, endpoint expectations, BICR/OS, ESR1m-vs-ITT reads, combo rationale, share-defense and IRA/pricing reads that never appear in the press release. Render as bold `Q#:` (name the analyst/firm when known) then `A:` (name the exec). **The Q&A is NOT in the press release — retrieve the call transcript** (fool.com/earnings/call-transcripts, Insider Monkey, Seeking Alpha; browser-drive the webcast replay if JS-blocked). If a call's Q&A is genuinely unreachable, keep the section and flag `[[NEEDS SOURCE]]` rather than dropping it. Highlight one load-bearing clause per answer (see Highlighting rule). For multi-company alerts, keep only the Q&A exchanges relevant to the tracked disease area / assets and note that off-topic Q&A (e.g. cardiometabolic) was omitted.
6. **CIS = themed sections** with ***bold-italic lead-in labels***; end with the **ORSERDU / Elacestrant competitive read-through** (e.g., "could threaten the mutation-specific positioning ORSERDU leverages").
7. **Reuse the exact IR links** — deep press-release links (including `#:~:text=` and `?qmodStoryID=`), the webcast/media-server URL, and designation/source pages.
