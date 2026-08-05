# KRAS durable config (`kras_config/`)

Re-onboard-safe configuration for the **KRAS** programme. Nothing here is hard-coded in
app code — every file is loaded into the DB by an idempotent script, so a DB rebuild plus
a re-onboard reproduces the four feeds from these files.

## The four feeds

| Key | Role |
|---|---|
| `KRAS` | Parent. Owns **all** discovery — sources, asset monitors, the MoA sweep. Visible to the client as "KRAS — All". No `ct_gov_query` of its own. |
| `KRAS_PDAC` / `KRAS_NSCLC` / `KRAS_CRC` | Tumour views. Own only their `keyword_terms` and their own `ct_gov_query`. They take membership by **content routing**, not by having their own sources. |

Sources and assets are shared and load once, against the parent. Only the tumour
vocabulary differs per child. Three of the four routing cases then fall out of the
existing union-scan in `materiality.content_indications` with no code: a named tumour hits
its child and the parent independently, a basket trial hits all three because each child
lists the "solid tumor" phrases itself, and an unscoped tumour (gastric, appendiceal) hits
only the parent. The fourth case — an item naming no tumour at all, such as a financing or
licensing story — is handled by `app/feed_broadcast.py`.

## Files

| File | What it is | Loaded by |
|---|---|---|
| `assets.json` | 357 generated records: one RAS-guarded monitor per distinct company (emitted **first**), then one per named asset. Each carries a Google and a PubMed string. | `load_keyword_rules_from_assets.py`, `load_query_sources_from_assets.py`, `load_competition_groups_from_assets.py`, `load_entity_aliases_from_assets.py` |
| `g12c_assets_manual.json` | 10 hand-authored G12C assets, absent from the client's sheet. Every row is grounded in the Q1'26 deck; provenance is stamped on each. | input to `build_kras_assets.py` |
| `kras_sources.csv` | 377 listing sources parsed from the client's bookmark export. | `import_sources_csv.py` |
| `kras_regulator_reuse.csv` | The 58 BC_HRP regulator sources re-scoped to `KRAS`. Adds a `source_feeds` link **without** duplicating a `Source` row, because the loader is idempotent on URL. | `import_sources_csv.py` |
| `kras_keyword_terms.txt` | Parent vocabulary: MoA, biomarker, codons, and the tracked-asset names and codes. | `set_feed_keyword_terms.py` |
| `kras_{pdac,nsclc,crc}_keyword_terms.txt` | Tumour identity only, plus a shared basket-trial block that is intentionally identical across all three. | `set_feed_keyword_terms.py` |
| `kras_trial_acronyms.csv` | 24 trial names → 72 match terms. | `set_trial_acronyms.py` |
| `kras_nct_watchlist.txt` | 142 curated NCT ids to watch by identity. | `backfill_kras_nct_watchlist.py` |

Regenerate the first, third and last of those from the client hand-off with
`scripts/build_kras_assets.py` (see its docstring). It is a pure transform — no DB — so its
output is reviewable in a diff before anything is loaded.

## Apply

Register the four keys first (parent **before** children — `parent_key` is a DB-enforced
self-FK), then run this in order.

```sh
# 0) registry rows
python scripts/register_indication.py KRAS "KRAS — All" --tier standard
python scripts/register_indication.py KRAS_PDAC "KRAS — Pancreatic (PDAC)" --parent KRAS \
    --ct-gov-query '"pancreatic ductal adenocarcinoma" OR "pancreatic adenocarcinoma" OR PDAC OR "pancreatic cancer"'
python scripts/register_indication.py KRAS_NSCLC "KRAS — NSCLC" --parent KRAS \
    --ct-gov-query '"non-small cell lung cancer" OR "non-small-cell lung cancer" OR NSCLC'
python scripts/register_indication.py KRAS_CRC "KRAS — Colorectal (CRC)" --parent KRAS \
    --ct-gov-query '"colorectal cancer" OR "colorectal carcinoma" OR CRC OR colorectal'

# 1) sources — parent-scoped; both are idempotent on URL
python scripts/import_sources_csv.py scripts/kras_config/kras_sources.csv
python scripts/import_sources_csv.py scripts/kras_config/kras_regulator_reuse.csv

# 2) classification vocabulary — OVERWRITES, so one call per key
python scripts/set_feed_keyword_terms.py KRAS       scripts/kras_config/kras_keyword_terms.txt
python scripts/set_feed_keyword_terms.py KRAS_PDAC  scripts/kras_config/kras_pdac_keyword_terms.txt
python scripts/set_feed_keyword_terms.py KRAS_NSCLC scripts/kras_config/kras_nsclc_keyword_terms.txt
python scripts/set_feed_keyword_terms.py KRAS_CRC   scripts/kras_config/kras_crc_keyword_terms.txt
# --ontology-label is optional; verify the exact ontology_terms.canonical_label exists
# before passing it, and omit it rather than bind to a near-miss.

# 3) discovery — everything routes to the PARENT
python scripts/load_kras_moa_rule.py                     # position 0: the mechanism sweep
python scripts/load_keyword_rules_from_assets.py KRAS scripts/kras_config/assets.json
python scripts/load_query_sources_from_assets.py KRAS scripts/kras_config/assets.json --no-ctgov
python scripts/set_trial_acronyms.py KRAS scripts/kras_config/kras_trial_acronyms.csv --priority high

# 4) competition groups + global entity aliases
python scripts/load_competition_groups_from_assets.py KRAS scripts/kras_config/assets.json
python scripts/load_entity_aliases_from_assets.py scripts/kras_config/assets.json

# 5) CT.gov landscape for the three children (the parent has no query by design)
curl -s -X POST $HOST/therapy-areas/KRAS_PDAC/resync  -H "Authorization: Bearer $TOKEN"
curl -s -X POST $HOST/therapy-areas/KRAS_NSCLC/resync -H "Authorization: Bearer $TOKEN"
curl -s -X POST $HOST/therapy-areas/KRAS_CRC/resync   -H "Authorization: Bearer $TOKEN"

# 6) REQUIRED — propagate landscape trials into trial_indications.
#    The landscape API, entitlements and the scope gateway all read trial_indications, NOT
#    landscape_trials.indication. Only the WIZARD's activate flow enqueues this propagation
#    (workers/onboarding_tasks.py); register_indication.py does not. Skip this and all four
#    feeds show ZERO trials even after a successful sync. Idempotent (ON CONFLICT DO NOTHING).
python -c "from app.database import SessionLocal; from app.backfill import backfill_trial_indications; \
db=SessionLocal(); print(backfill_trial_indications(db, requested_by='onboard:KRAS'))"

# 7) curated trial watchlist — direct per-NCT history fetch, independent of any query
python scripts/backfill_kras_nct_watchlist.py
```

`load_keyword_rules_from_assets.py` is idempotent on a slug derived from each record's
`asset` field, and **skips** an existing slug rather than updating it. Re-running after an
edit to `build_kras_assets.py` therefore will not refresh already-loaded rules — bump the
slug or delete the rows first.

Use `--group-by none` (the default) on the rule loader, not `--group-by moa`: that
heuristic matches on BC-specific MoA substrings (`cdk`, `serd`, `pi3k`…) and would put
every KRAS rule in group 4, implying a grouping that is not real. Step 4 assigns the real
groups by company anyway.

## Notes

- **Sweep length.** The Google sweep is serial and paced, so its runtime scales with rule
  count. `fetch_feed` carries an explicit Celery annotation sized for this pack; without it
  the sweep inherits a 55-minute ceiling and the tail is silently never fetched. Company
  guards are emitted first in `assets.json` for the same reason — a truncated sweep should
  lose redundant asset queries, not the only monitor an undisclosed-name asset has.
- **Bare `RAS` is never used as a term** anywhere in this pack. In cardiology and nephrology
  RAS is the renin-angiotensin system and "RAS inhibitor" means an ACE inhibitor or ARB.
  Bare `KRAS` appears only in the MoA rule, which writes to the `indication` column — in an
  `asset` column the loader's `_is_asset_like` would silently delete it from the compiled
  query as well as from routing.
- **No scope gates.** v1 ships ungated on purpose: the client's inclusion criteria
  (Approved/Pivotal/Ph3, metastatic-only, MSS/MSI-low) are **not** drop filters, and there
  is no labelled corpus yet to calibrate one against. Building a gate is a later phase.
- **The LLM relevance gate stays ON** (its default). It drops ticker and earnings-recap
  noise while keeping licensing, M&A, pipeline, regulatory and trial news — which is the
  intended line. Dropped items are kept as `filtered_out`, so what it rejected for KRAS can
  be sampled and reviewed before anyone tunes it.
