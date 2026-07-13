"""Onboard the analyst "daily monitoring" source checklist that wasn't already registered.

Audited against the live ``sources`` table first — the major Western publishers, registries and
agencies (ClinicalTrials.gov, PubMed, FDA, EMA, Fierce, Endpoints, BioSpace, OncLive, the
newswires, …) already exist, so this only adds the ~missing set, concentrated in the regional
gap (APAC / China / Japan / Korea), extra trial registries and a few agencies.

Scoped to ALL enabled indications (general monitoring); content routing decides feed placement,
so these surface in the Breast Cancer feed when an article is about a tracked BC drug/topic.

Idempotent: a source is inserted only if its URL isn't already present. ``notes`` records the
honest per-source caveat (registries need a registry-specific parser to extract trials; CJK sites
need translation; a couple are paid/subscriber-only) so the Source Manager shows why one is
degraded rather than looking silently broken.

Run:  python scripts/seed_monitoring_sources.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.source import (  # noqa: E402
    ScrapingMethod,
    Source,
    SourceStatus,
    SourceType,
)

ALL = ["BC_HRP", "MASH", "AUD", "ALD"]  # general monitoring — content routing places by content

# (name, url, source_type, trust, therapy_areas, recency_hours, notes)
_SOURCES: list[tuple[str, str, SourceType, int, list[str], int, str]] = [
    # ── General US / EU ──────────────────────────────────────────────────────────────────────
    ("BiopharmCatalyst — Catalyst Calendar", "https://www.biopharmcatalyst.com/", SourceType.news, 7, ALL, 72,
     "FDA/PDUFA catalyst calendar; JS-heavy — stealth fetcher escalates to browser."),
    ("European Commission — Public Health", "https://health.ec.europa.eu/index_en", SourceType.regulator, 8, ALL, 168,
     "EU Commission health/regulatory (Union approvals follow CHMP opinions)."),
    ("WHO ICTRP — Trial Search", "https://trialsearch.who.int/", SourceType.clinical, 8, ALL, 336,
     "Trial registry — NEEDS a registry-specific parser to extract trials (generic scrape yields the search shell)."),
    ("EU Clinical Trials Register (EudraCT)", "https://www.clinicaltrialsregister.eu/ctr-search/search", SourceType.clinical, 8, ALL, 336,
     "EU trial registry (legacy) — NEEDS a parser like crawler/clinicaltrials.py has for CT.gov."),
    ("EU CTIS — Clinical Trials", "https://euclinicaltrials.eu/search-for-clinical-trials/?lang=en", SourceType.clinical, 8, ALL, 336,
     "EU CTIS registry (new) — NEEDS a parser; JS-rendered."),
    # ── APAC ─────────────────────────────────────────────────────────────────────────────────
    ("Biopharma APAC", "https://biopharmaapac.com/", SourceType.news, 6, ALL, 168, "APAC pharma/biotech news."),
    ("BioSpectrum Asia", "https://www.biospectrumasia.com/", SourceType.news, 6, ALL, 168, "APAC pharma news."),
    ("The Pharma Letter — Asia Pacific", "https://www.thepharmaletter.com/asia-pacific", SourceType.news, 6, ALL, 168,
     "May be partly paywalled — headlines/snippets only."),
    ("Pharma Focus Asia — Press Releases", "https://www.pharmafocusasia.com/pressreleases", SourceType.news, 6, ALL, 168,
     "APAC press releases."),
    # ── China ────────────────────────────────────────────────────────────────────────────────
    ("Pharma China Online", "http://www.pharmachinaonline.com/", SourceType.news, 6, ALL, 336,
     "PAID / subscriber-only — scrape cannot read article bodies; needs a subscription/manual feed."),
    ("Healthcare Asia Magazine", "https://healthcareasiamagazine.com/", SourceType.news, 6, ALL, 168, "APAC/China healthcare news."),
    ("CCNTA — China", "https://www.ccnta.cn/", SourceType.news, 6, ALL, 336, "Chinese-language — NEEDS translation to route/enrich."),
    ("Insight — China Pharma (flcube)", "https://flcube.com/", SourceType.news, 6, ALL, 336,
     "China innovative-drug intelligence — Chinese; NEEDS translation."),
    ("CninMed — China Innovative Drugs (EN)", "https://cninmed.com/en/", SourceType.news, 7, ALL, 336, "China drug updates, English edition."),
    ("ChiCTR — China Trial Registry (EN)", "https://www.chictr.org.cn/searchprojEN.html", SourceType.clinical, 7, ALL, 336,
     "China trial registry (English search) — NEEDS a parser."),
    # ── Japan ────────────────────────────────────────────────────────────────────────────────
    ("JRCT — Japan Trial Registry", "https://jrct.mhlw.go.jp/", SourceType.clinical, 7, ALL, 336, "Japan trial registry — NEEDS a parser."),
    ("MHLW — Japan Health Ministry", "https://www.mhlw.go.jp/index.html", SourceType.regulator, 7, ALL, 336,
     "Japanese-language regulator — NEEDS translation."),
    # ── Korea ────────────────────────────────────────────────────────────────────────────────
    ("Chosun Biz (EN)", "https://biz.chosun.com/en/", SourceType.news, 6, ALL, 168, "Korea business/pharma, English edition."),
    ("Korea Biomed", "https://www.koreabiomed.com/", SourceType.news, 7, ALL, 168, "Korea biomedical news (English)."),
    ("Pharm EDaily — Korea", "https://pharm.edaily.co.kr/", SourceType.news, 6, ALL, 336, "Korean-language — NEEDS translation."),
    ("Bokuen News — Korea", "http://www.bokuennews.com/", SourceType.news, 6, ALL, 336, "Korean pharma news — NEEDS translation."),
    ("CRIS — Korea Trial Registry", "https://cris.nih.go.kr/cris/search/listDetail.do", SourceType.clinical, 7, ALL, 336,
     "Korea trial registry — NEEDS a parser."),
    ("KONECT KHUB — Korea Research Hub", "https://khub.konect.or.kr/", SourceType.clinical, 6, ALL, 336, "Korea clinical-research hub."),
    ("MFDS — Korea Regulator", "https://www.mfds.go.kr/index.do", SourceType.regulator, 7, ALL, 336,
     "Korean-language regulator — NEEDS translation."),
]


def seed() -> None:
    inserted, skipped = 0, 0
    with SessionLocal() as db:
        for name, url, stype, trust, areas, recency, notes in _SOURCES:
            exists = db.execute(
                select(Source.id).where(Source.url == url).limit(1)
            ).scalar_one_or_none()
            if exists is not None:
                skipped += 1
                continue
            db.add(Source(
                name=name,
                url=url,
                source_type=stype,
                scraping_method=ScrapingMethod.scrapy,
                status=SourceStatus.active,
                trust_score=trust,
                therapy_areas=areas,
                crawl_frequency_minutes=360,
                rate_limit_per_minute=6,
                respect_robots_txt=True,
                crawl_batch_group="intl_monitoring",
                scrapegraph_config={"mode": "auto", "feed_key": "BC_HRP", "recency_hours": recency},
                notes=notes,
            ))
            inserted += 1
        db.commit()
    print(f"seed_monitoring_sources: inserted {inserted} new source(s), skipped {skipped} existing.")


if __name__ == "__main__":
    seed()
