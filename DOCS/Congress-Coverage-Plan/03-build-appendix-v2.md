# BUILD-READY APPENDIX (v2) — Congress-Coverage Plan

**Platform:** PharmaPulse CI · **Author:** Lead Architect · **Date:** 2026-06-30 · **Status:** Build-ready appendix to the approved-in-principle v1 plan (`scratchpad/congress-plan.md`)

This appendix does **not** restate v1 (the "what/why/phasing/effort" is approved). It supplies the concrete, implementable specs: resolved data sources, the legal redlines, the final data model + migration, the extraction schema/prompt, the diff/grading rules, the embargo gate, the file-by-file Phase-1 edits, and the test/rollout plan. Every code idiom is mirrored from the shipped CT.gov trial-change vertical; anchors below are re-verified against real source (`trial_change.py:30-88`, `materiality.py:18-86`).

---

## A. Data Sourcing — Resolved

### A.1 The resolved per-vendor reality

Live tech-stack fingerprinting resolved exactly which platform each congress runs on and whether it is ingestable. The decisive finding: **none of the society planners/abstract-DBs is anonymously machine-readable**, and all are ToS-hostile (§B). The one reliable, durable, low-risk machine surface common to all 11 societies is the **journal supplement, reachable via the Crossref REST API + PubMed/EuropePMC** — clean DOIs, authors, affiliations, abstract bodies, no login.

| Vendor (platform) | Congresses on it | Machine-readable? | Verdict |
|---|---|---|---|
| **CadmiumCD / CTI — AbstractsOnline (OASIS)** | AACR, AHA, ADA, **SABCS** (AACR-run) | SPA pulls `load.abstractsonline.com` JSON but returns **503** to un-refererred/un-logged probes; legacy `viewAbstractPrintFriendly.asp` GUID pages public for **past** meetings only. Documented REST API exists but **contract-gated** (`integrationservices@gocadmium.com`, ~1 call/s). | Supplement-first; planner only for past meetings or under contract |
| **Confex (meetingapp.cgi / meetingapi.cgi)** | **ASH**, EHA | `meetingapi.cgi?action=sitemap` + `/Session/{N}` + `/Paper/{N}` server-rendered HTML, parseable; but live app now redirects to `ssoportal.cgi` (login) and `robots.txt` disallows `/data/`,`/output/`,gateways. | Supplement-first (Blood); sitemap crawl secondary, respecting robots |
| **ASCO custom (Meeting Library / Flutter program)** | **ASCO** | `meetings.asco.org` is a **Flutter app** (no HTML; internal obfuscated API). asco.org **403-blocks bots** at the edge. | Supplement-only (JCO via DOI); never scrape the app |
| **ESMO — AEM + Conference Compass app** | **ESMO** (+ Breast/GI/IO) | esmo.org is server-rendered AEM HTML for program structure; app is closed. | Supplement-first (Annals of Oncology); AEM HTML for session skeleton |
| **MultiLearning (MLMS) / m-anage / Conference2Web** | **SABCS** e-library, **EHA** library + EHA2026 platform | Vue/React SPAs calling closed internal JSON; login/registrant-gated. | Supplement-only (HemaSphere for EHA) |
| **Planion** | **AASLD** (submission confirmed; live planner vendor unconfirmed) | Closed; token-link itinerary JSON only. | Supplement-only (Hepatology); treat Planion as submission infra |
| **Oxford Abstracts** | EU/UK societies; **EASL unconfirmed** | **Documented GraphQL API** — but per-event, admin-enabled, token-required (organizer cooperation only). | Use only with organizer credentials; else supplement (J Hepatology) |

### A.2 Concrete ingestion recommendation (the ranked, build-order plan)

1. **Backbone — Crossref/PubMed supplement harvester (build first; covers all 11 societies).** Poll `api.crossref.org` filtered by the supplement **ISSN + published year + container-title/supplement**, plus PubMed/EuropePMC, for stable DOIs, authors, affiliations, and abstract text — no login, lowest legal risk. This is the **license-clean source of the structured facts** (§B). Reuse `pharma_ci/crawler/pubmed.py`.
2. **Session structure overlay — per-vendor program scraper, only where scrape-friendly and ToS-permissible.** Confex `action=sitemap` → `/Session`/`/Paper` (ASH), ESMO AEM HTML (program skeleton). **Do NOT** scrape ASCO (Flutter+403), MultiLearning/m-anage (closed SPA), or current-meeting AbstractsOnline (503/login).
3. **Real APIs only with rights** — Oxford Abstracts GraphQL (organizer token), Cadmium REST (contract). Pursue only if a society/vendor data agreement is funded.
4. **Operational join keys** — key off **DOI** (Crossref) as primary; dedupe abstract↔presentation by **title+authors**; track **per-congress release/embargo dates**, not meeting dates (titles release weeks before bodies).

> Net: the Phase-1/2 ingestion path is **society press feeds + sponsor newswire + ClinicalTrials.gov v2 + the Crossref/PubMed supplement** — not planner scraping. Planner XHR is a best-effort skeleton overlay, never the franchise dependency.

### A.3 Per-congress dossiers (starter set)

| Congress | Feed | Planner vendor | Abstract DB + access | Press / RSS | Embargo policy (per-abstract-type) | Journal supplement (ISSN / DOI prefix) | 2026 dates | 2027 dates |
|---|---|---|---|---|---|---|---|---|
| **SABCS** (AACR-run) | BC_HRP | AbstractsOnline (Cadmium/CTI), unbranded | sabcs.org proceedings; **open**: titles ~Oct 30, full text ~Nov 23, 2026 | sabcs.org/media/, AACR newsroom + `/blog/tag/sabcs/`; **no public RSS** | Beyond-abstract embargoed to **session start**; titles ~Oct 30, full text ~Nov 23; press via Julia Gunther (AACR) | **Clinical Cancer Research** (online-only suppl) — 1078-0432 / 1557-3265; **10.1158** | **Dec 8–11, 2026**, San Antonio (abstr Jul 13; LB Sep 30) | ~Dec 7–11, 2027 (unconfirmed) |
| **ESMO Congress** | BC_HRP | ESMO programme + Conference Compass app; abstract mgmt **Oxford Abstracts** (indicated) | esmo.org/OncologyPRO; **login/open mixed**; Annals of Oncology suppl on ScienceDirect | esmo.org/newsroom + /press-releases; **Daily Reporter**; **RSS in footer** | **Two-tier**: data in abstract → its publication-schedule date; data **beyond** abstract → **session start**; qualitative-only PR pre-presentation | **Annals of Oncology** suppl — 0923-7534 / 1569-8041; **10.1016** | **Oct 23–27, 2026**, Madrid | **Sep 17–21, 2027**, Barcelona |
| **ASCO Annual** | BC_HRP | ASCO **iPlanner**; abstract mgmt **Confex**; content in Meeting Library (Flutter) | meetinglibrary.asco.org + JCO proceedings; **abstracts open**, video/slides gated | asco.org press-center/news-releases; **no public RSS**; **site 403-blocks bots** | Regular: **2026-05-21 17:00 ET**; **LBA/Plenary: day-of-presentation 07:00 CT**; pre-release strictly confidential ("and others… securities") | **JCO** 16_suppl — 0732-183X / 1527-7755; **10.1200** | **May 29–Jun 2, 2026**, Chicago (release May 21) | **Jun 4–8, 2027**, Chicago |
| **EASL Congress (ILC)** | MASH | EASL programme + app on **m-anage/VMX** (JMarquardt); Oxford Abstracts **unconfirmed** | easlcongress.eu Abstract Book PDF + J Hepatology suppl; **open/login mixed** | easlcongress.eu/2026-media/; **no prominent RSS** | **Tiered**: standard oral/poster → **2026-05-13 08:00 CET**; general/LB/ePoster/poster → **2026-05-27 08:00 CET** (Day 1); else **presentation start** | **Journal of Hepatology** suppl — 0168-8278 / 1600-0641; **10.1016** | **May 27–30, 2026**, Barcelona | **Jun 16–19, 2027**, London |
| **AASLD — The Liver Meeting** | MASH | AASLD program + TLM app / TLMdX; vendor unbranded (Planion = submission) | aasld.org + **Hepatology** Oct suppl (LWW/RightsLink); **titles open, suppl publisher-gated** | aasld.org/the-liver-meeting/media-tlm26; **no prominent RSS** | Regular: **2026-10-05 08:00 MT**; **LBA: 2026-11-05 08:00 MT** (Day 1); titles/authors may pre-announce; up to **2-yr ban** for breach | **Hepatology** Oct suppl — 0270-9139 / 1527-3350; **10.1097** (LWW) | **Nov 5–9, 2026**, Denver | Nov 2027 (unconfirmed) |
| **EHA** (optional, heme-onc) | other → BC_HRP onc | EHA programme + app; Confex-style portal; vendor unbranded | ehaweb.org + **HemaSphere** suppl (**open access**) | ehaweb.org congress/media; **no prominent RSS** | Embargoed from submission; lifts at EHA scheduled release + presentation embargoes at session start | **HemaSphere** — 2572-9241; **10.1002** | **Jun 11–14, 2026**, Stockholm | **Jun 10–13, 2027**, Barcelona |
| **ASH** (optional, heme-onc) | other → BC_HRP onc | ASH planner + app; abstract mgmt **Confex** | **Blood** suppl (abstracts **open**); program online | hematology.org/newsroom + embargo-policy; **no RSS** | Abstract content lifts Monday of release week (~early Nov, **2026 dates publish ~early Jul** = TBD); beyond-abstract: oral→session start, poster→session open/briefing; SEC carve-out = topline only | **Blood** suppl — 0006-4971 / 1528-0020; **10.1182** | **Dec 12–15, 2026**, New Orleans | Dec 2027 (unconfirmed) |

---

## B. Legal & Compliance Posture

### B.1 Redlines (do-not-cross)

1. **Never expose embargoed quantitative results before the per-abstract lift** — ORR, HR, mPFS/mOS, p-values, N, topline efficacy/safety, **in any form including a paraphrase or a structured-data field**. Lift times are per-abstract-type (ASCO regular 2026-05-21 17:00 ET; ASCO LBA/Plenary day-of 07:00 CT; AACR regular 2026-03-17 16:30 ET; ESMO publication-schedule date + full data at session start; EASL 05-13/05-27 08:00 CET; AASLD 10-05/11-05 08:00 MT; ASH TBD).
2. **Never feed pre-lift data to a subscriber who could trade on it.** ASCO's "the author… journalists, **and others** must not… use the information for trading… or provide it to others who may" sweeps in a downstream CI vendor + its trading-firm subscribers. This is an **MNPI control**, not just an embargo.
3. **Never scrape/crawl/spider ASCO, ESMO, ASH, or AACR planners/meeting-libraries/abstract-DBs.** Their ToS forbid automated access; **ESMO names "commercial data mining" of its abstracts specifically**; **ASCO 403-blocks bots** at the edge. Post-*hiQ* the live risk is **contract/ToS breach** (hiQ lost on that), not CFAA — for open pages.
4. **Never create/use a login account to harvest gated planner/library content** — revives CFAA "exceeds authorized access" + breaches click-through.
5. **Never store or redisplay verbatim society abstract text** (or paywalled paper bodies). The society **owns the copyright** (ASH assignment; ESMO/AACR/ASCO hold it); verbatim republication infringes **even after embargo lifts** — public ≠ licensed. **Link** to the canonical page instead.
6. **Never produce near-verbatim paraphrases** that track the abstract's sentence structure — keep summaries genuinely abstractive, short, fact-oriented (Feist: facts/data are free; expression is not).
7. **Never pipe society-copyrighted abstract text into an LLM** — ASH expressly bans uploading abstracts "to any AI Tools" (names ChatGPT/Claude/Gemini). Summarize from license-clean PR/registry facts.
8. **Do not rely on ASCO's TDM license as cover** — it is non-commercial, non-transferable, results may not be sold/distributed; useless for a B2B CI product.

### B.2 Safe product posture

- **Source of truth = non-society, license-clean channels:** society **press releases / newsroom** (meant for redistribution, time-released at lift), **sponsor PR** on Business Wire / PR Newswire / GlobeNewswire + company IR, **ClinicalTrials.gov v2 API** (public domain), licensed wire/journal feeds, and the **Crossref/PubMed supplement** for structured facts. (All already in `DEFAULT_ALLOWED_PUBLISHERS` or trivially added.)
- **Store STRUCTURED FACTS** (numbers, NCT, endpoints) sourced from those channels **+ your own short original summary**. **Gate raw embargoed numbers behind the clock; gate paywalled bodies permanently (link-only).**
- **MNPI control:** no pre-lift quantitative data reaches any subscriber; add product ToS disclaiming provision of MNPI for trading; attribution + notice-and-takedown on every item.

This is the asymmetry the whole vertical is engineered around: a little latency/completeness in exchange for a clean copyright + ToS + securities profile, delivering the CI value the instant the embargo lifts.

---

## C. Final Data Model

Three **plain tables** (not hypertables → keep single-column UUID PKs + real `UniqueConstraint`s, exactly like `trial_versions`/`trial_changes`). All idioms mirror `trial_change.py` (plain `Column`, `PGUUID(as_uuid=True)` PK `default=uuid.uuid4`, named constraints in `__table_args__`, `JSONB default=dict` snapshot, `content_hash String(64)`, logical `article_id` with **no FK**, `materiality Integer default=0 index`, `detected_at` tz-aware `server_default=func.now()`).

### C.1 `pharma_ci/app/models/congress.py`

```python
"""Congress Intelligence (Phase 2) — congress registry + versioned abstract
snapshots + graded, interpreted abstract-level readouts. Mirrors
app/models/trial_change.py field-for-field; meeting_code+abstract_number replaces
nct_id as the identity."""
from __future__ import annotations

import uuid

from sqlalchemy import (
    ARRAY, Column, Date, DateTime, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class Congress(Base):
    """Calendar/registry spine + embargo/crawl-window driver. Seeded from
    scripts/congress_config/congresses.yaml."""
    __tablename__ = "congresses"
    __table_args__ = (UniqueConstraint("meeting_code", name="uq_congress"),)

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_code = Column(String(32), nullable=False)        # ASCO2026, SABCS2026
    name = Column(String(128), nullable=False)
    host = Column(String(128), nullable=True)
    location = Column(String(256), nullable=True)
    start_date = Column(Date, nullable=True, index=True)
    end_date = Column(Date, nullable=True)
    program_live_date = Column(Date, nullable=True)          # titles/program go live
    embargo_policy = Column(Text, nullable=True)             # human note
    # Per-type embargo defaults, normalized to UTC at seed time (see F).
    regular_embargo_at = Column(DateTime(timezone=True), nullable=True)
    lba_embargo_at = Column(DateTime(timezone=True), nullable=True)
    planner_url = Column(Text, nullable=True)
    abstract_db_url = Column(Text, nullable=True)
    status = Column(String(16), nullable=False, default="scheduled")  # scheduled|live|completed
    indication_feeds = Column(ARRAY(String), nullable=True)  # BC_HRP, MASH, …
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Congress {self.meeting_code} {self.status}>"


class CongressAbstractVersion(Base):
    """A normalized snapshot of one abstract at one disclosure tier (title_only=1,
    full_abstract=2, post_meeting_update=3). Clone of TrialVersion."""
    __tablename__ = "congress_abstract_versions"
    __table_args__ = (
        UniqueConstraint("meeting_code", "abstract_number", "version_no",
                         name="uq_congress_abstract_version"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_code = Column(String(32), nullable=False, index=True)
    abstract_number = Column(String(48), nullable=False, index=True)
    version_no = Column(Integer, nullable=False)
    version_date = Column(Date, nullable=True, index=True)
    # title, authors, affiliation, session_type, track, endpoints, patient_n,
    # efficacy, safety, conclusion — diffed by app/congress_diff.py.
    snapshot = Column(JSONB, nullable=False, default=dict)
    content_hash = Column(String(64), nullable=True)
    fetched_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return (f"<CongressAbstractVersion {self.meeting_code} "
                f"{self.abstract_number} v{self.version_no}>")


class CongressAbstract(Base):
    """One graded, interpreted change/readout for an abstract between two versions.
    Clone of TrialChange. Attaches inline onto the feed article by
    meeting_code+abstract_number (and nct_id when present)."""
    __tablename__ = "congress_abstracts"
    __table_args__ = (
        UniqueConstraint("meeting_code", "abstract_number", "field", "version_to",
                         name="uq_congress_abstract"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_code = Column(String(32), nullable=False, index=True)
    abstract_number = Column(String(48), nullable=False, index=True)
    indication = Column(String(32), nullable=True, index=True)
    asset = Column(String(512), nullable=True, index=True)
    company = Column(String(512), nullable=True)
    nct_id = Column(String(32), nullable=True, index=True)   # logical join, no FK
    title = Column(Text, nullable=True)
    # oral|mini_oral|poster|late_breaker|plenary|encore
    session_type = Column(String(24), nullable=True, index=True)
    track = Column(String(128), nullable=True)
    presenter = Column(String(256), nullable=True)
    affiliation = Column(String(512), nullable=True)
    # session_promotion|primary_endpoint|secondary_endpoint|safety|patient_n|
    # conclusion|comparator|nct_link|presenter|title
    field = Column(String(48), nullable=False, index=True)
    old_value = Column(Text, nullable=True)
    new_value = Column(Text, nullable=True)
    magnitude = Column(String(128), nullable=True)
    # up|down|improve|worsen|add|remove|flip|none
    direction = Column(String(16), nullable=True)
    materiality = Column(Integer, nullable=False, default=0, index=True)
    so_what = Column(Text, nullable=True)
    version_from = Column(Integer, nullable=True)
    version_to = Column(Integer, nullable=True)
    version_from_date = Column(Date, nullable=True)
    version_to_date = Column(Date, nullable=True, index=True)
    # The release-timestamp gate (the one genuinely new concern). Read-side filters
    # embargo_at <= now(); NULL = not cleared → suppressed (fail-closed, see F).
    embargo_at = Column(DateTime(timezone=True), nullable=True, index=True)
    article_id = Column(PGUUID(as_uuid=True), nullable=True, index=True)  # logical, no FK
    signal_id = Column(PGUUID(as_uuid=True), nullable=True)
    detected_at = Column(DateTime(timezone=True), server_default=func.now(),
                         nullable=False, index=True)

    def __repr__(self) -> str:  # pragma: no cover
        return (f"<CongressAbstract {self.meeting_code} {self.abstract_number} "
                f"{self.field} {self.old_value}->{self.new_value}>")
```

**Registration** — `pharma_ci/app/models/__init__.py`, mirror the `trial_change` lines (import beside it + add to `__all__`):
```python
from app.models.congress import Congress, CongressAbstract, CongressAbstractVersion
```
```python
    # congress intelligence
    "Congress", "CongressAbstractVersion", "CongressAbstract",
```

### C.2 Alembic skeleton — `pharma_ci/alembic/versions/0003_add_congress_vertical.py`

`0001` builds the whole schema via `Base.metadata.create_all()`, so a fresh DB already has these tables; raw `CREATE TABLE IF NOT EXISTS` makes the migration a no-op there and additive on older DBs — the same idempotency rationale `0002` documents. (`op.create_table` would error on the already-existing fresh-DB table; `IF NOT EXISTS` is why we use raw `op.execute`.)

```python
"""Add congress vertical. Revises: 0002_matched_company. Idempotent (IF NOT EXISTS)
for the same reason as 0002. Plain tables (not hypertables) — keep UUID PKs +
UniqueConstraints, untouched by the 0001 hypertable surgery."""
from __future__ import annotations
from typing import Sequence, Union
from alembic import op

revision: str = "0003_congress_vertical"
down_revision: Union[str, None] = "0002_matched_company"  # set to real head via `alembic heads`
branch_labels = depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS congresses (
            id UUID PRIMARY KEY, meeting_code VARCHAR(32) NOT NULL,
            name VARCHAR(128) NOT NULL, host VARCHAR(128), location VARCHAR(256),
            start_date DATE, end_date DATE, program_live_date DATE,
            embargo_policy TEXT, regular_embargo_at TIMESTAMPTZ, lba_embargo_at TIMESTAMPTZ,
            planner_url TEXT, abstract_db_url TEXT,
            status VARCHAR(16) NOT NULL DEFAULT 'scheduled', indication_feeds VARCHAR[],
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_congress UNIQUE (meeting_code))""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_congresses_start_date ON congresses (start_date)")

    op.execute("""
        CREATE TABLE IF NOT EXISTS congress_abstract_versions (
            id UUID PRIMARY KEY, meeting_code VARCHAR(32) NOT NULL,
            abstract_number VARCHAR(48) NOT NULL, version_no INTEGER NOT NULL,
            version_date DATE, snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
            content_hash VARCHAR(64), fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_congress_abstract_version
                UNIQUE (meeting_code, abstract_number, version_no))""")
    for col in ("meeting_code", "abstract_number", "version_date"):
        op.execute(f"CREATE INDEX IF NOT EXISTS ix_congress_abstract_versions_{col} "
                   f"ON congress_abstract_versions ({col})")

    op.execute("""
        CREATE TABLE IF NOT EXISTS congress_abstracts (
            id UUID PRIMARY KEY, meeting_code VARCHAR(32) NOT NULL,
            abstract_number VARCHAR(48) NOT NULL, indication VARCHAR(32),
            asset VARCHAR(512), company VARCHAR(512), nct_id VARCHAR(32), title TEXT,
            session_type VARCHAR(24), track VARCHAR(128), presenter VARCHAR(256),
            affiliation VARCHAR(512), field VARCHAR(48) NOT NULL,
            old_value TEXT, new_value TEXT, magnitude VARCHAR(128), direction VARCHAR(16),
            materiality INTEGER NOT NULL DEFAULT 0, so_what TEXT,
            version_from INTEGER, version_to INTEGER,
            version_from_date DATE, version_to_date DATE,
            embargo_at TIMESTAMPTZ, article_id UUID, signal_id UUID,
            detected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_congress_abstract
                UNIQUE (meeting_code, abstract_number, field, version_to))""")
    for col in ("meeting_code", "abstract_number", "indication", "asset", "nct_id",
                "session_type", "field", "materiality", "version_to_date",
                "embargo_at", "article_id", "detected_at"):
        op.execute(f"CREATE INDEX IF NOT EXISTS ix_congress_abstracts_{col} "
                   f"ON congress_abstracts ({col})")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS congress_abstracts")
    op.execute("DROP TABLE IF EXISTS congress_abstract_versions")
    op.execute("DROP TABLE IF EXISTS congresses")
```

**Why each unique key makes ingest/backfill idempotent** (mirrors `uq_trial_version`/`uq_trial_change`): `uq_congress(meeting_code)` lets the YAML seeder re-run every deploy via `ON CONFLICT DO UPDATE` (and is the named constraint the `feed-not-visible` lesson proves you must have or every `ON CONFLICT` silently no-ops). `uq_congress_abstract_version(meeting_code, abstract_number, version_no)` makes re-fetching the same disclosure tier a skip/upsert, not a duplicate snapshot — `content_hash` short-circuits before the constraint. `uq_congress_abstract(meeting_code, abstract_number, field, version_to)` puts `field` in the key (one version bump changes several fields → one row each) and `version_to` in the key (each tier is a distinct, addressable timeline row), so re-running the detector re-derives identical tuples and **upserts** `materiality`/`so_what`/`article_id`/`embargo_at` in place. `embargo_at`/`article_id`/`nct_id` are deliberately **out** of every key — they are mutable enrichments back-filled later, not identity.

---

## D. Abstract Extraction

### D.1 Where it runs (non-negotiable)

A **new `congress_history` step**, the exact clone of the trial-change placement — **NOT** in `enrich_tasks.enrich_article`. A dedicated `detect_congress_abstracts()` Celery task in `workers/intelligence_tasks.py` (mirroring `detect_trial_changes`) calls `app/congress_history.record_changes_for_abstract()`. This keeps it off the hot per-article path, cost-bounded, independently profiled, and idempotent via the unique key. **Source-text rule (load-bearing):** the LLM is fed **only license-clean text** — the sponsor/IR PR body (`article.cleaned_text`, already crawled), the society press-release summary, or the PubMed/Crossref supplement abstract. **Never** a scraped society planner/abstract body (ASH AI-Tools redline). `snapshot.source_channel` records which, for auditability.

### D.2 JSON schema (the contract persisted into `congress_abstract_versions.snapshot`)

Defined beside `_ENRICH_KEYS` in `app/llm.py`; every key always present so callers persist without checks (mirrors `_ENRICH_KEYS`).

```python
_CONGRESS_ABSTRACT_KEYS = (
    "asset", "company", "indication", "phase", "nct_id",
    "session_type", "session_code", "presenter", "affiliation",
    "primary_endpoint", "endpoint_values", "efficacy", "safety",
    "patient_n", "comparator", "conclusion", "is_late_breaker",
    "embargoed_numbers", "extraction_confidence",
)
```

```json
{
  "asset": "drug/asset name (INN or code) or null",
  "company": "sponsor / lead-affiliation owner or null",
  "indication": "free-text disease (e.g. \"breast cancer\",\"MASH\"); platform resolves to keys, or null",
  "phase": "\"Phase 1\"|\"Phase 1/2\"|\"Phase 2\"|\"Phase 3\"|\"Phase 4\"|null",
  "nct_id": "NCT id if stated, else null",
  "session_type": "oral|mini_oral|poster|late_breaker|plenary|encore|unknown",
  "session_code": "\"LBA4\"|\"Abstract 1003\"|\"GS1-05\" or null",
  "presenter": "presenting author full name or null",
  "affiliation": "presenter primary institution or null",
  "primary_endpoint": "named primary endpoint (e.g. \"progression-free survival\") or null",
  "endpoint_values": [
    {"endpoint":"ORR|PFS|OS|HR|DoR|pCR|AE-rate|...","arm":"arm/comparator or null",
     "value":"figure as STRING e.g. \"42.1%\",\"9.3 months\",\"0.68\"",
     "unit":"%|months|ratio|n|null","ci":"\"95% CI 0.54-0.86\" or null",
     "p_value":"\"p<0.001\"/\"0.04\"/null"}
  ],
  "efficacy": "ONE-sentence ABSTRACTIVE summary in your own words, or null",
  "safety": "ONE-sentence abstractive key safety finding, or null",
  "patient_n": "integer total N or null",
  "comparator": "control/comparator arm or null",
  "conclusion": "ONE-sentence abstractive author conclusion or null",
  "is_late_breaker": true,
  "embargoed_numbers": true,
  "extraction_confidence": 0.0
}
```

Two fields are **new vs the trial schema**, both forced by §B: `embargoed_numbers` (does the text contain quantitative results?) — paired with the per-abstract `embargo_at` so that **if `now() < embargo_at`, the numeric fields are dropped before write** (the structured-field realization of "bibliographic only before lift"); and `extraction_confidence` (mirrors `enrich`'s `confidence_score`) to let the read-side suppress low-confidence numeric cards.

### D.3 LLM prompt (new profile-driven call site, modeled on `enrich()`)

**System:**
```
You are a senior pharmaceutical competitive-intelligence analyst extracting
STRUCTURED FACTS from a press release or open journal-supplement abstract about a
medical-congress presentation. You extract DATA (numbers, identifiers, endpoints)
and write SHORT ABSTRACTIVE summaries in your own words. You never reproduce the
source's sentences verbatim. Return one JSON object and nothing else.
```
**User** (`{tracked_areas}` from `indications.llm_vocab_block`, `{meeting}` from the `congresses` row, body capped at `_MAX_BODY_CHARS` exactly as `enrich`):
```
This text describes a presentation at {meeting}. It comes from a {source_channel}
(a sponsor/society press release or an open journal-supplement abstract), NOT from
a congress society's abstract database.

The competitive-intelligence team tracks these therapeutic areas:
{tracked_areas}

Extract the competitive facts about the asset and its readout. Report only what the
text states; use null for anything absent. For efficacy, safety, and conclusion
write a SHORT, ORIGINAL, FACT-ORIENTED paraphrase in your own words — do NOT copy
the source's sentence structure or wording. Record quantitative endpoint figures
(ORR, PFS, OS, hazard ratio, N, p-values, AE rates) exactly as stated — facts, not prose.

Return JSON with EXACTLY these keys:
  "asset","company","indication","phase","nct_id",
  "session_type" (oral|mini_oral|poster|late_breaker|plenary|encore|unknown),
  "session_code","presenter","affiliation","primary_endpoint",
  "endpoint_values": array of {"endpoint","arm","value" (STRING),"unit","ci","p_value}
       — [] if the text reports no numbers (e.g. a pre-embargo title-only notice),
  "efficacy" (one-sentence original paraphrase or null),
  "safety","patient_n","comparator","conclusion",
  "is_late_breaker": true|false,
  "embargoed_numbers": true|false — does the text contain quantitative efficacy/safety
       results (true) or only title/session metadata (false)?,
  "extraction_confidence": 0.0-1.0

TEXT:
{(body or '')[:_MAX_BODY_CHARS]}
```

**Profile:** reuse the existing **`collation`** profile (`PROFILE_COLLATION`) — same shape as `enrich`/`relevance_gate`, **local-first (Ollama)** so off-keyless cost is zero and congress-week volume stays bounded; inherits `_chat_json`, `_LLM_TIMEOUT_S`, `response_format=json_object`, `_extract_json`. No new profile. Quality escape hatch already exists (AI Settings can repoint `collation` per-call with no restart). The wrapper `extract_congress_abstract(body, *, meeting, source_channel, tracked_areas=None)` mirrors `enrich` exactly (resolve → `_profile_enabled` guard → `_chat_json` → project onto `_CONGRESS_ABSTRACT_KEYS` → coerce `endpoint_values`/`is_late_breaker`/`embargoed_numbers`/`extraction_confidence` → `_fallback_congress_abstract` on any exception, all-null stub mirroring `_fallback_enrich`).

**Cost controls:** bounded target set (live-window congresses × recent congress/PR captures, like `detect_trial_changes`' `limit=80`/`feed_limit=150`); `_MAX_BODY_CHARS=8000` input cap; bge-m3 dedup collapses abstract+PR+N write-ups so extraction runs **once per story**; `content_hash` skip on unchanged abstracts → no LLM call on re-run; `time.sleep(0.3)` per target.

---

## E. Diff & Materiality Grading

New pure-function module `pharma_ci/app/congress_diff.py` (clone of `trial_diff.py`) + persistence `pharma_ci/app/congress_history.py` (clone of `trial_history.py`).

### E.1 The 3 version tiers

| `version_no` | Tier | When | `snapshot` fields | Diffable |
|---|---|---|---|---|
| 1 | `title_only` | program-live (~2–4 wk pre) | title, authors, session_type, track, presenter, nct_id — **no numbers** | title, session promotion, NCT attach |
| 2 | `full_abstract` | the abstract's `embargo_at` | + patient_n, endpoints[], efficacy{}, safety[], conclusion | endpoints, N, efficacy magnitude/direction, safety, conclusion |
| 3 | `post_meeting_update` | post-presentation / supplement | revised efficacy/safety, longer follow-up, comparator | endpoint deltas vs tier-2, new safety, follow-up extension |

`_tier_transitions` (clone of `_status_transitions`): `title_only→full_abstract` = "data disclosed"; `full_abstract→post_meeting_update` = "data updated". The embargo gate is separate and read-side (§F) — the diff/grade engine itself is embargo-agnostic.

### E.2 Fields diffed — `_FIELD_BASE` (clone of `trial_diff._FIELD_BASE`, `.get(field, 40)` fallback)

```python
_FIELD_BASE: dict[str, int] = {
    "session_promotion": 80,   # title→oral/LBA/plenary upgrade = sponsor confident
    "primary_endpoint":  82,   # headline efficacy (ORR/PFS/OS/HR)
    "secondary_endpoint":58,
    "safety":            72,   # AE / SAE / new toxicity
    "patient_n":         50,
    "conclusion":        60,
    "session_type":      70,   # oral<->poster reclassification
    "comparator":        62,   # head-to-head arm change
    "nct_link":          45,   # NCT attach/detach
    "presenter":         35,
}
```

### E.3 Magnitude / direction extraction (clone of the enrollment-pct / date-slip blocks)

`_endpoint_delta(field, o, n)` parses numeric values; **HR is inverted** (lower = better → `improve`), ORR/PFS/OS higher = better. `magnitude` keeps the CT.gov `"old → new"` provenance string (e.g. `"+6.2mo (mPFS 9.1 → 15.3 mo)"`). Direction vocabulary extends the CT.gov set (`up|down|slip|accel|add|remove|flip|none`) with **`improve|worsen`** for endpoint deltas; text-only changes → `flip`.

### E.4 Grading rules — `grade()` (clone of `trial_diff.grade`, identical `max(0, min(100, mat))` clamp)

```python
def grade(change, indication=None, *, ctx=None):
    field, base = change["field"], _FIELD_BASE.get(change["field"], 40)
    direction, old, new = change.get("direction"), change.get("old_value"), change.get("new_value")
    ctx = ctx or {}                      # session_type, is_phase3, is_head_to_head, is_encore, asset
    mat, so_what = base, None

    if field == "primary_endpoint":
        if direction == "improve":
            mat = 84; so_what = (f"Primary endpoint {change['magnitude']} — positive readout "
                                 f"for {ctx.get('asset') or 'the asset'} in {indication or 'the indication'}.")
        elif direction == "worsen":
            mat = 80; so_what = f"Primary endpoint {change['magnitude']} — readout missed / underwhelmed."
        else:
            mat = 70; so_what = f"Primary endpoint disclosed: {new}."
    elif field == "safety":
        mat = 88; so_what = f"New safety signal ({new}) — tolerability differentiation/risk."
    elif field == "session_promotion":
        mat = 78; so_what = f"Promoted {old} → {new} — organizers/sponsor rate the data highly."
    elif field == "conclusion":
        mat = 62; so_what = f"Author conclusion: {new}."
    else:
        so_what = f"{field} changed {old} → {new}."

    st = (ctx.get("session_type") or "").lower()
    if st in ("late_breaker", "plenary"):                          mat += 12   # LBA/plenary boost
    if ctx.get("is_phase3") and direction == "improve" and field == "primary_endpoint": mat += 8
    if ctx.get("is_head_to_head"):                                 mat += 8    # head-to-head
    if field == "safety" and old is None:                          mat += 5    # genuinely NEW signal
    if ctx.get("is_encore"):                                       mat -= 25   # re-presented data

    out = dict(change); out["materiality"] = max(0, min(100, mat)); out["so_what"] = so_what
    return out
```

`materiality.EVENT_WEIGHT` additions (anchored to confirmed real values — `clinical_readout=85`, `trial_results=82`, `data_presentation=62`, `conference=38`):
```python
"late_breaker": 84, "plenary_presentation": 82, "oral_presentation": 68,
"congress_abstract": 62, "poster_presentation": 50, "encore_presentation": 35,
# "conference": 38 stays for booth/non-data congress noise
```

### E.5 So-what (deterministic, rules-based)

Same philosophy as `trial_diff.grade` — `so_what` is the **defensible number you can stand behind**, built from `<what changed with numbers> — <competitive read>` (e.g. `"Primary endpoint +6.2mo (mPFS 9.1 → 15.3 mo) — positive readout for asset-X in BC_HRP."`). The optional LLM prose summary stays separate and is never the defensible number.

`record_changes_for_abstract()` (clone of `record_changes_for_trial`/`_record`) does idempotent `_upsert_version`/`_upsert_change` keyed by the §C constraints, wrapped by a never-raising `compute_changes_for_abstract`. Read-side `congress_feed.sidecars_for_refs()` selects rows at/above `DEFAULT_MIN_MATERIALITY=50` **and** `embargo_at <= now()`, grouped by `(meeting_code, abstract_number)` then max `version_to`, shaped most-material-first.

---

## F. Embargo Gate

### F.1 The single rule

> A `CongressAbstract` row carries `embargo_at TIMESTAMPTZ`. The read side surfaces a row **only when `embargo_at IS NOT NULL AND embargo_at <= now()`**. Everything else stays hidden. Titles (a separate low-materiality `field='title'`/`session_promotion` row with `embargo_at` = program-live date) ride early; quantitative fields carry the session-specific lift and stay hidden until it passes.

The detector **writes** rows whenever found (ready + idempotent); the **gate is purely read-side**, so a number can never leak through a write race and an early lift is a one-line config change with zero re-ingest.

### F.2 Sourcing — per-congress default → per-abstract override, resolved at write time

```python
# pharma_ci/app/congress_history.py
from datetime import datetime, timezone

def resolve_embargo_at(congress, snap) -> datetime | None:
    """Most-specific embargo as tz-aware UTC: per-abstract session-start (planner)
    > per-type congress default (regular vs LBA/plenary) > None (suppressed)."""
    s = snap.get("session_start_utc")           # parsed to UTC at ingest
    if s is not None:
        return _as_utc(s)
    stype = (snap.get("session_type") or "").lower()
    if stype in ("late_breaker", "lba", "plenary", "presidential"):
        return _as_utc(congress.lba_embargo_at)
    if stype:
        return _as_utc(congress.regular_embargo_at)
    return None                                  # unknown type → fail-closed

def _as_utc(dt):
    if dt is None: return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
```
Written in the `_upsert_change` clone: `row.embargo_at = resolve_embargo_at(congress, snap)`.

### F.3 Read-side filter (the gate in full — two WHERE predicates on the `sidecars_for_ncts` clone)

```python
# pharma_ci/app/congress_feed.py  (clone of trial_change_feed.sidecars_for_ncts)
from datetime import datetime, timezone
from sqlalchemy import select, tuple_
from app.models.congress import CongressAbstract

DEFAULT_MIN_MATERIALITY = 50

def sidecars_for_refs(db, refs, *, min_materiality: int = DEFAULT_MIN_MATERIALITY) -> dict:
    keys = sorted({(m, a) for (m, a) in (refs or []) if m and a})
    if not keys:
        return {}
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(CongressAbstract).where(
            tuple_(CongressAbstract.meeting_code, CongressAbstract.abstract_number).in_(keys),
            CongressAbstract.materiality >= min_materiality,
            CongressAbstract.version_to.isnot(None),
            # ---- THE EMBARGO GATE ----
            CongressAbstract.embargo_at.isnot(None),   # NULL = not cleared → suppress
            CongressAbstract.embargo_at <= now,        # release time has passed
        )
    ).scalars().all()
    by_ref: dict = {}
    for r in rows:
        by_ref.setdefault((r.meeting_code, r.abstract_number), {}) \
              .setdefault(r.version_to, []).append(r)
    return {ref: _sidecar_from_rows(b[max(b)]) for ref, b in by_ref.items()}
```
Hooked into the page read path by `_congress_sidecars_for_page()` beside `_trial_change_sidecars_for_page()` (`feed.py:243`), wired in `_feed_rows` beside the trial attach (`feed.py:331`); the article-detail path calls the same `sidecars_for_refs` for the single ref — **one chokepoint** on both surfaces.

### F.4 Default & timezone

**Fail-closed default:** `embargo_at IS NULL` → suppressed (the `isnot(None)` predicate), enforced three ways (read gate, resolver default for unknown types, and the asymmetry that a missing seeded date costs only latency, never a leaked number — the right posture for the MNPI/compliance redline). **Timezone:** store `embargo_at` as `TIMESTAMPTZ` in **UTC**; the hot path is a pure `<= now(timezone.utc)` compare (zero tz math, matching the existing trial-change reader and the codebase's `datetime.now(timezone.utc)` convention — **no `zoneinfo` in the backend today**). The "07:00 CT / 16:30 ET / session-start CET" → UTC conversion (DST-correct, the one new `zoneinfo` dependency) is confined to the **seed/parse boundary**, never the request path. **Titles ride early** because the detector writes per-field rows: the `title`/`session_promotion` row carries the early program-live `embargo_at` and passes weeks before the `primary_endpoint`/`safety`/`patient_n` rows — one card, fields appearing as their individual embargoes lift.

**Schema field** (mirror `TrialChangeSidecar` in `schemas/feed.py`): `CongressAbstractField` + `CongressAbstractSidecar{meeting_code, abstract_number, nct_id, session_type, embargo_at, changes[]}` + `FeedNewsItem.congress_change`.

---

## G. Phase-1 File-by-File Change Spec

Phase-1 = congress news rides the existing funnel as `content_type='congress'` into existing feeds with a per-feed "Congress" lens. **No new tables, no structured payload, no embargo scheduler.** ~1 week.

**Two v1 corrections, grounded in real code:** (1) `derive_content_type(url)` takes **only a URL** and is the sole writer of `article.content_type`; the `FeedPage.tsx:412` `'conference'` chip case is **dead** (no path sets it). Phase-1 sets `content_type` after the call in `enrich_tasks.py` **plus** a host branch in `derive_content_type` — keeping the pure function pure. (2) The keyword **tab token is `congress`**, not `conference` (which already means booth/IR logistics in `EVENT_WEIGHT`).

| # | File | Edit |
|---|------|------|
| 1 | `pharma_ci/app/models/source.py:33` | add `congress = "congress"` to `SourceType` |
| 1 | `pharma_ci/alembic/versions/000X_add_congress_source_type.py` | new — `op.execute("COMMIT"); op.execute("ALTER TYPE source_type_enum ADD VALUE IF NOT EXISTS 'congress'")` (down = no-op; PG can't drop an enum value). Run **before** CSV import (importer maps unknown types → `company`). |
| 2 | `pharma_ci/app/materiality.py` | EVENT_WEIGHT congress weights after l.28 (§E.4); append congress societies + abstract-DBs/supplements to `_TIER1_HOSTS` (l.82-86, no leading spaces); add `_CONGRESS_HOSTS` + a `congress` branch to `derive_content_type` (l.214) |
| 3 | `pharma_ci/workers/enrich_tasks.py:333` | after `ctype = derive_content_type(article.url)`: promote `news→congress` when `analysis.event_type` ∈ `_CONGRESS_EVENTS` or the item matched a `tab='congress'` rule; never downgrade `trial_update`/`filing` |
| 4 | `pharma_ci/app/llm.py` (after l.78 in `RELEVANCE_CRITERIA`) | add the medical-congress disclosure bullet steering `event_type` to the §E.4 keys (no literal braces; tracked-areas auto-inject) |
| 5 | `pharma_ci/app/api/feed_views.py:161-166` | add `{"value":"congress","label":"Congress / abstracts"}` to `content_types` (`event_types` auto-includes the new weights via `EVENT_WEIGHT.keys()`) |
| 5 | `pharma_ci/app/api/feed_config.py:44` | `VALID_TABS = {"asset","company","trial_id","congress"}` |
| 6 | `src/news/api.ts:263` | `KeywordTab = 'asset'｜'company'｜'trial_id'｜'congress'` (`content_type`/`content_types` already permissive) |
| 6 | `src/news/FeedPage.tsx:409-418` | add `'congress'` case to `ContentTypeChip` (amber tone); chip already renders when `content_type !== 'news'` |
| 7 | `pharma_ci/scripts/congress_config/` | new dir + idempotent importer (below) |

### G.1 `materiality.py` host branch (keeps `derive_content_type` URL-pure)

```python
_CONGRESS_HOSTS = (
    "asco.org","ascopubs.org","esmo.org","oncologypro.esmo.org","annalsofoncology.org",
    "aacr.org","aacrjournals.org","sabcs.org","hematology.org","ashpublications.org",
    "ehaweb.org","easl.eu","easlcongress.eu","journal-of-hepatology.eu","aasld.org",
    "abstractsonline.com","confex.com",
)

def derive_content_type(url: str | None) -> str:
    """news | trial_update | filing | congress."""
    h = _host(url)
    if "clinicaltrials.gov" in h: return "trial_update"
    if "sec.gov" in h: return "filing"
    if any(c in h for c in _CONGRESS_HOSTS): return "congress"
    return "news"
```

### G.2 `enrich_tasks.py:333` content_type override

```python
ctype = derive_content_type(article.url)
_CONGRESS_EVENTS = {
    "late_breaker","plenary_presentation","oral_presentation","congress_abstract",
    "poster_presentation","encore_presentation","data_presentation","conference",
}
if ctype == "news" and (analysis.event_type or "").lower() in _CONGRESS_EVENTS:
    ctype = "congress"
elif ctype == "news" and _surfaced_via_congress_tab(db, article.id):
    ctype = "congress"
article.content_type = ctype
```
`_surfaced_via_congress_tab` best-effort checks `ArticleFeed.routing_basis` for a `congress` prefix (never raises; rollback on error). **Verify** `routing_basis` carries a tab-derived prefix before wiring; if it stores opaque rule-ids, drop the helper and rely on the `event_type` branch + host branch (both fully grounded).

### G.3 `congress_config/` — seed format + idempotent importer (mirror `bc_config/`)

**`congress_sources.csv`** — reuse `import_sources_csv.py` verbatim (header `url,name,feed_key,source_type,trust_score,crawl_batch_group,recency_hours`; idempotent on URL; writes `source_feeds` N:M). **Press/newsroom surfaces only** (`crawl_batch_group=congress_monitor`); **do NOT** add `asco.confex.com`/`cattendee.abstractsonline.com`/Meeting Library (ToS/403 — §B):
```csv
url,name,feed_key,source_type,trust_score,crawl_batch_group,recency_hours
https://www.esmo.org/newsroom/press-releases,ESMO Press Releases,BC_HRP,congress,9,congress_monitor,72
https://dailyreporter.esmo.org/,ESMO Daily Reporter,BC_HRP,congress,8,congress_monitor,72
https://www.asco.org/about-asco/press-center/news-releases,ASCO News Releases,BC_HRP,congress,9,congress_monitor,72
https://sabcs.org/media/,SABCS Media,BC_HRP,congress,9,congress_monitor,72
https://www.easlcongress.eu/2026-media/,EASL Congress Media,MASH,congress,9,congress_monitor,72
https://www.aasld.org/the-liver-meeting/media-tlm26,AASLD TLM Media,MASH,congress,9,congress_monitor,72
```

**`congress_keyword_terms.txt`** — long, unambiguous meeting phrases only (substring, no word-boundary), loaded into `therapy_areas.keyword_terms` via `set_feed_keyword_terms.py`. Never a bare acronym (`ash`/`ada`/`aha` collide):
```text
san antonio breast cancer symposium
esmo congress
asco annual meeting
american society of clinical oncology
easl congress
international liver congress
aasld the liver meeting
the liver meeting
```

**`congress_keyword_rules.csv`** — **THE homonym defense** (new artifact, no bc_config twin). Each row → a `keyword_rules` row `tab='congress'` whose `terms` JSONB has a `congress` column **AND** a topical `indication`/`asset` column. The `match_entry_to_rules` matcher (`query_builder.py:174-200`) requires every non-asset column to OR-hit **AND** a `topical_hit` (only `indication`/`trial_acronym` satisfy it, l.188) under `strict_topic_match` (l.198) — so a bare `#ASH`/`ESMO`/`ADA`/`AHA` alone **never** qualifies. Every congress rule must carry `indication` (or `asset` via the l.170-172 short-circuit):
```csv
feed_key,priority,group_no,congress,indication,asset
BC_HRP,high,1,SABCS|San Antonio Breast Cancer,breast cancer|HR+|HER2-,
BC_HRP,high,1,ESMO|ESMO Congress|#ESMO26,breast cancer|metastatic breast,
BC_HRP,high,1,ASCO|#ASCO26|ASCO Annual Meeting,breast cancer|HR+,
BC_HRP,medium,2,ASCO|ESMO|SABCS,,inavolisib|camizestrant|elacestrant|datopotamab
MASH,high,1,EASL|International Liver Congress|#EASL26,MASH|NASH|steatohepatitis|MASLD,
MASH,high,1,AASLD|The Liver Meeting|TLM|#TLM26,MASH|NASH|fibrosis,
MASH,medium,2,EASL|AASLD,,resmetirom|survodutide|efruxifermin|pegozafermin
```

**`import_congress_config.py`** — one idempotent loader (mirror `import_sources_csv.py`): step 1 delegates to `import_sources_csv.import_csv` (sources + `source_feeds`); step 2 delegates to `set_feed_keyword_terms` (content vocab — **verify its public fn name** before wiring); step 3 loads the homonym rules into `keyword_rules` with a signature-based idempotency guard (skip if same `congress+indication+asset` cells already exist for that `tab='congress'` feed; reject any row lacking the `congress` gate or a topical/asset column). Plus a `README.md` mirroring `bc_config/README.md`.

**Optional:** seed a per-indication "Congress" `FeedView` (`criteria {"content_types":["congress"]}`) — pure data seed, not required for the demoable outcome (the Coverage console can already filter `content_types=['congress']` after G.5).

**Demoable outcome:** society press + sponsor-PR + trade coverage of ASCO/ESMO/SABCS readouts surface inline in `BC_HRP` (EASL/AASLD in `MASH`), amber "Congress" chip, materiality badge, so-what, and the bge-m3 "Also reported by N sources" cluster; `content_types=['congress']` isolates them; bare `#ASH`/`ESMO` without an indication/asset co-hit are gated out.

---

## H. Test & Rollout Plan

### H.1 Tests

**Inline E2E** — new `tests/feed-congress-inline-test.mjs`, a line-for-line mirror of `tests/feed-trial-change-inline-test.mjs` (standalone Playwright node script, not a runner spec; same login/poll-`localStorage`-token/`req`+`hdr` scaffolding). Substitutions: `FEED='BC_HRP'`; `it.congress_change.changes?.length`; `it.content_type==='congress'`(Phase 1)/`'congress_abstract'`(Phase 2); assert `meeting_code`+`abstract_number` (not `nct_id`); canonical `/congress/${meeting_code}/abstracts?abstract=${n}` matches sidecar; UI shows the "Congress" chip + `Presented at … · LBA/Oral` provenance; article page shows "What was presented at <congress>"; **no separate parallel Congress feed tab** (the user-corrected inline-only pivot). **New embargo assertion** (no trial-change analogue): for an abstract with `embargo_at > now()` the sidecar carries **bibliographic fields only** (no `primary_endpoint`/`safety`/`patient_n` rows); after lift the numeric rows appear — directly testing the `embargo_at <= now()` filter and the §B redline. Screenshots `feed-congress-inline.png` / `article-congress-inline.png`.

**Unit tests** — new `pharma_ci/tests/test_congress_diff.py` (pytest, no DB; mirrors the pure `trial_diff.py` convention): (1) `normalize_snapshot` missing→`None`/`[]`, `session_type` canonicalization; (2) `diff_snapshots` — title-only→full-abstract emits endpoint/safety/n/conclusion rows, v2→v3 efficacy delta emits one endpoint row with signed magnitude, poster→oral emits `session_promotion`/`flip`, no-change emits `[]`; (3) `grade` — EVENT_WEIGHT additions resolve (`late_breaker=84`…`encore=35`); positive Phase-3 LBA primary-endpoint grades ≥50, encore grades <50; (4) **embargo unit** `is_released(embargo_at, now)` — future→hidden, past→released, **`None`→suppressed** (fail-closed, dedicated test for the redline), two abstracts with different `embargo_at` release independently; (5) idempotency — `_upsert_abstract` twice on same `(meeting_code, abstract_number, version_to)` → second returns False, no duplicate.

### H.2 Backfill replay validation

New `pharma_ci/scripts/backfill_connector_congress_abstracts.py` (mirror `backfill_connector_trial_changes.py`: argparse `--limit`/`--sleep`, never-raising `compute_changes_for_abstract`, idempotent via the unique key, throttle, per-ref `+N change(s)` tally). **Replay EASL 2026** (completed May 27–30; standard embargo lifted May 13 → no gate edge cases; routes to the existing `MASH` feed; clean J-Hepatology supplement):
1. Seed `congresses` with EASL 2026 real dates + `embargo_at` in the past.
2. Ingest via the **license-clean supplement route** (`crawler/pubmed.py` against J-Hepatology ISSN 0168-8278 / DOI 10.1016) — never warehousing verbatim society bodies, never piping society text to the LLM (§B).
3. Run the backfill `--limit 50`.
4. **Assertions:** idempotency (second run = `0 new`); coverage (a known material EASL LBA → graded row `materiality ≥ 50`, non-null `so_what`); inline attach (the captured sponsor-PR/trade article now carries the sidecar by `meeting_code+abstract_number`/`nct_id`); **embargo correctness** (numeric rows present with past `embargo_at`; temporarily set one to future → numeric rows vanish, bibliographic remain — proves the gate without a live meeting); dedup collapse (abstract + PR + ≥1 write-up → one item, `duplicates.length ≥ 1`).

**Ingestion-hazard guards** (mapped to MEMORY): homonym starvation → the `tab='congress'` co-occurrence unit test + the replay's "off-topic `#EASL` travel item does not surface" check; shared-`last_fetch_at` dispatcher starvation + near-912-source threshold → congress sources run on the **seasonal-window scheduler** (heavy only in program-live→meeting window, idle otherwise), so steady-state batch size is unchanged off-season (unit test); off-season health auto-disable → `congresses` calendar exempts seasonal sources from the consecutive-failure disable path (**verify the exact fn in `health_tasks.py`** before writing this test); `article_feeds` empty-feed trap → the E2E's "feed items > 0 and inline congress items > 0" is the regression canary; JS-planner boilerplate extraction → supplement-first sourcing + a negative test dropping planner candidates with no `abstract_number`.

### H.3 Staging → production promote (worktree model — no git remote)

Confirmed: **prod = `C:/Dikshant/Platform/pharmapulse-ci v5` [main]**; **staging = sibling `C:/Dikshant/Platform/pharmapulse-ci-staging` [staging]**; "deploy" = merge `staging→main` + rebuild via `Promote-StagingToProduction.ps1` (the frontend `npm run build` must run — the dist is live-mounted into the API container per `Start-Public-Server.ps1`).
1. Develop + run H.1 unit/E2E on **staging** (`docker compose exec api pytest tests/test_congress_diff.py`; E2E `BASE=http://localhost:8001`, bring staging up first).
2. Run the **H.2 replay backfill on staging first** — this exercises the new `0003` Alembic revision on a prod-clone DB; eyeball the inline sidecars.
3. **Promote** from the production folder via `.\Promote-StagingToProduction.ps1`: commit → **fresh prod DB backup** → `git merge staging --no-edit` (aborts safely on conflict) → `npm run build` → `docker compose build` + `up -d` → health-check `localhost:8000/health` (retry ×3) → Cloudflare tunnel unchanged.
4. **Post-promote:** confirm migration applied (`docker compose exec api python -c "from app.models.congress import Congress"`; on failure `docker compose logs init`).
5. Run the **prod backfill once** (no `--limit`) to populate history; the promote's `docker compose build` **persists** the vertical across restarts (no hot-copy, unlike the CT.gov initial ship).
6. **Rollback** if unhealthy after 3 tries: `git -C "<prod>" reset --hard HEAD~1`, re-run the production icon; DB backup from step 3 restores via `Restore-Production.ps1`.

---

## I. Updated Open Questions

### Resolved by research (were open in v1 §8)

- **Which platform each congress runs on / can we ingest it** — RESOLVED (§A): none anonymously machine-readable; **anchor on Crossref/PubMed supplement**, planner XHR is best-effort skeleton only. Cadmium/Oxford Abstracts APIs exist but are contract/organizer-gated.
- **Scraping legality** — RESOLVED (§B): do **not** scrape ASCO/ESMO/ASH/AACR planners/DBs (ToS; ESMO names commercial data-mining; ASCO 403s); post-*hiQ* risk is contract breach, not CFAA; login-gated harvesting adds CFAA exposure. Ingest from press/sponsor/registry/supplement instead.
- **Copyright on abstract bodies** — RESOLVED (§B): societies own the copyright; **link-only**, store structured facts + original short summaries; never verbatim, never near-verbatim, never society text into an LLM.
- **Embargo modeling** — RESOLVED (§F): per-abstract-type, not meeting-wide; fail-closed read-side gate; LBA "lift at session start" modeled per abstract; the conservative "suppress-unless-cleared" default is the recommended posture.
- **Starter list / feed routing** — RESOLVED (§A.3): SABCS/ESMO/ASCO → `BC_HRP`; EASL/AASLD → `MASH`; EHA/ASH optional heme-onc.
- **MNPI/securities exposure** — RESOLVED (§B): pre-lift quantitative data must not reach tradeable subscribers; product ToS must disclaim MNPI-for-trading.

### Still need a decision from the user

1. **Phase-1 vs straight-to-structured** — ship Phase-1 narrative-only in ~1 week then Phase-2, or skip to the structured sidecar (5–7 wks before anything ships)? (Recommend phased.)
2. **Oncology-broad scope** — are EHA/ASH (and ASCO GI/GU, AACR) in or out of the **first** build, or BC/MASH-only first? (Recommend BC/MASH-only first.)
3. **Paid data access** — fund a **Cadmium REST contract** and/or **Oxford Abstracts organizer access** for current-year planner data, or accept supplement-route latency + payload gaps on paywalled abstracts? (Recommend accept gaps for now.)
4. **Calendar ownership** — who maintains `congresses.yaml` (dates, `program_live_date`, the per-type embargo timestamps) each cycle? This is hand-curated and is the embargo gate's correctness dependency.
5. **Embargo conservative default sign-off** — confirm "NULL `embargo_at` → suppressed" is acceptable (may delay a few items vs ever leaking a number).
6. **X/KOL coverage** — confirm deferral until a paid X API / social-listening vendor is funded (Phase 3+).
7. **MNPI product ToS** — confirm legal will add the "not for securities trading / no MNPI" subscriber disclaimer before any pre-aggregate congress data is exposed.

---

**New files to create (absolute):** `pharma_ci\app\models\congress.py`, `pharma_ci\app\congress_history.py`, `pharma_ci\app\congress_diff.py`, `pharma_ci\app\congress_feed.py`, `pharma_ci\alembic\versions\0003_add_congress_vertical.py`, `pharma_ci\alembic\versions\000X_add_congress_source_type.py`, `pharma_ci\crawler\congress.py`, `pharma_ci\scripts\congress_config\` (`congresses.yaml`, `congress_sources.csv`, `congress_keyword_terms.txt`, `congress_keyword_rules.csv`, `README.md`), `pharma_ci\scripts\import_congress_config.py`, `pharma_ci\scripts\backfill_connector_congress_abstracts.py`, `pharma_ci\tests\test_congress_diff.py`, `tests\feed-congress-inline-test.mjs`, `src\news\CongressAbstractDiff.tsx`, `src\news\CongressPage.tsx`.

**Mirrored templates (verified real):** `pharma_ci\app\models\trial_change.py`, `pharma_ci\app\trial_diff.py`, `pharma_ci\app\trial_history.py`, `pharma_ci\app\trial_change_feed.py`, `pharma_ci\app\materiality.py`, `pharma_ci\app\llm.py`, `pharma_ci\app\api\feed.py`, `pharma_ci\workers\intelligence_tasks.py`, `pharma_ci\workers\enrich_tasks.py`, `pharma_ci\app\query_builder.py`, `pharma_ci\scripts\import_sources_csv.py`, `pharma_ci\scripts\bc_config\`, `Promote-StagingToProduction.ps1`, `src\news\TrialChangeDiff.tsx`, `tests\feed-trial-change-inline-test.mjs`.

**Two grounding caveats to verify before building:** (a) the public function name/signature in `scripts/set_feed_keyword_terms.py` (importer step 2); (b) whether `ArticleFeed.routing_basis` stores a tab-derived prefix usable by `_surfaced_via_congress_tab` — if not, drop that helper and rely on the `event_type` + host branches. Also confirm the real Alembic head via `alembic heads` for both new revisions' `down_revision`, and the exact off-season disable function in `workers/health_tasks.py`.
