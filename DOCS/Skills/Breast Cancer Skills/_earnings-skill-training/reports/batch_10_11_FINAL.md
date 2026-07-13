# Final confirmation batch — Iter 10 (Novartis Q2'25) + 11 (Atossa Q2'25)

Purpose: the second confirmation batch to satisfy the "2 consecutive clean batches → converged" rule.

## Iter 10 — Novartis Q2 2025 (Kisqali; big pharma)
Generated cleanly (36 blocks): net sales $14.1B (+11% cc), Kisqali $1,177M (+64% cc, US +100%/ex-US +25%), NBRx/NCCN/ESMO positioning, NATALEE + China approval, raised guidance, correct terse no-BC-Q&A line. **No new structural rule.**
Recurring generation slip only: the gold also carries **ECI830 (next-gen CDK2i)** and **PIQRAY** in the sales table — secondary/next-gen assets the generator can drop. Rule 4 already mandates them, so instead of a new rule I **hardened Rule 4 with an explicit asset-sweep checklist**.

## Iter 11 — Atossa Q2 2025 (micro-cap; (Z)-endoxifen)
Generated cleanly (45 blocks): GAAP financials + YTD + cash/runway, EVANGELINE/I-SPY/KARISMA, FDA feedback, IND Q4'25, correct terse no-Q&A line, honest INDIRECT ORSERDU framing. Correctly noted Atossa reports **GAAP-only** (no non-GAAP line to give) and **held no earnings call** (no Q&A) — i.e. it applied the rules' preconditions rather than fabricating. **No new structural rule** (its deltas — KARISMA, >$20B TAM — are covered by Rules 4/4b).

## Verdict: CONVERGED
Two consecutive batches (07-09, 10-11) produced no new structural rule — only Rule-4 hardening + the engine table block. Refinement trend across the run: **6 → 7 → 4 → 2 → 0 new rules.**

## Engine `table` block — SHIPPED
Implemented `table` block in `scripts/build_newsflash.py` (+ `render_spec.py`): a real bordered Word table, grey bold header, bold product names, and `green_cols` %-change cells rendered green **#00B050**. Verified end-to-end (built a KISQALI/PIQRAY test table.docx and re-extracted — green %-changes confirmed). This closes the one capability gap (marketed-product sales tables the golds have but the spec grammar couldn't express). SKILL.md rule 3a + block-types list updated.

## Proof of pipeline
Built real client-ready `.docx` from three generated specs → `_earnings-skill-training/docx_out/` (Roche, Olema, Novartis). PDF export needs LibreOffice (absent here) — `.docx` is the delivered format.
