# Batch report — Iter 02 (Celcuity Q4'25) + Iter 04 (Lilly Q4'25)

Blind generations against the **iter-01-upgraded** skill. Both outputs were strong (full named Q&A, no Background, conditional net-loss, locked trial-details template, multi-source footers) — confirming the iter-01 rules hold. The residual deltas below are finer and generalize into new rules.

## Iter 04 — Eli Lilly Q4 2025  (gold: `Eli Lilly_ Q4 2025.docx`; generated: 42 blocks)
Why the gold is superior / what the skill failed to specify:
1. **Whole asset missed — Tersolisib** (LY4064809/STX-478, mutant-selective PI3Kα; PIKALO-1 & PIKALO-2). The generator worked from the pre-known asset list (Verzenio + imlunestrant) and never surfaced Lilly's next-gen PI3Kα program — a directly BC-competitive asset. → **Rule 4: cover EVERY BC-relevant asset incl. next-gen/early; scan the whole call, not a fixed list.**
2. **INLURIYO launch sales ($14M Q4'25) missed.** Gold logs the competitor's first post-launch quarter; generator reported only the approvals. → **Rule 3a: every tracked product incl. new launches at small $.**
3. **EMBER-3 combo efficacy missed** (mPFS 10.9 mo, HR 0.59). → Rule 4a (pivotal efficacy depth).
4. **Thinner financials/guidance** — gold carries volume/price/FX decomposition, R&D as % of revenue, marketing/S&A, GAAP net income+EPS, and the full guidance set (revenue, **performance margin, tax rate**, EPS). → Rule 3 big-pharma line list.
5. Gold uses the terse **"No Q&As relevant to the scope of the project were discussed"** (BC drew no analyst Qs); generator wrote a verbose note. → Rule 5 terse phrase.

## Iter 02 — Celcuity Q4 2025  (gold: `Celcuity Q4 2025.docx`; generated: 69 blocks, all 17 Q&A reproduced)
Why the gold is superior:
1. **Pivotal-readout safety table missing.** Gold gives Grade ≥3 TRAEs (neutropenia 62.3% vs 0.8%, stomatitis 19.2%, rash 4.6%, hyperglycemia 2.3%) + discontinuation 2.3%, plus **mDOR 17.5 mo** and **31% relative ORR improvement** and the "highest reported / unprecedented" framing. Generator gave mPFS/HR + "well tolerated, no new signals." → **Rule 4a: full efficacy (mDOR/ORR/framing) + Grade ≥3 TRAE table + discontinuation %.**
2. **Biotech financial lines missing** — gold reports **non-GAAP adjusted net loss** ($38.4M/$0.73 Q4; $150.8M/$3.22 FY) and **net cash used in operating activities** ($36.4M Q4; $153.3M FY) alongside GAAP net loss; also the expense-movement $-breakdown. → **Rule 3 biotech four-line standard + movement breakdown.**
3. **Patent/exclusivity** ("gedatolisib protected until 2042") — competitively relevant, missed. → Rule 4a.
4. **Q&A grouped under thematic subheaders** in the gold (Clinical / Commercial / Adoption / Safety / Lifecycle / Global), vs the generator's flat Q1..Q17. → Rule 5 thematic grouping option.
5. **Point-in-time trial n** — gold VIKTORIA-2 n=674 (contemporaneous) vs generator's live-registry n=1,180. Reinforces the "prefer point-in-time, note as-of" rule.

## Skill changes applied (canonical SKILL.md)
- **Rule 3** rewritten: biotech four-line standard (GAAP + non-GAAP net loss/EPS + operating cash burn + cash/runway); big-pharma line set (volume/price/FX decomposition, R&D %rev, marketing/S&A, net income + GAAP/non-GAAP EPS, full guidance metric set); report Q **and** FY on annual calls; break down expense movements.
- **Rule 3a**: every tracked/competitor product incl. new launches at small $; Global/US/Intl × Q/FY × %chg grid; never drop a product/comparator.
- **Rule 4**: cover EVERY BC-relevant asset incl. next-gen/early (Tersolisib example); scan the whole call.
- **Rule 4a (new)**: pivotal/competitor readouts need full efficacy (mPFS/HR/p + mDOR + ORR abs/rel + framing) AND a Grade ≥3 TRAE safety line + discontinuation %; capture patent/exclusivity.
- **Rule 5**: terse no-relevant-Q&A phrase; thematic Q&A grouping for multi-theme calls.
- **Rule 6**: CIS lead-in label taxonomy + anchor in concrete figures.
- **Rule 9 (new)**: recent this-period milestones dated & inline ("Achieved milestones") — the earnings substitute for a Background timeline.

## Deferred
- Iter 03 (AZ+Novartis+Pfizer Q1'25): the generator tried to fan out to its own sub-agents and didn't write its file — re-run as a single self-contained agent (no sub-spawning) next.
- Engine `table` block for marketed-product sales (python-docx) — checkpoint task.
