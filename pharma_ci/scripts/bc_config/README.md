# BC_HRP durable config (`bc_config/`)

Durable, re-onboard-safe configuration for the **Breast Cancer- HR+/HER2- (`BC_HRP`)**
feed. Nothing here is hard-coded in app code — every file is loaded into the DB / FreshRSS
by an idempotent script, so a DB rebuild + re-onboard reproduces the feed from these files.

| File | What it is | Loaded by |
|------|------------|-----------|
| `assets.json` | ~800 drug assets (google/pubmed/ct strings, MoA, phase, company) | `load_keyword_rules_from_assets.py`, `load_query_sources_from_assets.py`, `load_competition_groups_from_assets.py`, `load_entity_aliases_from_assets.py` |
| `bc_keyword_terms.txt` | disease/biomarker content vocabulary | `set_feed_keyword_terms.py` |
| `bc_monitoring_sources.csv` | **679 monitored sources** parsed from the analyst's evolving bookmark export (648 company/investor/regulator/news listing pages + 30 PubMed query sources + 1 CT.gov query source). PubMed/CT.gov URLs are auto-routed to the official-API connectors by host. Re-diffed against the 2026-07-06 bookmark export (933 links; 644 already covered, 6 genuinely new — see `bc_monitoring_sources_add.report.md` in the working notes for the full breakdown). | `import_sources_csv.py` |
| `bc_monitoring_google_strings.csv` | the 50 Google-Alert boolean monitors from the same bookmarks, **preserved for reference**. Not auto-loaded: 47/50 are already covered by `assets.json` → the live `keyword_rules`, and all 50 are also delivered as RSS via the FreshRSS OPML below. Loading them as new rules would duplicate coverage and lengthen the BC Google sweep (503-block risk). | — (reference only) |

FreshRSS feed list lives at `../../config/breast_cancer_feeds.opml` (451 RSS feeds — Google
Alerts, rssgenerator-converted investor feeds, PubMed/CT.gov RSS, direct IR/newswire feeds).

Social/video bookmarks (Twitter/X, Facebook, LinkedIn, YouTube, iSPOT TV — 175 links) are
**not** loaded: the crawler cannot meaningfully fetch them.

## Apply (BC_HRP must already be a registered, enabled therapy area)

```sh
# 1) listing + query sources -> sources table (idempotent on URL; scopes to BC_HRP)
python scripts/import_sources_csv.py scripts/bc_config/bc_monitoring_sources.csv

# 2) RSS feeds -> FreshRSS (idempotent; FreshRSS skips already-subscribed xmlUrls)
#    (run inside the freshrss container; --user is the FreshRSS account, default `pharmapulse`)
./cli/import-for-user.php --user pharmapulse --filename /path/to/breast_cancer_feeds.opml
```

Both are idempotent and additive, so they are safe to add to the BC_HRP onboarding chain.
