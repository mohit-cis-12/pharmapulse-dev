# Stemline CI — closed-corpus background library

Per-company, per-asset background compiled from the Stemline **monitoring universe** (Asset list)
and the firm's **alert archive** (News Flash, Earnings, Investor, Social, Medium Priority).
Every dated item links its **published source**. The alert skills read this to weave prior context
(Background / deeper CIS Summary & Details) when a new item mentions a tracked drug or company.

- `_index.md` — company → (# assets, # alerts on record)
- `_assets.json` — the master asset universe (197 assets: molecule, company, MoA, modality, phase, biomarker, notes)
- `companies/<Company>.md` — asset profiles + every alert on record with source links

**Closed-corpus rule:** use ONLY this library or the pasted release; never web-source; flag gaps `[[NEEDS SOURCE]]`.
_First pass: sourced from the alert PDFs' text + hyperlinks. The 133 monthly CI decks can be layered in as a deeper second pass._

---
**Second-pass enrichment (2026-07):** each `companies/*.md` now carries an appended
`## Second-pass harvest` section with dated news from the monthly trackers and additional
harvested source links (deduped vs. existing). Consolidated master reference: `../Stemline CI Master/`.
