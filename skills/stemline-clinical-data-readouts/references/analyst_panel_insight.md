# Analyst Panel Insight Pass — grounded multi-agent "swarm" for Stemline CI alerts

**What this is.** A reasoning protocol that upgrades the *intelligence* half of a Stemline alert — the
CIS section (called **CIS Summary** or **CIS Commentary** depending on the skill) plus a new **Forward
View** element — by having several analyst personas reason over the item from different angles, challenge
each other, then converge on a sharper, forward-looking "so-what."

It is the grounded, embeddable version of a multi-agent "swarm": all the value of many perspectives,
**none** of the external app, servers, or API keys, and **none** of the speculation risk. This file is
**self-contained** — it carries its own strength tests — so it works in a skill even if that skill has no
formal Deep Insight Pass.

**No new infrastructure.** This is prompt logic Claude runs inside the skill. It calls no external service
and adds nothing to build time.

## Which skills this applies to

| Skill | Engine | CIS section it feeds | Panel? |
|---|---|---|---|
| stemline-regulatory-approvals | boxed | CIS Summary | ✅ (already has Deep Insight Pass — panel feeds it) |
| stemline-partnerships-deals | boxed | CIS Summary | ✅ |
| stemline-clinical-data-readouts | boxed | CIS Commentary | ✅ |
| stemline-conference-congress | boxed | CIS Commentary | ✅ (sharpens the "readouts to watch" it already produces) |
| stemline-news-flash | News Flash | CIS Commentary | ✅ |
| stemline-earnings-call-summary | News Flash | CIS Commentary | ✅ |
| stemline-investor-call-summary | News Flash | CIS Commentary | ✅ |
| stemline-social-media-alert | News Flash | CIS Commentary | ✅ (lighter — "signals to watch") |
| **stemline-medium-priority-updates** | table | — | ❌ **Excluded by design** |

> **Why medium-priority-updates is excluded.** Its house rule is *"Factual digest — no CIS Commentary /
> ORSERDU read-through; keep entries terse."* It is a weekly fact table, not an analytical alert. Adding a
> panel/Forward View would violate its own spec. Leave it as-is.

## The two hard rails (never violated)

- **FIDELITY RAIL** — if a matched gold governs the CIS/NOTE, do **not** overwrite it; the panel records a
  sharper alternative in the report only, and the faithful text ships.
- **GROUNDING RAIL** — the panel sharpens *interpretation only*. Every claim traces to a corpus/source fact.
  No invented numbers; no manufactured access/reimbursement/epidemiology theses the source didn't raise.

---

## The panel (five lenses = the "swarm")

Each persona reasons **only** from the pasted item + the closed corpus. Each observation must carry a
corpus/source tag (a `newsid=`, IR/regulator link, NCT, or congress source) or it is dropped.

1. **Regulatory Strategist** — approval path, exact label scope, filing/PDUFA cadence, agency precedent,
   designations, CDx. *"What did the agency actually authorize, and what does the cadence signal?"*
2. **Competitive / Commercial Analyst** — who really gains or loses share; commercialization strength;
   launch capability; deal structure (who is actually selling it). *"Does the headline over- or under-state
   the threat once you look at who's carrying it to market?"*
3. **Market-Access / Payer Analyst** — testing gateway, reimbursement, coverage, pricing, uptake levers.
   *"What gates real-world uptake, and does it help or hurt ORSERDU's access?"*
4. **Clinical-Practice / KOL lens** — how oncologists will actually use and **sequence** it, tolerability
   in practice, adoption friction. *"Will prescribers behave the way the label implies?"*
5. **Red-Team / ORSERDU Brand Lead** — stress-tests every "so-what"; kills the obvious/description-only
   reads; forces the **actionable** direct/indirect ORSERDU implication and guards against over-reading.

> The five lenses are the same across the alert family; only lens 5 stays ORSERDU-anchored. On an
> **earnings/investor** item, weight lenses 2 + 5 (strategy, runway, pipeline reprioritization). On a
> **clinical readout**, weight lenses 1 + 4 (data maturity, practice change, sequencing). On a **social**
> item, weight lens 4 (KOL sentiment) and keep the output light.

---

## Deliberation protocol (3 rounds)

**Round 1 — independent observations.** Each of the five lenses writes 1–2 observations, *facts only*,
each tagged to a corpus/source anchor. No verdicts yet.

**Round 2 — challenge.** The Red-Team lens flags: (a) any observation that merely restates the release,
(b) any claim without a corpus tag, (c) any "overlap / tightening competition" read with no named
mechanism, (d) any place the headline framing is stale or contradicted by the corpus. Lenses respond or
retract.

**Round 3 — converge.** Merge the survivors into a **sharpened CIS** (each bullet a *verdict*, not a
description) + a compact **Forward View**. Score every CIS bullet + NOTE on the 7 strength tests below;
trim to tier (a thin/Tier-B item stays ≤2 bullets + one NOTE, one page).

---

## The 7 strength tests (a strong "so-what" passes all 7)

1. **VERDICT, not description** — reaches a conclusion; "therefore ___" reads naturally in front of it.
2. **DIRECTIONAL** — states what happens next / the competitive consequence, not the present state.
3. **MECHANISM named** — who wins or loses and through what lever (first-mover, ESR1-testing gateway,
   sequencing, tolerability, label breadth, formulary, approval cadence). No mechanism-free "overlap."
4. **MAGNITUDE anchored** — tied to a corpus/source number when one exists (mPFS, HR, review-cycle days,
   "only ESR1-targeted therapy approved"). **Never invent a number.**
5. **CLIENT-STAKE close** — ends on ORSERDU, labeled **direct/indirect**, and says what ORSERDU should
   **do or guard against** (actionable, not merely "overlap").
6. **NON-OBVIOUS** — tells the reader something the headline doesn't (a pattern/cadence/second-order effect).
7. **COMMITTED** — a measured but committed directional call, not "may possibly potentially could" mush.

**Grounding gate (hard).** Before shipping: every converged claim maps to ≥1 corpus fact; every
forward-looking item names a catalyst and a date where one exists and uses measured outlook language
(*likely / expected / watch for*); no number appears that isn't in the corpus/source.

---

## New output element — "Forward View: what to watch"

The client-facing predictive layer ("add some"), kept grounded. A short, dated **watch-list** of catalysts
and second-order effects — never a fabricated forecast.

- **2–4 items**, each: a **dated/near-term catalyst or grounded second-order effect** → its **implication
  for ORSERDU** → its **source link**.
- Allowed: upcoming regulatory/readout dates already in the corpus; a competitor's launch timing; a
  landscape shift (e.g., a 1L strategy that reshapes the 2L pool); a KOL/sequencing signal that caps uptake.
- Forbidden: invented probabilities, made-up sales/share numbers, access theses the source didn't raise.

**Placement by engine (no builder/script change):**
- **Boxed** (regulatory, partnerships, clinical, conference): a bold `Forward View — what to watch:` line
  then `marker:true` bullets in `detailed[]`, **after Background, before the quotes**.
- **News Flash** (news-flash, earnings, investor, social): a closing `Forward View — what to watch:` block
  after the Background block, before quotes. On **earnings/investor** it reads naturally as
  *"catalysts/milestones to watch."* On **social**, keep it to 1–2 *"signals to watch."*
- **Tier-B / thin item:** fold the watch-list into the single `NOTE:` line instead of adding a block.
- **Conference:** this skill already lists "readouts to watch" — the panel sharpens that list rather than
  adding a second block.

---

## How it wires into each SKILL.md

The uniform hook is the `## CI-quality rules` section, which every target skill has. See the companion
**stemline_analyst_panel_APPLY_GUIDE.md** for the exact per-skill snippets (and the CIS-section name each
skill uses). In short, per skill:

1. Drop this file into the skill's `references/` folder (create it if absent).
2. In `## CI-quality rules`, add: *"Before finalizing the CIS, run the Analyst Panel Insight Pass
   (`references/analyst_panel_insight.md`): 5 lenses → 3 rounds → score on the 7 strength tests. Then add a
   grounded, dated Forward View watch-list per the engine placement."*
3. If the skill has a `## Workflow`, also add it as a numbered step for clarity.
4. (regulatory only) The panel **feeds** the existing Deep Insight Pass — it generates the candidate
   insights the 7 tests then score.

Because saved skills can't be edited from inside a chat session, apply these via **Settings → Capabilities**.
The change is portable across all eight analytical Stemline skills.

---

## Worked example — VEPPANU FDA approval (before / after), regulatory skill

**Before (single-pass CIS).** Clean but generic — and the launch read is stale: it credits a *"partner-led
launch (Pfizer)"*, but the corpus shows Pfizer **out-licensed** the asset.

**After (panel-sharpened), grounded to corpus:**
1. *Threat is smaller than the "first PROTAC" headline implies* — Pfizer **out-licensed rather than
   commercialized**; **Rigel** (far smaller) launches ~**Aug/Sep 2026** → lower near-term threat to ORSERDU
   than a Pfizer-led launch. `[newsid=567 · newsid=725]`
2. *Efficacy doesn't differentiate; execution and sequencing will* — **mPFS 5.0 vs 2.1 mo (HR 0.57)**,
   comparable to EMERALD/INLURIYO; with **three ESR1m 2L agents** approved, share turns on tolerability +
   reach — press ORSERDU's first-mover base. `[ASCO 2025 · VEPPANU FDA]`
3. *The bigger risk sits upstream, not in VEPPANU* — **SERENA-6 (camizestrant)** pushes ctDNA-guided ESR1m
   detection into **1L**, shrinking the 2L ESR1m pool all three SERDs compete for. `[SERENA-6 AZ]`
4. *Direct read-through (ORSERDU)* — VEPPANU confirms the ESR1m-restricted, biomarker-gated playbook ORSERDU
   pioneered; the **Guardant360 CDx** widens ESR1 testing ORSERDU also benefits from — defend 2L share on
   tolerability/sequencing, don't treat VEPPANU as a data threat. `[Guardant360 CDx]`

**Forward View — what to watch:**
- **Aug/Sep 2026** — VEPPANU launch via **Rigel**; watch launch execution & payer access (footprint ≪ Pfizer). `[newsid=725]`
- **SERENA-6 / camizestrant** — 1L emergent-ESR1m switch; key threat to the 2L ESR1m niche. `[AZ SERENA-6]`
- **Field crowding** — ORSERDU + **INLURIYO** (approved 2025) + VEPPANU; sequencing skepticism (Tarantino
  poll: **17.6%** favor sequential SERDs) caps multi-SERD share. `[INLURIYO FDA · Tarantino]`

Every figure and claim above is drawn from the closed corpus — nothing invented.
