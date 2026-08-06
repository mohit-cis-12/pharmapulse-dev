# ES_SCLC (Molecular Partners / ES-SCLC) Configuration Pack

This directory contains the seed configuration files for the **Extensive-Stage Small Cell Lung Cancer (`ES_SCLC`)** indication feed.

---

## Pack Contents

*   **`mp_keyword_terms.txt`**  
    Disease, subtype, setting, and biomarker vocabulary used by `app.materiality.content_indications` to classify articles into the `ES_SCLC` feed.
*   **`assets.json`**  
    The competitive asset landscape (drugs, aliases, company affiliations, Google/PubMed boolean strings, biomarkers, and corporate links).
*   **`mp_monitoring_sources.csv`**  
    Curated web monitoring targets, RSS feeds, and corporate press release pages assigned to `feed_key=ES_SCLC` with trust scores and crawl batch settings.

---

## Post-Deploy Staging Execution Commands

> **⚠️ DO NOT RUN YET.** Execute these CLI loader commands on the Staging environment **only after** deploying the code changes (`config.py`, `seed_therapy_areas.py`, and frontend builds).

### **1. Seed/Update the Indication Key**
```bash
python scripts/seed_therapy_areas.py
python scripts/register_indication.py ES_SCLC "ES-SCLC (Extensive-Stage Small Cell Lung Cancer)" --tier standard