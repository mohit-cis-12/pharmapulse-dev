"""Load the user's master CI bookmark datasheet into the source registry.

Curated + normalized from ``bookmrk.csv``. Each bucket maps to a source kind:

* company PR / IR / news / events, news agencies, regulators, guidelines
  -> ``listing`` sources (the stealth multi-step listing crawl).
* ClinicalTrials.gov queries -> ``clinicaltrials`` sources (public v2 API; no
  scraping). Stored as compact ``?term=...`` URLs the API fetcher parses.

Deliberately EXCLUDED (need official APIs, not scraping — scraping them is
brittle / against ToS): X/Twitter, LinkedIn, Vimeo, iSpot.tv, and Pagescreen
(the user's own screenshot tool).

Idempotent: a URL already present is skipped. Run with:
    python scripts/import_bookmarks.py
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import quote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.source import (  # noqa: E402
    ScrapingMethod,
    Source,
    SourceStatus,
    SourceType,
)

# ── Listing sources: (name, url) ───────────────────────────────────────────────
COMPANIES_MASH = [
    ("Boehringer Ingelheim — Press", "https://www.boehringer-ingelheim.com/press/all-press-releases"),
    ("Echosens — News", "https://www.echosens.com/our-news/"),
    ("Swixx BioPharma — News", "https://www.swixxbiopharma.com/en/news/"),
    ("Resoundant — News", "https://www.resoundant.com/news"),
    ("Madrigal — Press Releases", "https://ir.madrigalpharma.com/news-releases"),
    ("Madrigal — Events", "https://ir.madrigalpharma.com/events-and-presentations"),
    ("Novo Nordisk — Press Releases", "https://www.novonordisk.com/news-and-media/news-and-ir-materials.html"),
    ("Novo Nordisk — Latest News", "https://www.novonordisk.com/news-and-media/latest-news.html"),
    ("Novo Nordisk US — News Archive", "https://www.novonordisk-us.com/media/news-archive.html"),
    ("Akero Therapeutics — News", "https://akerotx.com/"),
    ("Akero Therapeutics — Events", "https://ir.akerotx.com/events-presentations/events"),
    ("Altimmune — Press Releases", "https://ir.altimmune.com/investors/press-releases"),
    ("Altimmune — Events", "https://ir.altimmune.com/investors/events-and-presentations"),
    ("Arrowhead — Newsroom", "https://arrowheadpharma.com/newsroom/"),
    ("Arrowhead — Events", "https://ir.arrowheadpharma.com/events-and-presentations"),
    ("GSK — Press Releases", "https://www.gsk.com/en-gb/media/press-releases/"),
    ("GSK — Media", "https://www.gsk.com/en-gb/media/"),
    ("D&D Pharmatech — Press", "http://www.ddpharmatech.com/en/board/board.php?bo_table=press_en"),
    ("Neuraly — News", "https://www.neuralymed.com/news"),
    ("Eli Lilly — Press Releases", "https://www.lilly.com/news/press-releases"),
    ("Eli Lilly — Webcasts & Presentations", "https://investor.lilly.com/webcasts-and-presentations"),
    ("Hanmi — Press", "https://www.hanmipharm.com/about/investor-relations/press/list.hm"),
    ("Hanmi — IR Events", "https://www.hanmipharm.com/about/investor-relations/ir/event/list.hm"),
    ("Merck — News Releases", "https://www.merck.com/media/news/"),
    ("Merck — Events & Presentations", "https://www.merck.com/investor-relations/events-and-presentations/"),
    ("Inventiva — Press Releases", "https://inventivapharma.com/press-releases/"),
    ("Inventiva — Financial Calendar", "https://inventivapharma.com/investors/financial-calendar/"),
    ("NeuroBo — Press Releases", "https://www.neurobopharma.com/press-releases"),
    ("NeuroBo — Events", "https://www.neurobopharma.com/events-presentations/event-calendar"),
    ("Roche — Media Releases", "https://www.roche.com/media/releases"),
    ("Roche — IR Events", "https://www.roche.com/investors/events"),
    ("89bio — Press Releases", "https://ir.89bio.com/press-releases/"),
    ("89bio — Events", "https://ir.89bio.com/events-and-presentations"),
    ("MetaVia — Press Releases", "https://ir.metaviatx.com/press-releases"),
    ("MetaVia — Events", "https://ir.metaviatx.com/events-presentations/event-calendar"),
    ("Aligos — Press Releases", "https://investor.aligos.com/news-and-media/press-releases"),
    ("Aligos — News Releases", "https://investor.aligos.com/news-and-events/news-releases"),
    ("AstraZeneca — Press Releases", "https://www.astrazeneca.com/media-centre/press-releases.html"),
    ("AstraZeneca — Results & Presentations", "https://www.astrazeneca.com/investor-relations/results-and-presentations.html"),
    ("Corcept — News Releases", "https://ir.corcept.com/news-releases"),
    ("Corcept — Events", "https://ir.corcept.com/events"),
    ("Viking Therapeutics — Press Releases", "https://ir.vikingtherapeutics.com/press-releases"),
    ("Viking Therapeutics — Webcasts", "https://ir.vikingtherapeutics.com/webcasts"),
    ("Alnylam — Press Releases", "https://investors.alnylam.com/press-releases"),
    ("Alnylam — Events", "https://investors.alnylam.com/events"),
    ("Pfizer — Press Releases", "https://www.pfizer.com/newsroom/press-releases"),
    ("Pfizer — Newsroom", "https://www.pfizer.com/newsroom"),
    ("Regeneron — Press Releases", "https://investor.regeneron.com/news/press-releases"),
    ("Regeneron — Events", "https://investor.regeneron.com/events-and-presentations/events-and-recent"),
    ("Sagimet — Events", "https://ir.sagimet.com/events-and-presentations"),
    ("Gilead — Events & Presentations", "https://investors.gilead.com/events-and-presentations/default.aspx"),
    ("Hepion — Events", "https://hepionpharma.com/investors/events/"),
    ("Terns — Events", "https://ir.ternspharma.com/events-and-presentations"),
    ("Ionis — Events", "https://ir.ionis.com/events-and-presentations/upcoming-events"),
    ("OPKO — Events", "https://www.opko.com/news-media/events"),
    ("Gyre Therapeutics — Events", "https://ir.gyretx.com/events-and-presentations/events"),
    ("Innovent — Webcasts & Presentations", "https://investor.innoventbio.com/en/investors/webcasts-and-presentations/"),
]

NEWS_MASH = [
    ("Fierce Biotech", "https://www.fiercebiotech.com/"),
    ("Fierce Pharma", "https://www.fiercepharma.com/"),
    ("Endpoints News", "https://endpts.com/news/"),
    ("BioSpace — Drug Development", "https://www.biospace.com/drug-development"),
    ("BioPharma Dive", "https://www.biopharmadive.com/"),
    ("BusinessWire — Pharmaceutical", "https://www.businesswire.com/newsroom/industry/health/pharmaceutical"),
    ("GlobeNewswire — Steatohepatitis", "https://www.globenewswire.com/en/search/keyword/steatohepatitis?pageSize=10"),
    ("GlobeNewswire — MASH", "https://www.globenewswire.com/en/search/keyword/MASH?pageSize=10"),
    ("FirstWord Pharma", "https://firstwordpharma.com/river/top-stories"),
    ("HCPLive — News", "https://www.hcplive.com/news"),
    ("BioWorld — Steatohepatitis", "https://www.bioworld.com/search?q=Steatohepatitis"),
    ("Stock Titan — Clinical Trials", "https://www.stocktitan.net/news/clinical-trials.html"),
    ("Stock Titan — FDA Approvals", "https://www.stocktitan.net/news/fda-approvals.html"),
]

GUIDELINES_MASH = [
    ("EASL — Clinical Practice Guidelines", "https://easl.eu/publications/clinical-practice-guidelines/"),
    ("AASLD — News", "https://www.aasld.org/aasld-news"),
    ("NICE — Chronic Liver Disease", "https://www.nice.org.uk/guidance/conditions-and-diseases/liver-conditions/chronic-liver-disease"),
    ("Journal of Hepatology — In Press", "https://www.journal-of-hepatology.eu/inpress"),
]

REGULATORY_MASH = [
    ("FDA — Press Announcements", "https://www.fda.gov/news-events/fda-newsroom/press-announcements"),
    ("FDA — What's New Related to Drugs", "https://www.fda.gov/drugs/news-events-human-drugs/whats-new-related-drugs"),
    ("FDA — Notable Approvals", "https://www.fda.gov/drugs/news-events-human-drugs/notable-approvals-drugs"),
    ("EMA — What's New", "https://www.ema.europa.eu/en/news-events/whats-new"),
    ("EMA — News", "https://www.ema.europa.eu/en/news"),
    ("EMA — CHMP", "https://www.ema.europa.eu/en/committees/committee-medicinal-products-human-use-chmp"),
    ("PMDA — Drug Reviews", "https://www.pmda.go.jp/review-services/drug-reviews/about-reviews/p-drugs/0014.html"),
]

# ALD / AUD company press pages: (name, url, feed)
ALD_AUD_PR = [
    ("Clearmind Medicine — News", "https://www.clearmindmedicine.com/news-releases", "AUD"),
    ("DemeRx — Media Releases", "https://www.demerx.com/investors-and-media/media-releases/", "AUD"),
    ("Solvonis Therapeutics — News", "https://solvonis.com/news", "AUD"),
    ("Imbrium Therapeutics — News", "https://www.imbriumthera.com/news/", "AUD"),
    ("Tempero Bio — News", "https://www.temperobio.com/", "AUD"),
    ("Beckley Psytech — Announcements", "https://www.beckleypsytech.com/news/company-announcements", "AUD"),
    ("AtaiBeckley — Press Releases", "https://ir.ataibeckley.com/news-events/press-releases", "AUD"),
    ("Adial Pharmaceuticals — News & Events", "https://www.adial.com/news-events/", "AUD"),
    ("Baseline Therapeutics — News", "https://baseline-tx.com/news/", "AUD"),
    ("BrainsWay — News & Events", "https://www.brainsway.com/news-events/", "AUD"),
]

# ── ClinicalTrials.gov: (name, search term) -> built into ?term= URLs ──────────
CT_MASH = [
    ("Resmetirom", "Resmetirom OR MGL-3196 OR Rezdiffra"),
    ("Efruxifermin", "Efruxifermin OR AKR-001 OR AMG-876 OR EFX"),
    ("Pegozafermin", "Pegozafermin OR BIO-89-100 OR BIO89-100"),
    ("Survodutide", "Survodutide OR BI-456906 OR BI 456906"),
    ("Tirzepatide (MASH)", "Tirzepatide OR Zepbound OR Mounjaro OR LY-3298176"),
    ("Semaglutide (MASH)", "Semaglutide OR Wegovy OR Ozempic OR NN-9931"),
    ("Lanifibranor", "Lanifibranor OR IVA-337"),
    ("Retatrutide", "Retatrutide OR LY-3437943"),
    ("VK2809", "VK2809 OR VK-2809 OR MB-07811"),
    ("Rencofilstat", "Rencofilstat OR CRV-431"),
    ("Efocipegtrutide", "Efocipegtrutide OR HM15211"),
    ("Pemvidutide (MASH)", "Pemvidutide OR ALT-801"),
    ("Efinopegdutide", "Efinopegdutide OR MK-6024 OR HM12525A"),
    ("Miricorilant", "Miricorilant OR CORT118335"),
    ("Denifanstat", "Denifanstat OR TVB-2640 OR ASC-40"),
    ("TERN-501 / TERN-101", "TERN-501 OR TERN-101"),
    ("BOS-580", "BOS-580 OR BOS580"),
    ("Cilofexor + Firsocostat", "Cilofexor OR Firsocostat OR GS-9674 OR GS-0976"),
    ("AZD2693", "AZD2693 OR ION839"),
    ("Mazdutide (MASH)", "Mazdutide OR IBI-362 OR LY-3305677"),
    ("GSK4532990 / ARO-HSD", "GSK4532990 OR ARO-HSD"),
    ("Icosabutate", "Icosabutate OR NST-4016 OR PRC-4016"),
    ("Rapirosiran / ALN-HSD", "Rapirosiran OR ALN-HSD"),
    ("ALN-PNP", "ALN-PNP"),
    ("ALN-CIDEB", "ALN-CIDEB"),
    ("J2H-1702", "J2H-1702"),
    ("AZD5004 / ECC5004", "AZD5004 OR ECC5004"),
    ("OPK-88006", "OPK-88006"),
    ("ZSP1601", "ZSP1601"),
    ("Leronlimab", "Leronlimab OR PRO-140 OR Vyrologix"),
]

# ALD / AUD trials: (name, term, feed)
CT_ALD_AUD = [
    ("ALD — Alcohol-Associated Liver Disease", "Alcoholic Hepatitis OR Alcohol-Associated Liver Disease OR Alcoholic Liver Disease", "ALD"),
    ("AUD — Alcohol Use Disorder", "Alcohol Use Disorder OR Alcohol Dependence OR Alcohol Abuse", "AUD"),
    ("AZD2389 (ALD)", "AZD2389", "ALD"),
    ("Pemvidutide (ALD)", "Pemvidutide OR ALT-801", "ALD"),
    ("Sunobinop (AUD)", "Sunobinop OR IMB-115 OR V117957", "AUD"),
    ("AD04 (AUD)", "AD04 OR AD-04", "AUD"),
    ("BPL-003 (AUD)", "BPL-003", "AUD"),
    ("CMND-100 (AUD)", "CMND-100", "AUD"),
    ("DMX-1001 / noribogaine (AUD)", "DMX-1001 OR noribogaine", "AUD"),
    ("PT150 (AUD)", "PT150 OR PT-150", "AUD"),
    ("TMP-301 (AUD)", "TMP-301", "AUD"),
    ("SVN-001 / SVN-002 (AUD)", "SVN-001 OR SVN-002", "AUD"),
]


def _ct_url(term: str) -> str:
    return f"https://clinicaltrials.gov/search?term={quote(term)}"


# URLs already queued this run — guards against the same trial term appearing in
# two feeds (e.g. Pemvidutide in both MASH and ALD), which would violate the
# unique constraint and roll back the whole batch.
_seen: set[str] = set()


def _add(db, *, name, url, stype, trust, feed, kind, recency, force_browser=False):
    if url in _seen:
        return 0
    _seen.add(url)
    if db.execute(select(Source.id).where(Source.url == url).limit(1)).scalar_one_or_none():
        return 0
    cfg = {"mode": "auto", "recency_hours": recency, "kind": kind}
    if feed:
        cfg["feed_key"] = feed
    if force_browser:
        cfg["force_browser"] = True
    db.add(Source(
        name=name,
        url=url,
        source_type=stype,
        scraping_method=ScrapingMethod.scrapy,
        status=SourceStatus.active,
        trust_score=trust,
        therapy_areas=[feed] if feed else None,
        crawl_frequency_minutes=30,
        rate_limit_per_minute=6,
        respect_robots_txt=True,
        crawl_batch_group=f"bm_{kind}",
        scrapegraph_config=cfg,
    ))
    return 1


def seed() -> None:
    n = 0
    with SessionLocal() as db:
        for name, url in COMPANIES_MASH:
            n += _add(db, name=name, url=url, stype=SourceType.company, trust=8, feed="MASH", kind="listing", recency=72)
        for name, url in NEWS_MASH:
            n += _add(db, name=name, url=url, stype=SourceType.news, trust=6, feed="MASH", kind="listing", recency=72)
        for name, url in GUIDELINES_MASH:
            n += _add(db, name=name, url=url, stype=SourceType.news, trust=7, feed="MASH", kind="listing", recency=168)
        for name, url in REGULATORY_MASH:
            n += _add(db, name=name, url=url, stype=SourceType.regulator, trust=10, feed="MASH", kind="listing", recency=168)
        for name, url, feed in ALD_AUD_PR:
            n += _add(db, name=name, url=url, stype=SourceType.company, trust=8, feed=feed, kind="listing", recency=72)
        for name, term in CT_MASH:
            n += _add(db, name=f"CT — {name}", url=_ct_url(term), stype=SourceType.clinical, trust=9, feed="MASH", kind="clinicaltrials", recency=168)
        for name, term, feed in CT_ALD_AUD:
            n += _add(db, name=f"CT — {name}", url=_ct_url(term), stype=SourceType.clinical, trust=9, feed=feed, kind="clinicaltrials", recency=168)
        db.commit()
    print(f"import_bookmarks: inserted {n} new source(s).")


if __name__ == "__main__":
    seed()
