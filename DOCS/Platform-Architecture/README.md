# PharmaPulse CI — Platform Architecture Handbook

*A plain-English guide to how the whole platform fits together — As of 2026-06-18.*

## Who this is for / how to read it

This handbook is for the founder and the technical team who need one trustworthy map of how PharmaPulse CI actually works, written so a non-engineer can follow the story and an engineer can find the code. Start with the [Executive Overview](00-executive-overview.md) for the big picture, then read the numbered chapters in order — each one is self-contained and tells you both *what* a subsystem does and *where* it lives in the codebase. If you just have a single question, jump straight to the [Quick links by question](#quick-links-by-question) table below.

## Recommended reading order

0. [00 — Executive Overview](00-executive-overview.md) — What the product is, who it's for, and the big picture in one sitting.
1. [01 — System Architecture & Runtime Topology](01-system-architecture.md) — The nine Docker services, how a browser click and a background job each travel through the system, and the one-time init chain.
2. [02 — Data Ingestion & Scraping Engine](02-data-ingestion-and-scraping.md) — How raw news, trials, and filings are pulled off the web via feeds, Google News, a ~1,000-source stealth crawl, and official APIs.
3. [03 — Feed, Filtering, Relevance & the News Reader](03-feed-filtering-dedup-and-news.md) — The five-stage funnel from raw article to the analyst's news screen: keyword gate, LLM relevance, dedup, feed read, and UI.
4. [04 — The AI / LLM Layer](04-ai-llm-layer.md) — The three model "profiles" (collation, alert, scrape), five swappable providers, RAG grounding, and cost metering.
5. [05 — Intelligence: Catalysts, Events, Signals, Forecasting & Graph](05-intelligence-catalysts-signals-forecasting.md) — The "so what?" brain: dated catalysts, the signals feed, the knowledge graph, and what's modeled vs. LLM-estimated in forecasting.
6. [06 — Clinical Trials, Change Tracking & Investigators](06-clinical-trials-and-investigators.md) — Trial ingestion from CT.gov/CTIS/ICTRP, snapshot-and-diff change detection, KOL profiles, and the PQL screening engine.
7. [07 — Disease Ontology, Indications & the Onboarding Engine](07-ontology-indications-and-onboarding.md) — How tracked diseases are stored, bound to MONDO, and onboarded end-to-end through the 4-step admin wizard.
8. [08 — Alerts, Morning Brief & Delivery (Email/Slack)](08-alerts-briefs-and-delivery.md) — How scored intelligence reaches a human: the review queue, email/Slack delivery, and the Morning Brief.
9. [09 — The Data Model (Database Tables & Relationships)](09-data-model.md) — A guided tour of the ~80-table PostgreSQL schema, the hottest data path, and the TimescaleDB/migration quirks.
10. [10 — Authentication, Multi-Tenancy & Permissions (RBAC)](10-auth-tenancy-and-permissions.md) — Login, JWT sessions, roles and permission keys, the Scope Gateway, and the (dormant) multi-tenancy model.
11. [11 — Workflows, Skills, Chat/Agent & Entities](11-workflows-skills-chat-and-entities.md) — Recurring digests, branded .docx Skills, the citation-grounded Chat/RAG assistant, and the entity knowledge base.
12. [12 — Deployment, Environments & Day-to-Day Operations](12-deployment-environments-and-operations.md) — The two Docker stacks (Production + Staging), the Cloudflare Tunnel, the promote flow, and the operational hardening.
13. [13 — Glossary & Cheatsheet](13-glossary-and-cheatsheet.md) — Quick definitions of the platform's terms and a one-page operator cheatsheet.

## Quick links by question

| If you're wondering… | Read this chapter |
| --- | --- |
| How does scraping work? | [02 — Data Ingestion & Scraping Engine](02-data-ingestion-and-scraping.md) |
| How does an article get filtered before I see it? | [03 — Feed, Filtering, Relevance & the News Reader](03-feed-filtering-dedup-and-news.md) |
| Where does our data live? | [09 — The Data Model](09-data-model.md) |
| How do we deploy a change? | [12 — Deployment, Environments & Operations](12-deployment-environments-and-operations.md) |
| Who can see what? | [10 — Authentication, Multi-Tenancy & Permissions](10-auth-tenancy-and-permissions.md) |
| How do alerts go out? | [08 — Alerts, Morning Brief & Delivery](08-alerts-briefs-and-delivery.md) |
| How do we add a new disease? | [07 — Disease Ontology, Indications & the Onboarding Engine](07-ontology-indications-and-onboarding.md) |
| Which AI model do we use, and what does it cost? | [04 — The AI / LLM Layer](04-ai-llm-layer.md) |
| How do we know a trial changed? | [06 — Clinical Trials, Change Tracking & Investigators](06-clinical-trials-and-investigators.md) |
| Where do forecasts and catalysts come from? | [05 — Intelligence: Catalysts, Signals & Forecasting](05-intelligence-catalysts-signals-forecasting.md) |
| What are the moving parts running on the machine? | [01 — System Architecture & Runtime Topology](01-system-architecture.md) |
| What's a Skill / Workflow / the Chat assistant? | [11 — Workflows, Skills, Chat/Agent & Entities](11-workflows-skills-chat-and-entities.md) |
| What does this term mean? | [13 — Glossary & Cheatsheet](13-glossary-and-cheatsheet.md) |

## Conventions

- **File links** in this handbook are relative to the repo root (or to this folder for sibling chapters), so they work straight from a Git clone.
- **"As of 2026-06-18"** — this handbook describes the platform at that date; treat anything newer than the chapter as potentially changed.
- **Built by reading the code** — every chapter was written by reading the actual source, migrations, and configs, and each one is honest about what is fully wired up versus what exists but is dormant.
