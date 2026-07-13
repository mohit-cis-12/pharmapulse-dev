"""Regression tests for URL canonicalisation — the URL-level dedup key.

Query-string variance was forking ONE story into TWO feed rows: a CT.gov study
reached with the search context (``?term=…&aggFilters=…``), a PubMed article with
its RSS stamps (``?utm_…&fc=…&ff=…&v=…``), and Google-Alert redirects differing
only in their ``cd=`` bookkeeping param.
"""
from crawler.spiders.base_spider import normalize_url, url_hash


def _same(a: str, b: str) -> bool:
    return url_hash(a) == url_hash(b)


def test_ctgov_study_ignores_search_context():
    assert _same(
        "https://clinicaltrials.gov/study/NCT05768139",
        "https://clinicaltrials.gov/study/NCT05768139?term=%22Capivasertib%22&aggFilters=studyType:int",
    )


def test_pubmed_article_ignores_rss_stamps():
    assert _same(
        "https://pubmed.ncbi.nlm.nih.gov/42411075/",
        "https://pubmed.ncbi.nlm.nih.gov/42411075/?utm_source=Other&utm_medium=rss&fc=20231123071207&ff=20260707074136&v=2.20.0",
    )


def test_google_redirect_unwrapped_and_stamps_ignored():
    assert _same(
        "https://www.google.com/url?rct=j&sa=t&url=https://www.researchgate.net/figure/x_404219628&cd=AAA&usg=Z",
        "https://www.google.com/url?rct=j&sa=t&url=https://www.researchgate.net/figure/x_404219628&cd=BBB&usg=Z",
    )
    # ...and unwraps to the real target, not the wrapper
    assert "researchgate.net" in normalize_url(
        "https://www.google.com/url?sa=t&url=https://www.researchgate.net/figure/x&cd=1")


def test_www_and_trailing_slash_normalised():
    assert _same("https://www.ajmc.com/view/abc", "https://ajmc.com/view/abc")
    assert _same("https://x.com/a/", "https://x.com/a")


# --- must NOT over-collapse distinct resources -------------------------------
def test_distinct_studies_and_articles_stay_distinct():
    assert not _same(
        "https://clinicaltrials.gov/study/NCT05768139",
        "https://clinicaltrials.gov/study/NCT07368998")
    assert not _same(
        "https://pubmed.ncbi.nlm.nih.gov/42411075/",
        "https://pubmed.ncbi.nlm.nih.gov/42411076/")


def test_registry_search_pages_stay_distinct():
    # SOURCE urls are search pages — their query IS their identity.
    assert not _same(
        "https://clinicaltrials.gov/search?cond=breast",
        "https://clinicaltrials.gov/search?cond=alcohol")
    assert not _same(
        "https://pubmed.ncbi.nlm.nih.gov/?term=breast",
        "https://pubmed.ncbi.nlm.nih.gov/?term=mash")


def test_meaningful_query_param_preserved():
    assert not _same("https://site.com/a?id=1", "https://site.com/a?id=2")
