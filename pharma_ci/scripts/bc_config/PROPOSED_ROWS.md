# Proposed BC_HRP keyword rows — awaiting analyst decision

**Status: PROPOSAL. Nothing here is loaded, and `assets.json` has not been modified.**
The analyst's asset/company/priority sheet is authoritative and is edited only by the analyst.
This file exists so the findings are not lost in a chat log.

## Why these two

With admission-by-keyword enforced on BC_HRP (a full-text article enters the feed only if one of
the analyst's keyword rows matches it), a gap in the sheet stops costing a *band* and starts
costing the *story*. A manual read of the articles the rule excluded on staging found two that
look like real in-scope news refused for no reason other than that no row claims them.

Each proposal below was checked against the exact article that was refused: the row matches it.

---

### 1 · Tamoxifen

| Column | Value |
|---|---|
| ASSET | `Tamoxifen;Nolvadex;Soltamox;Tamoxifen citrate` |
| PRIORITY | `low` *(suggested)* |

Refused article: *"Adjuvant tamoxifen shows sustained benefit in ER-positive early breast cancer"*

Tamoxifen is not in the sheet at all. It is the oldest endocrine therapy in HR+ disease and still
the comparator arm in a great many trials, so it turns up constantly in exactly the population the
feed is scoped to. **`low` is a guess** — it is long-established standard of care rather than a
competitive threat, which is the argument for low; the counter-argument is that comparator-arm
readouts are how competitors frame their own data. Analyst's call.

---

### 2 · Invasive lobular carcinoma

| Column | Value |
|---|---|
| INDICATION | `invasive lobular carcinoma;invasive lobular;lobular carcinoma;lobular breast cancer` |
| PRIORITY | `medium` *(suggested)* |

Refused article: *"Invasive Lobular Carcinoma: Diagnosis, Trials and What's Changing"*

This is an INDICATION row, not an asset row — it describes a population. The scope gate was already
taught that lobular is in scope (`app/feed_scope.py`, 2026-08-13), and the disease vocabulary was
given histology terms, but neither of those is a keyword *rule*, so under admission-by-keyword a
lobular article that names no tracked drug still has nothing to claim it.

ILC is roughly 10–15% of breast cancer and around 70% of it is HR+/HER2−, which makes it
disproportionately the endocrine-driven population the seven focus mechanisms target.

---

## Notes before adding either

* Both were verified with `match_entry_to_rules` against the refused article text — they match.
* Every term is ≥4 characters, so none is silently skipped by the matcher.
* Neither duplicates an asset already in `assets.json` (checked).
* An INDICATION-only row is deliberately broad. That is appropriate as a safety net, but it will
  admit more than an asset row does — worth watching the volume for a week after adding.
* Run `scripts/lint_keyword_workbook.py` on the sheet after editing, as with any change.

## Still open, separately

The linter also found **58 of 333 entries in `bc_config/assets.json` carrying
`priority: "Unspecified"`**, which the loader silently turns into `medium` — among them
Anastrozole, Capecitabine, Dasatinib, Amcenestrant and Entinostat. That is 17% of the watchlist
carrying a band nobody chose, and it matters more now that the band selects which column of the
alert matrix is consulted. Those are data decisions for the analyst, not code.
