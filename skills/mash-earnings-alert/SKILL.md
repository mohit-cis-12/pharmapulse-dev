---
name: mash-earnings-alert
indications: ["*"]
description: >
  Generate production-grade MASH Competitive Intelligence (CI) Alerts for the "Earnings & Financial Updates"
  category, branded for Boehringer Ingelheim. Use whenever the user provides earnings/financial news touching a
  MASH/MASLD player — quarterly or full-year results, an earnings or investor call, sales/revenue or run-rate
  figures, revenue or pipeline guidance, analyst-day or conference (e.g., TD Cowen) commentary, or stock/financial
  reaction. Triggers on: "earnings CI alert", "Q1/Q2/Q3/Q4 earnings", "earnings call summary", "results alert",
  "guidance update", "sales/run-rate alert", or pasting an earnings press release / call transcript. Produces a
  branded .docx matching the house template — teal masthead, grey labels, Boehringer Forward Text 10pt,
  Summary → Insights → Details → Key Q&A takeaways → Reference, blue hyperlinks, and green-header data tables.
---

# MASH Earnings & Financial Updates CI Alert Skill

Turn a MASH-relevant earnings/financial update into the firm's exact CI alert. Always output a branded `.docx`
built by cloning `templates/ci-alert-template.docx` via `scripts/build_alert.py`. Branding/engine are shared with
the other MASH skills; what's specific here is the **financial framing** and the signature **Key Q&A takeaways**.

## Step 0 — CLOSED-CORPUS RULE (non-negotiable)
Background/context comes only from `references/companies/`, `references/companies/_Landscape.md`, and prior CI
alerts — plus the triggering results release / call transcript. **Never use the open internet / web search /
training knowledge.** Reuse the exact links the corpus holds. Missing fact or link → `[[NEEDS SOURCE: …]]`.

## Step 1 — Pull the company background (closed corpus)
Use `references/companies/_index.md` to find the company, read its file word by word, and pull prior quarters,
guidance history, asset/commercial context and the exact links. Frame competitive read-through for the client
(Boehringer Ingelheim / survodutide) factually.

## Step 2 — Section structure (this category)
```
Masthead + date · "Detailed News" · Headline · Summary · Insights · Details · Key Q&A takeaways · Reference(s)
```
- **Headline** — sentence case; lead with the financially/commercially material fact ("Rezdiffra nears blockbuster
  status with $958 M in 2025 sales"; "Madrigal Q1 2026 earnings call: …").
- **Summary** — 1–2 sentences: company, period, and the headline number(s) — net sales, growth, guidance. Facts only.
- **Insights** — 3–6 **bold lead-in:** bullets: launch trajectory / category validation, competitive share vs named
  rivals, guidance implications, what it signals for the client's positioning. No hype.
- **Details** — bold sub-labels: "**Financial highlights:**", "**Sales:**", "**Guidance:**",
  "**Commercial/pipeline commentary:**". Report figures precisely (currency, % CER, run-rate, patient counts);
  use a **green-header table** for quarterly/annual or by-product breakdowns where useful.
- **Key Q&A takeaways** — the signature section: short bullets capturing the management answers from the call's Q&A
  most relevant to MASH (uptake, pricing, competition, pipeline timing). Use "Key Q&A Summary" if you prefer.
- **Reference(s)** — results release, IR deck, call link; cross-link the prior related CI alert with a date note.

## Step 3 — Voice
Senior CI analyst, financially precise, no hype. Currency + units exact ("$958.4 M", "+5% CER", "~$1B run-rate",
"36,250 patients"). Drug naming `Name (INN, mechanism, route)` on first mention; trials ALL CAPS; data paired;
US spelling; past tense. Avoid game-changer/blockbuster-as-hype (state "blockbuster-capable" only when the corpus does).

## Step 4 — Hyperlink map (corpus + release only)
Results release / IR deck → company IR; product → corpus link; trial → ClinicalTrials.gov (corpus); milestone dates
→ corpus source; prior CI alert → BI MASH Library. Reuse corpus links; only the release may add a new one; else flag.

## Step 5 — Build the .docx
`python scripts/build_alert.py <spec>.json <output>.docx templates/ci-alert-template.docx`, using the `sections` form:
```json
{"date":"6th May 2026","headline":"…","reference_label":"Reference",
 "sections":[
   {"label":"Summary","blocks":[{"runs":[{"t":"…"}]}]},
   {"label":"Insights","blocks":[{"bullet":0,"runs":[{"t":"Lead-in: ","b":true},{"t":"…"}]}]},
   {"label":"Details","blocks":[{"bullet":0,"runs":[{"t":"Sales: ","b":true},{"t":"…"}]},
       {"table":{"header":["Metric","Q4 2025","FY 2025"],"rows":[["Rezdiffra net sales","$321.1 M","$958.4 M"]]}}]},
   {"label":"Key Q&A takeaways","blocks":[{"bullet":0,"runs":[{"t":"…"}]}]}
 ],
 "references":[{"text":"Q1 2026 results","url":"https://…"}]}
```
Segment forms: `{"t":"text"}` · `{"t":"…","b":true}` · `{"link":"anchor","url":"…"}`. Bullet: `null`/`0`/`1`. Tables use the green header; `spacer_col` for a gap column.

## QUALITY CHECKLIST
- [ ] Order: Masthead → Detailed News → Headline → Summary → Insights → Details → **Key Q&A takeaways** → Reference
- [ ] Figures exact (currency/units/% CER/run-rate/patient counts); a breakdown table where useful
- [ ] Insights tie numbers to strategy (trajectory, share, guidance, client read-through)
- [ ] Key Q&A takeaways present when a call/Q&A accompanies the release; omit if not
- [ ] Drug names (INN, mechanism, route); trials ALL CAPS; data paired; US spelling; no hype
- [ ] **Closed corpus only**; gaps flagged `[[NEEDS SOURCE: …]]`; prior CI alert cross-linked
- [ ] Built from template (branding intact); date set; links blue and resolve; .docx opens cleanly
