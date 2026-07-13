# Iteration 01 — Arvinas Q3 2024 + Eli Lilly Q3 2024

**Gold alert:** `Earnings Call Summary Arvinas and Pfizer Q3 2024.docx` (23.8 KB; covers Arvinas + Lilly under ER+/HER2- mBC)
**Source (fetched live):** Arvinas Q3'24 release (GlobeNewswire), Lilly Q3'24 release (PRNewswire mirror) + Lilly Q3'24 call transcript (Motley Fool) + Clinical Trials MCP for trial n/arms.
**Generated (blind, current skill):** `generated/01_arvinas_lilly_q3_2024.spec.json` → 70 blocks. Generator saw ONLY the skill + live source, never the gold.

## Method
Blind generation isolates what the *skill text itself* fails to specify: any gap the generator left is a gap in the skill, not in the operator's judgement. Findings below are cross-checked against a structural audit of all 148 archived alerts (see table at bottom) so we encode house rules, not one-off traits.

## Where the OLD alert is superior (CI value) — and the skill fix

### 1. Verbatim Q&A is the alert's densest CI payload — skill under-specifies retrieval  ★★★ (highest)
- **Gold:** Arvinas carries **six** full Q&A pairs (Q1–Q6), Lilly a full BC Q&A — lightly-cleaned **verbatim**, with the load-bearing sentence yellow-highlighted. This Q&A carries facts that never appear in the press release: fulvestrant control-arm benchmark (**mPFS 3–4 months**), EMERALD-vs-postMONARCH framing, ESR1m-vs-ITT expectation, the Palbo-vs-Atirmo combinability rationale, VERZENIO-vs-KISQALI adjuvant share defense, IRA/Part-D read.
- **Generated:** **0** Arvinas Q&A (flagged `[[NEEDS SOURCE]]` — transcript unreachable after 4 tries) and only **1 paraphrased** Lilly Q&A pair.
- **Why gold wins for CI:** the competitive benchmarks a Stemline strategist needs (what the fulvestrant arm will do, how elacestrant's ESR1m label precedent is viewed) live *only* in the Q&A. Losing it guts the alert.
- **Skill fix:** (a) Make full verbatim Q&A a **hard requirement** for earnings alerts. (b) Add a **transcript-retrieval playbook**: the PR never contains Q&A — pull it from the call transcript (Motley Fool `fool.com/earnings/call-transcripts`, Insider Monkey, Seeking Alpha) and, if those are JS-blocked, drive the **webcast replay in the browser**. (c) Reproduce verbatim (lightly cleaned), never paraphrase.

### 2. Yellow highlighting belongs INSIDE Q&A answers — current rule forbids it  ★★
- **Gold:** highlights the single load-bearing clause *within* each Q&A answer (e.g. "*we would expect it to be somewhere in the 3–4-month range*").
- **Current skill / formatting_rules:** "Not in CIS Commentary, headline, **or quotes**" and "~4–8 per alert" — the generator correctly followed this and therefore **under-highlighted**.
- **Skill fix:** allow/encourage one yellow load-bearing clause per Q&A answer; raise the per-alert budget (the archive routinely has 12–18 highlights).

### 3. Earnings alerts carry NO Background timeline — skill wrongly mandates one  ★★
- **Gold:** no Background section (financials → pipeline → quote → Q&A → Source). Archive: **Background appears in only 3/148 (2%)**.
- **Generated:** added a Background timeline for both companies (obeying the skill's "Background is mandatory").
- **Skill fix:** remove "Background is mandatory" for the earnings format; weave prior context into CIS/Details instead.

### 4. Trial-details need one full, fielded line per trial (incl. every sub-study)  ★★
- **Gold template:** `Phase X; [Trial](NCT); n=…; <status>; <arms>; Primary outcome: …; PCD: <date>; Location: <geo>` — and it lists **every** TACTIVE sub-study (A/B/C, K) as its own full line under "Continue enrolment for the following studies".
- **Generated:** compressed the sub-studies into one bullet; used a parenthetical format missing explicit `Status` and `Location:` labels.
- **Skill fix:** lock the exact field order + labels; require one line per trial including sub-studies (archive: trial-details 94%, PCD 95%).

### 5. Net loss / per-share is conditional, not universal  ★
- **Current skill:** "include net loss + per-share" (stated unconditionally).
- **Archive:** net loss 17%, per-share 27% — these are **biotech/loss-making** company lines (Arvinas yes; Lilly no).
- **Skill fix:** make it conditional on loss-making issuers; for profitable big pharma lead with revenue/EPS-growth + segment/product sales instead.

### 6. Marketed-product sales render as a TABLE for big pharma  ★ (engine gap)
- **Gold (Lilly):** a VERZENIO sales **table** (Global/US/Intl × Q3'24/Q3'23/%chg/9M) with green % deltas.
- **Generated:** collapsed to nested bullets (skill says "engine has no table").
- **Fix:** add a lightweight `table` block to `build_newsflash.py` (python-docx supports tables) — deferred to a checkpoint; until then, keep the paired-bullet fallback but demand all four cells (Q/Q prior/%chg, and 9-month) so no data is lost.

### 7. Point-in-time trial values, not drifted live registry values  ★
- Gold VERITAC-2 `n=560, PCD Nov 2024`; live CT.gov now `n=624, PCD Jan 2025`. For a historical alert the **contemporaneous** value is correct.
- **Skill fix:** prefer the press-release / point-in-time registry value; note "as of <call date>".

## Where the skill already MATCHES or BEATS the gold (do not regress)
- **CIS Commentary:** the skill's insight-first bullets with bold lead-ins ending on the ORSERDU read-through are **better** than the gold's more factual CIS. Keep — but add the gold's virtue: anchor each bullet in a **concrete dated catalyst or figure** (enrolment completion 4Q24, topline 4Q24/1Q25, VERITAC-3/TACTIVE readouts), not generic strategy prose.
- Multi-company grouping by disease area, paired-YoY figures, deep ▪→•→o nesting, multi-source footer, `(Click for details)`/back-to-top anchors: all reproduced correctly.

## Archive structural audit (n=148 alerts, text ≥300 chars)
Background 2% · Q&A 80% (85% of full alerts) · Trial details 94% · PCD 95% · Source 99% · Back-to-top 97% · Key financials 97% · Webcast 76% · Presentation 84% · Net loss 17% · Per-share 27%.

## Skill changes applied this iteration
See `TRAINING_LOG.md` iteration 01 for the exact SKILL.md diffs.
