# BC_HRP sheet findings — analyst decisions required

**Status: FINDINGS ONLY. `assets.json` is untouched and stays the analyst's to edit.**
Every number below was measured against the live file and the live matcher, not estimated.

> **Correction to the first version of this file.** It claimed Tamoxifen was *absent* from the
> sheet. It is not — it is present and BROKEN, which is a different and more important problem.
> The gap was inferred from an article being refused, without opening the entry. The corrected
> finding is below.

---

## The headline: 45 rows cannot match anything

This matters far more since admission-by-keyword went on for BC_HRP. Before it, a broken row cost
a *band*. Now it costs the *story* — the article never enters the feed at all.

| | count |
|---|---|
| entries in `assets.json` | 333 |
| carrying `priority: "Unspecified"` → loader silently makes them **medium** | **58** |
| …of those, also with an **empty `google_string`** → no synonyms at all, just the bare name | **49** |
| …of those, also carrying a **COMPANY**, so the row is a two-term AND with zero aliases | **45** |

A row in that last state needs **both exact strings present in the same article**, with no
alternative spelling for either. For a generic drug whose coverage rarely names a manufacturer,
that is close to unmatchable.

### The worked example

```
asset         : Tamoxifen
company       : Astrazeneca
priority      : Unspecified          → silently becomes medium
google_string : (empty)              → 0 OR-groups, so no Nolvadex / Soltamox / Tamoxifen citrate
```

Staging refused *"Adjuvant tamoxifen shows sustained benefit in ER-positive early breast cancer"*
— not because tamoxifen is untracked, but because **the row demands "AstraZeneca" appear in a
story about a fifty-year-old generic.** Same failure shape as the Capivasertib CT.gov listing
refused for not naming AstraZeneca.

### A second, compounding defect: the company name is misspelled 4 times

| spelling | count | matches? |
|---|---|---|
| `AstraZeneca` | 8 | yes |
| `Astrazeneca` | 10 | yes — matching is case-insensitive |
| **`Astrazenca`** | **4** | **NO — missing the `e`** |

Four rows require a company string that does not exist. Note this was nearly missed by an
automated check that assumed a misspelling would be *rare*: it is used four times. **Frequency
does not make a spelling correct.**

---

## Why this is not fixed here

Correcting `Astrazenca` → `AstraZeneca` makes those 4 rows *matchable*, but they would then match
on `Anastrozole AND AstraZeneca` — and anastrozole is a generic that most coverage never
attributes. That converts "never matches" into "matches almost never" and calls it fixed.

**The real question is whether these rows should carry a company at all**, and that is a judgement
about the competitive landscape, not a typo fix. A wrong guess here is invisible: the row still
looks correct in the UI and still matches nothing.

## The fix, per row — analyst decisions

1. **Drop the COMPANY where the drug is generic.** Tamoxifen, Anastrozole, Capecitabine,
   Exemestane, Letrozole. The molecule name is specific enough alone; requiring a manufacturer
   re-creates the exact AND failure. *(Highest impact.)*
2. **Fix `Astrazenca` → `AstraZeneca`** on its 4 rows. *(Mechanical, safe.)*
3. **Add synonyms to the 49 empty `google_string` entries** — `Nolvadex`, `Arimidex`, `Xeloda`,
   `Femara`, `Aromasin` are all currently invisible.
4. **Set a real priority on the 58.** Blank is not neutral; it becomes medium, and the band
   selects which column of the alert matrix is read.

Sanity checks after editing: every term ≥4 characters (shorter is silently skipped); no asset at
two priorities; then run `python scripts/lint_keyword_workbook.py scripts/bc_config/assets.json`.

---

## Separately: one genuine absence

**Invasive lobular carcinoma** has no keyword rule. This one really is missing, and it is a
different mechanism from everything above — it is an INDICATION, and `assets.json` only produces
*asset* rules (`load_keyword_rules_from_assets` builds `terms = {"asset": …}`).

Adding it needs the single-indication-rule path. `scripts/load_kras_moa_rule.py` is the working
template, and its docstring explains why the `indication` column is the right home: `asset` terms
are filtered by `_is_asset_like`, which would delete plain-language phrases.

Suggested terms, verified against the refused article
*"Invasive Lobular Carcinoma: Diagnosis, Trials and What's Changing"*:

```
indication: invasive lobular carcinoma; invasive lobular; lobular carcinoma; lobular breast cancer
priority  : medium        (suggestion only)
```

ILC is roughly 10–15% of breast cancer and around 70% of it is HR+/HER2−, so it is
disproportionately the endocrine-driven population the seven focus mechanisms target. The scope
gate and the disease vocabulary were both taught about lobular on 2026-08-13 — but neither is a
keyword *rule*, so under admission a lobular article naming no tracked drug still has nothing to
claim it.
