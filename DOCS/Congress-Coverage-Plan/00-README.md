# Congress Coverage - Plan & Build Docs

Planning artifacts for adding pharma medical-congress coverage to PharmaPulse CI.
Nothing here is built into the product yet - this is the plan, for review and approval.

## Read in this order
1. **01-client-one-pager.md** - non-technical answer to "will it cover congress?" (forwardable to the client).
2. **06-authoritative-corrected-spec-v6.md** - START HERE for the technical plan. This is the current
   source of truth; it corrects the data-sourcing, join-key, and embargo sections of the earlier docs.
3. **05-stress-test-corrections-v5.md** - what the adversarial review changed and why.
4. **04-tickets.md** - the developer ticket checklist (Phase 1 + Phase 2), with the caveat that the
   join-key/embargo tickets must follow the v6 corrections (nct_id primary key, centralized embargo gate).

## Background / full detail
- **02-architecture-plan-v1.md** - the original 9-section architecture plan.
- **03-build-appendix-v2.md** - the first code-level build appendix (data model, extraction, diff/grading,
  Phase-1 spec, tests, rollout). NOTE: its data-sourcing, join-key (abstract_number) and embargo sections
  are SUPERSEDED by v6.
- **07-caveats-resolved.md** - grounding caveats that were verified/closed.
- **congresses.yaml.proposed** - the proposed congress calendar + UTC embargo timestamps (seed data).

## appendix/
- connector-spec.md, readside-spec.md, frontend-spec.md - Phase-2 code specs (read alongside v6's
  corrections - the connector/read-side must key on nct_id, not abstract_number).
- embargo-utc-conversion-notes.md - the DST-correct local->UTC embargo conversions.
- stress-test-verify.json / stress-test-redteam.json - raw findings from the adversarial review.

## Key corrections from the stress-test (must be applied before/while building)
1. **Data backbone tiers by society.** Crossref carries full abstract bodies for ASH/Blood, AACR/Cancer
   Research (so SABCS is very likely Tier 1), and partially EHA/HemaSphere - but is TITLE-ONLY for
   ESMO/Annals, EASL/J Hepatology, AASLD/Hepatology, and mixed for ASCO/JCO. Structured extraction works
   for the Tier-1 set; Tier-2 structured facts come from sponsor PR + trade, or at embargo lift.
2. **Join key = nct_id (not meeting_code+abstract_number).** Mirror the trial-change read-time NCT
   extraction; abstract_number is stored provenance only.
3. **Embargo gate must be article-layer + centralized** (one embargo_hidden()/redact_for_embargo() wired
   into feed rows, article detail, dedup cluster, and fetch-fulltext), not just on the sidecar.
4. **Effort re-priced:** Phase 1 ~2-3 weeks; full structured vertical ~3.5-5 months.

## Status
Awaiting approval on: structured pilot scope (SABCS + ASH/EHA Tier 1), phasing (Phase 1 first),
the corrected effort estimate, and the carry-over items (calendar owner, embargo default, X/KOL, MNPI ToS).
No code has been written into the repo.
