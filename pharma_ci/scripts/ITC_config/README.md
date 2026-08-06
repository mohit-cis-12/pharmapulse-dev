# ITC Monitoring Pack — Schizophrenia (SCZ)

Durable config for **Schizophrenia (ITC)**. Nothing here is hard-coded in app code —
files are loaded into the DB by idempotent scripts.

## Indication
- **Key:** `SCZ`
- **Label:** `Schizophrenia (ITC)`
- **Oncology:** No (do not add to `oncology_feed_keys`)

## Files

| File | What | Loaded by |
|------|------|-----------|
| `scz_assets.json` (or `assets.json`) | assets + google/pubmed/ct strings | `load_keyword_rules_from_assets.py`, `load_query_sources_from_assets.py`, `load_entity_aliases_from_assets.py` |
| `scz_keyword_terms.txt` | content vocabulary | `set_feed_keyword_terms.py` |
| `itc_monitoring_sources.csv` | listing URLs | `import_sources_csv.py` |
| `itc_key_competitors.csv` | reference only | — (do not load) |

## Apply (SCZ must already be registered + enabled)

Run **inside the API container** (or with `cd pharma_ci` and the app venv), paths relative to `pharma_ci/`:

```bash
python scripts/set_feed_keyword_terms.py SCZ scripts/itc_config/scz_keyword_terms.txt

python scripts/load_keyword_rules_from_assets.py SCZ scripts/itc_config/scz_assets.json --synthesize-missing

python scripts/load_entity_aliases_from_assets.py scripts/itc_config/scz_assets.json

python scripts/load_query_sources_from_assets.py SCZ scripts/itc_config/scz_assets.json

python scripts/import_sources_csv.py scripts/itc_config/itc_monitoring_sources.csv