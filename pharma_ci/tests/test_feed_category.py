"""derive_feed_category — the reader-facing feed-category classifier.

Pure-function tests (no DB): assert every reachable branch of the fixed
precedence lands an article in the right bucket, and that the 'news' fallback
catches the unclassifiable so a category filter can never silently hide an item.
"""
from app.materiality import FEED_CATEGORY_VALUES, derive_feed_category as cat


def test_every_output_is_a_known_bucket():
    samples = [
        ("https://clinicaltrials.gov/study/NCT01", None, "trial_update", None, "clinical"),
        ("https://www.sec.gov/x.htm", None, "filing", None, "company"),
        ("https://pubmed.ncbi.nlm.nih.gov/123", None, "news", None, "clinical"),
        ("https://www.fda.gov/x", None, "news", "regulatory_approval", "regulator"),
        ("https://www.prnewswire.com/x", None, "news", None, "news"),
        ("https://ir.arvinas.com/press", None, "news", None, "investor"),
        ("https://example.com/x", None, "news", None, None),
    ]
    for args in samples:
        assert cat(*args) in FEED_CATEGORY_VALUES


def test_clinical_trials():
    assert cat("https://clinicaltrials.gov/study/NCT04", content_type="trial_update") == "clinical_trial"
    # Host wins even when content_type was not (yet) derived.
    assert cat("https://clinicaltrials.gov/study/NCT04") == "clinical_trial"
    assert cat("https://www.clinicaltrialsregister.eu/ctr-search/x") == "clinical_trial"


def test_sec_filing():
    assert cat("https://www.sec.gov/Archives/edgar/x.htm", content_type="filing") == "filing"
    assert cat("https://www.sec.gov/cgi-bin/browse-edgar") == "filing"


def test_pubmed_and_literature():
    assert cat("https://pubmed.ncbi.nlm.nih.gov/39999999/") == "pubmed"
    assert cat("https://www.nature.com/articles/x") == "pubmed"
    assert cat("https://www.nejm.org/doi/full/x") == "pubmed"
    # A 'clinical' source that is neither CT.gov nor a known literature host is
    # still registry/literature-class -> the Science:PubMed bucket.
    assert cat("https://someregistry.example/x", source_type="clinical") == "pubmed"


def test_regulatory():
    assert cat("https://www.fda.gov/news-events/press-announcements/x", source_type="regulator") == "regulatory"
    assert cat("https://www.ema.europa.eu/en/news/x") == "regulatory"
    assert cat("https://www.accessdata.fda.gov/scripts/cder/daf/") == "regulatory"


def test_newswire_distributors():
    for host in ("prnewswire.com", "globenewswire.com", "businesswire.com", "accesswire.com"):
        assert cat(f"https://www.{host}/news-releases/x") == "newswire", host


def test_company_pr():
    # IR subdomain (no source_type needed).
    assert cat("https://ir.arvinas.com/news-releases/x") == "company_pr"
    # source_type from the Source row.
    assert cat("https://www.novartis.com/news/x", source_type="company") == "company_pr"
    assert cat("https://www.novonordisk.com/x", source_type="investor") == "company_pr"
    # Publisher-name marker for a company media centre.
    assert cat(
        "https://www.astrazeneca.com/media-centre/press-releases.html",
        publisher="Press Releases - AstraZeneca",
    ) == "company_pr"


def test_conferences():
    assert cat("https://heygen.example/live", content_type="event_capture") == "conference"
    assert cat("https://x.example/y", event_type="medical_congress") == "conference"
    assert cat("https://x.example/y", event_type="investor_conference") == "conference"
    assert cat("https://x.example/y", event_type="kol_webinar") == "conference"


def test_news_fallback_is_safe():
    assert cat("https://www.fiercepharma.com/x") == "news"          # trade press
    assert cat("https://news.google.com/articles/x") == "news"      # 'news' subdomain must NOT read as company PR
    assert cat("https://news.bloomberg.com/x") == "news"
    assert cat(None) == "news"                                      # unclassifiable -> safe default
    assert cat("") == "news"


def test_host_matching_is_label_boundary_not_substring():
    # Trade outlets whose host merely CONTAINS a bucket token must NOT be pulled
    # into a hideable distributor/registry/regulator bucket (review finding #1/#2).
    assert cat("https://www.bionewswire.com/x") == "news"     # not 'newswire'
    assert cat("https://technewswire.com/x") == "news"
    assert cat("https://signature.com/x") == "news"           # not 'pubmed' (nature.com)
    assert cat("https://www.medicanada.ca/x") == "news"       # not 'regulatory' (canada.ca)
    # Real distributor / registry / regulator hosts (and their www) still match.
    assert cat("https://www.prnewswire.com/x") == "newswire"
    assert cat("https://www.nature.com/x") == "pubmed"
    assert cat("https://www.fda.gov/x") == "regulatory"
    assert cat("https://www.clinicaltrials.gov/study/NCT1") == "clinical_trial"


def test_ir_subdomain_matches_any_label():
    # www-prefixed IR / newsroom hosts classify as company_pr (review finding #3).
    assert cat("https://www.ir.pfizer.com/news/x") == "company_pr"
    assert cat("https://www.investor.merck.com/x") == "company_pr"
    assert cat("https://www.newsroom.lilly.com/x") == "company_pr"
    assert cat("https://ir.arvinas.com/x") == "company_pr"     # bare form still works
    # A host that only contains 'ir' inside a longer label is NOT company_pr.
    assert cat("https://irving.com/x") == "news"


def test_precedence():
    # A clinical-source CT.gov row is a trial update, not literature.
    assert cat("https://clinicaltrials.gov/study/NCT9", source_type="clinical") == "clinical_trial"
    # A live capture stays a conference even if hosted on a regulator page.
    assert cat("https://www.fda.gov/x", content_type="event_capture") == "conference"
    # SEC filing beats a 'company' source_type.
    assert cat("https://www.sec.gov/x", source_type="company", content_type="filing") == "filing"
