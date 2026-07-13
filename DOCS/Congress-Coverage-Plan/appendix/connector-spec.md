# FULL SPEC — `pharma_ci/crawler/congress.py`

The license-clean Crossref/PubMed supplement harvester is the backbone; the per-vendor program scraper is a ToS-guarded, mostly-skipped overlay; registration is **zero-touch on dispatch** (URL-predicate routing in `run_listing_crawl`, exactly like `clinicaltrials.py`/`pubmed.py`/`openfda.py`) plus a **seasonal window guard** that solves the off-season `consecutive_failures>=5 → failed` trap (`crawl_tasks.py:299`).

Everything below mirrors verified real idioms: the candidate dict `{url, title, published, body?}` (`openfda.py:74-79`), URL-predicate `is_*_url` (`clinicaltrials.py:37-42`), `parse_qs(urlparse(...).query)` param extraction (`pubmed.py:44-47`), server-side recency cutoff via `datetime.now(timezone.utc) - timedelta(hours=recency_hours)` (`clinicaltrials.py:70-73`), `httpx.get(..., timeout=_TIMEOUT, headers={"Accept":"application/json"})` + `raise_for_status()`, and `auth_config`/`scrapegraph_config` JSONB config (`source.py:90,95`).

---

## Part 0 — Module header, imports, constants

```python
# pharma_ci/crawler/congress.py
"""Congress ingestion — license-clean journal-supplement harvester (backbone) +
a ToS-guarded, mostly-skipped per-vendor program-scraper overlay.

Mirrors crawler/clinicaltrials.py / pubmed.py / openfda.py: a Source whose URL
points at the Crossref REST API (or a tracked congress planner) is detected by a
URL predicate in crawler.spiders.listing_spider.run_listing_crawl and routed here
instead of being stealth-scraped. Each item becomes a candidate dict
``{url, title, published, body}`` that flows through the unchanged
dedup -> filter -> enrich -> feed pipeline.

WHY a supplement harvester is the backbone (see congress-plan-v2-appendix Sec A/B):
none of the 11 society planners/abstract-DBs is anonymously machine-readable, and
all are ToS-hostile (ESMO names "commercial data mining"; ASCO 403-blocks bots;
ASH bans piping abstracts to AI tools). The one durable, login-free, license-clean
machine surface common to every society is the **journal supplement, reachable via
the Crossref REST API + PubMed/EuropePMC** — clean DOIs, titles, authors,
affiliations, abstract bodies. This module polls that, keyed by the supplement
ISSN + publication year + the congress's container/supplement filter.

The per-vendor program scraper (Sec 2) is best-effort SESSION-SKELETON ONLY and is
HARD-SKIPPED for ASCO / AACR / and any closed-SPA planner per the Sec B redlines.
It never carries quantitative results and never feeds society abstract text to an LLM.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urljoin, urlparse

import httpx

logger = logging.getLogger(__name__)

# --- Backbone API endpoints (license-clean) ---------------------------------
_CROSSREF = "https://api.crossref.org/works"
_EUROPEPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
_TIMEOUT = 25.0
# Crossref asks for a mailto in the User-Agent / ?mailto= for the "polite pool"
# (faster, higher rate limit). Reuse the platform contact; no key required.
_POLITE_MAILTO = "ci@pharmapulse.local"
_UA = f"PharmaPulseCI/1.0 (mailto:{_POLITE_MAILTO})"
_HEADERS = {"Accept": "application/json", "User-Agent": _UA}

# --- Per-congress supplement ISSN map (Sec A.3 dossiers) --------------------
# meeting_code prefix -> the journal supplement ISSN(s) carrying that congress's
# abstracts. Keyed by prefix so ASCO2026 / ASCO2027 both resolve to JCO. The
# read side keys abstracts off the DOI Crossref returns.
_SUPPLEMENT_ISSN: dict[str, tuple[str, ...]] = {
    "ESMO":  ("0923-7534", "1569-8041"),   # Annals of Oncology
    "ASCO":  ("0732-183X", "1527-7755"),   # Journal of Clinical Oncology
    "ASH":   ("0006-4971", "1528-0020"),   # Blood
    "EHA":   ("2572-9241",),               # HemaSphere (open access)
    "EASL":  ("0168-8278", "1600-0641"),   # Journal of Hepatology
    "ILC":   ("0168-8278", "1600-0641"),   # EASL Int'l Liver Congress -> J Hepatology
    "AASLD": ("0270-9139", "1527-3350"),   # Hepatology
    "TLM":   ("0270-9139", "1527-3350"),   # The Liver Meeting -> Hepatology
    "SABCS": ("1078-0432", "1557-3265"),   # Clinical Cancer Research (online-only suppl)
    "AACR":  ("1078-0432", "1557-3265"),   # Cancer Research / CCR
}

# Congress hosts we will detect for the (best-effort, ToS-guarded) program scraper.
# These mirror materiality._CONGRESS_HOSTS but are scoped to the two vendors that
# are *server-rendered and ToS-permissible* (Confex sitemap; ESMO AEM HTML).
_CONFEX_HOSTS = ("confex.com",)                 # ASH, EHA — action=sitemap is parseable
_ESMO_AEM_HOSTS = ("esmo.org",)                 # AEM server-rendered program skeleton
# HARD legal redline (Sec B.1 #3): NEVER scrape these. Detected only so we can
# log-and-skip if one is ever mis-onboarded as a planner source.
_SCRAPE_FORBIDDEN_HOSTS = (
    "asco.org", "meetings.asco.org", "meetinglibrary.asco.org", "ascopubs.org",
    "aacr.org", "abstractsonline.com", "cattendee.abstractsonline.com",
    "multilearning.com", "m-anage.com", "conference2web.com", "planion.com",
)
```

---

## Part 1 — The Crossref/PubMed journal-supplement harvester (the backbone)

### 1a. URL predicate + the supplement-ISSN resolver

A congress supplement Source is bookmarked as a Crossref query URL (e.g. `https://api.crossref.org/works?meeting=ESMO2026&issn=0923-7534`). The predicate mirrors `is_clinicaltrials_url` (`clinicaltrials.py:37-42`).

```python
def is_congress_url(url: str) -> bool:
    """True for a congress supplement (Crossref/EuropePMC) source, OR a tracked,
    ToS-permissible congress planner host (Confex / ESMO AEM). Mirrors
    is_clinicaltrials_url / is_pubmed_url. Returns False (so the URL falls through
    to the normal scrape path) for anything else."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return False
    if "api.crossref.org" in host or "ebi.ac.uk" in host:
        return True
    if any(h in host for h in _CONFEX_HOSTS) or any(h in host for h in _ESMO_AEM_HOSTS):
        return True
    return False


def _meeting_code_of(qs: dict) -> str:
    """The bookmark carries ?meeting=ESMO2026 (or ?mc= / ?q=). Used both as the
    candidate-title prefix and to resolve the supplement ISSN + DOI prefix."""
    return (qs.get("meeting") or qs.get("mc") or qs.get("q") or [""])[0].strip()


def _issns_for(meeting_code: str, qs: dict) -> list[str]:
    """Explicit ?issn= wins; else resolve by the alpha prefix of the meeting_code
    (ESMO2026 -> ESMO -> Annals of Oncology). Returns [] if unresolved (the
    harvester then no-ops rather than issuing an unfiltered Crossref scan)."""
    if qs.get("issn"):
        return [i.strip() for i in qs["issn"] if i.strip()]
    m = re.match(r"^[A-Za-z]+", meeting_code or "")
    prefix = (m.group(0).upper() if m else "")
    return list(_SUPPLEMENT_ISSN.get(prefix, ()))
```

### 1b. The real Crossref REST query

This is the load-bearing query the spec asks for. Crossref's `/works` endpoint filters by **ISSN**, **from-publication-date**, and a **container/supplement** constraint, sorted newest-first, with cursor support. The supplement is identified by `container-title` (the journal) plus the conference-supplement signal (`type:journal-article` within a supplement issue, or the meeting token in `query.bibliographic`).

```python
def _crossref_query(
    issns: list[str],
    meeting_code: str,
    *,
    from_pub_date: str,
    rows: int,
    cursor: str = "*",
) -> dict:
    """Build the Crossref /works params. This is the canonical supplement query:
        - filter=issn:<ISSN>,from-pub-date:<YYYY-MM-DD>,type:journal-article
        - query.bibliographic=<meeting token>   (e.g. "ESMO 2026" — narrows the
          supplement issue to THIS congress's abstract block within the journal)
        - select trims the payload to the fields we persist
        - sort=published / order=desc            (newest abstracts first)
        - cursor=*                               (deep paging; Crossref's only
          reliable >1000-row pager)
    """
    # Comma-separated filter; multiple ISSNs are OR'd by repeating issn: keys.
    filt = ["from-pub-date:" + from_pub_date, "type:journal-article"]
    filt += [f"issn:{i}" for i in issns]
    # Meeting token: "ESMO2026" -> "ESMO 2026" so Crossref's term index matches
    # the supplement title block ("Abstracts of the ESMO Congress 2026").
    m = re.match(r"^([A-Za-z]+)\s*([0-9]{4})?$", meeting_code or "")
    bib = meeting_code
    if m and m.group(2):
        bib = f"{m.group(1)} {m.group(2)}"
    return {
        "filter": ",".join(filt),
        "query.bibliographic": bib,
        "select": (
            "DOI,title,container-title,author,published,published-print,"
            "published-online,page,article-number,abstract,subject,ISSN"
        ),
        "sort": "published",
        "order": "desc",
        "rows": str(rows),
        "cursor": cursor,
        "mailto": _POLITE_MAILTO,
    }
```

### 1c. abstract_number / session-code extraction

Congress abstracts in supplements expose the abstract number through Crossref's `article-number` and `page` fields, and the session code (LBA4, GS1-05, Abstract 1003) inside the `title` / `abstract`. This is the analogue of `clinicaltrials.py`'s NCT extraction — it produces the `meeting_code+abstract_number` identity that the Phase-2 `CongressAbstract` keys on (and the `uq_congress_abstract` constraint in the appendix Sec C).

```python
# Late-breaker / general / poster session codes seen across the 7 dossiers:
#   ESMO "LBA4", "1003O", "245P"; SABCS "GS1-05", "PD7-02"; ASCO "Abstract 1003";
#   ASH "LBA-1"; EASL "OS-001"/"FRI-123"; AASLD "5012".
_SESSION_CODE_RE = re.compile(
    r"\b("
    r"LBA[-\s]?\d+"                # ESMO/ASH late-breakers: LBA4, LBA-1
    r"|GS\d+-\d+|PD\d+-\d+|P\d+-\d+-\d+"   # SABCS: GS1-05, PD7-02, P1-02-03
    r"|\d+[OPMTD]\b"              # ESMO oral/poster suffixes: 1003O, 245P, 88MO
    r"|OS-\d+|FRI-\d+|SAT-\d+|THU-\d+|WED-\d+"   # EASL session-day codes
    r"|Abstract\s+\d+"           # ASCO/AASLD numeric
    r")\b",
    re.IGNORECASE,
)
_NCT_RE = re.compile(r"\bNCT\d{8}\b", re.IGNORECASE)   # reuse CT.gov join key


def _extract_abstract_number(item: dict) -> str | None:
    """Crossref 'article-number' is the supplement's abstract number when present;
    else parse it from the page range ('e15012-e15012' -> 'e15012') or a session
    code in the title. Returns the stable per-abstract id for the
    meeting_code+abstract_number identity. None if nothing reliable found."""
    art = item.get("article-number")
    if isinstance(art, list):
        art = art[0] if art else None
    if art:
        return str(art).strip()
    page = (item.get("page") or "").strip()
    if page:
        return page.split("-")[0].strip() or None
    code = _extract_session_code(item)
    return code


def _extract_session_code(item: dict) -> str | None:
    """LBA4 / GS1-05 / 'Abstract 1003' from the title or abstract text."""
    hay = " ".join(
        (item.get("title") or []) + ([item.get("abstract")] if item.get("abstract") else [])
    )
    m = _SESSION_CODE_RE.search(hay)
    return m.group(1).replace("  ", " ").strip() if m else None


def _is_late_breaker(item: dict) -> bool:
    code = (_extract_session_code(item) or "")
    return code.upper().startswith("LBA")


def _published_dt(item: dict) -> datetime | None:
    """Crossref date-parts -> tz-aware UTC datetime, preferring online over print.
    Mirrors the .replace(tzinfo=timezone.utc) convention of every other connector."""
    for key in ("published-online", "published", "published-print"):
        parts = ((item.get(key) or {}).get("date-parts") or [[]])
        if parts and parts[0]:
            y = parts[0][0]
            mo = parts[0][1] if len(parts[0]) > 1 else 1
            d = parts[0][2] if len(parts[0]) > 2 else 1
            try:
                return datetime(int(y), int(mo), int(d), tzinfo=timezone.utc)
            except (ValueError, TypeError):
                continue
    return None
```

### 1d. The harvester + DOI-keyed dedup → candidate dict

Emits the exact `{url, title, published, body}` dict shape (`openfda.py:74-79`). DOI is the dedup key (the appendix Sec A.2 #4: "key off DOI as primary"). The `body` carries the Crossref-supplied abstract text **only when Crossref itself returns it** — Crossref abstracts are publisher-deposited metadata, license-clean to relay; we never scrape the society DB (Sec B.1 #5/#7).

```python
def fetch_congress_supplement(
    search_url: str,
    recency_hours: int = 168,
    max_results: int = 100,
    *,
    auth_config: dict | None = None,
) -> list[dict]:
    """Backbone harvester. Poll Crossref for the congress's journal-supplement
    abstracts published inside the recency window, DOI-deduped.

    Each item: ``{url, title, published, body}`` where:
        url       -> https://doi.org/<DOI>   (canonical, link-only per Sec B)
        title     -> "[<MEETING> <session_code>] <abstract title>"
        published -> supplement publication datetime (UTC, tz-aware)
        body      -> Crossref-deposited abstract text + parsed identifiers
                     (meeting_code / abstract_number / NCT) for the downstream
                     congress_history extractor; '' when Crossref returns none.

    Raises on a hard Crossref failure so crawl_source can mark the source degraded
    (same contract as fetch_recent_trials). Returns [] for an unresolved ISSN."""
    qs = parse_qs(urlparse(search_url).query)
    meeting_code = _meeting_code_of(qs)
    issns = _issns_for(meeting_code, qs)
    if not issns:
        logger.info("congress: no supplement ISSN for %r — skipping", meeting_code)
        return []

    from_pub_date = (
        datetime.now(timezone.utc) - timedelta(hours=recency_hours)
    ).strftime("%Y-%m-%d")

    seen_dois: set[str] = set()
    out: list[dict] = []
    cursor = "*"
    page_rows = min(max_results, 100)        # Crossref page cap is 1000; 100 is polite

    while len(out) < max_results:
        params = _crossref_query(
            issns, meeting_code, from_pub_date=from_pub_date,
            rows=page_rows, cursor=cursor,
        )
        resp = httpx.get(_CROSSREF, params=params, timeout=_TIMEOUT, headers=_HEADERS)
        resp.raise_for_status()
        msg = (resp.json() or {}).get("message", {})
        items = msg.get("items", []) or []
        if not items:
            break

        for it in items:
            doi = (it.get("DOI") or "").strip().lower()
            if not doi or doi in seen_dois:        # DOI-keyed dedup
                continue
            seen_dois.add(doi)
            titles = it.get("title") or []
            title = (titles[0] if titles else "").strip()
            if not title:
                continue
            abstract_number = _extract_abstract_number(it)
            session_code = _extract_session_code(it)
            nct = (_NCT_RE.search(it.get("abstract") or title) or [None])
            nct = nct.group(0).upper() if hasattr(nct, "group") else None
            prefix = f"[{meeting_code}{(' ' + session_code) if session_code else ''}]"
            # Crossref abstract is JATS-wrapped; relay verbatim is fine (publisher
            # metadata) but the LLM extractor (congress_history) is what the
            # platform actually summarizes from — never society-DB scraped text.
            abstract = (it.get("abstract") or "").strip()
            body_lines = [abstract] if abstract else []
            body_lines.append(
                f"\n[congress_meta] meeting_code={meeting_code} "
                f"abstract_number={abstract_number or ''} "
                f"session_code={session_code or ''} nct_id={nct or ''} "
                f"late_breaker={_is_late_breaker(it)} doi={doi} "
                f"source_channel=crossref_supplement"
            )
            out.append({
                "url": f"https://doi.org/{doi}",
                "title": f"{prefix} {title}",
                "published": _published_dt(it),
                "body": "\n".join(body_lines).strip(),
            })
            if len(out) >= max_results:
                break

        nxt = msg.get("next-cursor")
        if not nxt or nxt == cursor:
            break
        cursor = nxt

    logger.info("congress: %s supplement abstracts for %s (issn=%s)",
                len(out), meeting_code, ",".join(issns))
    return out
```

**Why DOI dedup + the `[congress_meta]` body line matter downstream:** the candidate flows into `run_listing_crawl`'s existing filter loop (`listing_spider.py:502-557`), where `url_hash(link)` already dedupes by URL — DOI-as-URL makes that dedup correct across re-runs. The `[congress_meta]` line is the structured hand-off to the Phase-2 `app/congress_history.record_changes_for_abstract()` (appendix Sec D), which parses `meeting_code`/`abstract_number`/`nct_id` to build the `CongressAbstract` identity and the `nct_id` logical join to `trial_changes` — the same role `clinicaltrials.py`'s NCT plays.

### 1e. EuropePMC fallback (for societies whose supplement lands in PubMed first)

```python
def _fetch_europepmc(meeting_code: str, issns: list[str], from_pub_date: str,
                     max_results: int) -> list[dict]:
    """Secondary backbone: some supplements index in EuropePMC/PubMed before the
    Crossref deposit settles. Same candidate shape. Used only when Crossref
    returns 0 for an in-window congress (caller decides)."""
    issn_clause = " OR ".join(f'ISSN:"{i}"' for i in issns)
    q = f'({issn_clause}) AND "{meeting_code}" AND (FIRST_PDATE:[{from_pub_date} TO 3000-01-01])'
    params = {"query": q, "format": "json", "pageSize": str(min(max_results, 100)),
              "resultType": "core", "sort": "P_PDATE_D desc"}
    resp = httpx.get(_EUROPEPMC, params=params, timeout=_TIMEOUT, headers=_HEADERS)
    resp.raise_for_status()
    res = ((resp.json() or {}).get("resultList") or {}).get("result", []) or []
    out: list[dict] = []
    for r in res:
        doi = (r.get("doi") or "").strip().lower()
        url = f"https://doi.org/{doi}" if doi else \
              f"https://europepmc.org/article/{r.get('source','MED')}/{r.get('id','')}"
        out.append({
            "url": url,
            "title": f"[{meeting_code}] {(r.get('title') or '').strip()}",
            "published": _epmc_dt(r.get("firstPublicationDate")),
            "body": (r.get("abstractText") or "").strip(),
        })
    return out


def _epmc_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
```

---

## Part 2 — The ToS-guarded per-vendor program-scraper skeleton (mostly skipped)

This is **best-effort SESSION-SKELETON only** (titles, session type, presenter, abstract number — never quantitative results), **hard-skipped for ASCO/AACR/closed-SPA** per the appendix Sec B.1 redlines (#3 never scrape ASCO/ESMO/ASH/AACR DBs; #4 never log in; ASCO 403-blocks bots). The two surfaces kept are the **Confex `action=sitemap`** server-rendered HTML (ASH/EHA — appendix Sec A.1) and **ESMO AEM HTML** program structure. It respects `respect_robots_txt` and emits the **same candidate dict** with `published=None` (titles carry no reliable date) so the embargo gate (appendix Sec F) governs surfacing.

```python
def _scrape_guard(url: str, source) -> str | None:
    """Return a SKIP reason string if this planner must not be scraped, else None.
    Enforces the Sec B.1 legal redlines BEFORE any fetch."""
    host = (urlparse(url).hostname or "").lower()
    if any(h in host for h in _SCRAPE_FORBIDDEN_HOSTS):
        return f"host {host} is on the legal do-not-scrape list (Sec B.1 #3/#4)"
    # Never use credentials to reach gated planner content (Sec B.1 #4 / CFAA).
    if (source is not None) and getattr(source, "auth_config", None):
        return "auth_config present — login-gated planner harvest is forbidden"
    if not (any(h in host for h in _CONFEX_HOSTS) or any(h in host for h in _ESMO_AEM_HOSTS)):
        return f"host {host} is not a ToS-permissible planner surface"
    return None


def fetch_congress_program(search_url: str, recency_hours: int = 168,
                           max_results: int = 100, *, source=None) -> list[dict]:
    """Best-effort SESSION-SKELETON overlay. SKIPPED (returns []) for any host on
    the legal redline list or any auth-gated source. Confex sitemap + ESMO AEM only.
    Candidate dict carries title/session metadata, published=None, and a
    [congress_meta] body line; NO efficacy/safety numbers ever."""
    skip = _scrape_guard(search_url, source)
    if skip:
        logger.warning("congress program scrape SKIPPED for %s: %s", search_url, skip)
        return []
    host = (urlparse(search_url).hostname or "").lower()
    try:
        if any(h in host for h in _CONFEX_HOSTS):
            return _scrape_confex_sitemap(search_url, max_results)
        if any(h in host for h in _ESMO_AEM_HOSTS):
            return _scrape_esmo_aem(search_url, max_results)
    except Exception as exc:  # noqa: BLE001 — best-effort; never fail the crawl
        logger.warning("congress program scrape failed for %s: %s", search_url, exc)
    return []


def _scrape_confex_sitemap(base_url: str, max_results: int) -> list[dict]:
    """ASH/EHA Confex: meetingapi.cgi?action=sitemap lists Session links; each
    /Session/{N} lists /Paper/{N} (server-rendered HTML, robots-permitting). We
    pull only Paper titles + session codes — the skeleton. (Sec A.1.)"""
    from bs4 import BeautifulSoup  # local import — mirrors listing_spider.py:463
    meeting_code = _meeting_code_of(parse_qs(urlparse(base_url).query)) or "CONGRESS"
    sm_url = base_url
    if "action=sitemap" not in sm_url:
        sep = "&" if urlparse(sm_url).query else "?"
        sm_url = f"{sm_url}{sep}action=sitemap"
    resp = httpx.get(sm_url, timeout=_TIMEOUT,
                     headers={"User-Agent": _UA, "Accept": "text/html"})
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    out: list[dict] = []
    for a in soup.select('a[href*="/Paper/"], a[href*="/Session/"]'):
        title = (a.get_text() or "").strip()
        href = urljoin(sm_url, a.get("href") or "")
        if not title or "/Paper/" not in href:
            continue
        code = _SESSION_CODE_RE.search(title)
        code = code.group(1) if code else None
        out.append({
            "url": href,
            "title": f"[{meeting_code}{(' ' + code) if code else ''}] {title}",
            "published": None,   # title-only -> embargo gate governs (Sec F)
            "body": (f"[congress_meta] meeting_code={meeting_code} "
                     f"abstract_number={code or ''} session_code={code or ''} "
                     f"source_channel=confex_program tier=title_only"),
        })
        if len(out) >= max_results:
            break
    logger.info("congress(confex): %s session papers for %s", len(out), meeting_code)
    return out


def _scrape_esmo_aem(base_url: str, max_results: int) -> list[dict]:
    """ESMO programme: esmo.org is server-rendered AEM HTML for the SESSION
    STRUCTURE only (no abstract bodies — those are OncologyPRO/login). Skeleton
    overlay; titles release pre-embargo, numbers never come from here. (Sec A.1.)
    NOTE: esmo.org is permitted for the *programme structure* page only; the
    abstract DB stays on the supplement route."""
    from bs4 import BeautifulSoup
    meeting_code = _meeting_code_of(parse_qs(urlparse(base_url).query)) or "ESMO"
    resp = httpx.get(base_url, timeout=_TIMEOUT,
                     headers={"User-Agent": _UA, "Accept": "text/html"})
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    out: list[dict] = []
    for node in soup.select(".session, .programme-session, [class*=session]"):
        title = (node.get_text(" ", strip=True) or "")[:300]
        link = node.find("a")
        href = urljoin(base_url, link.get("href")) if link and link.get("href") else base_url
        if len(title) < 30:
            continue
        code = _SESSION_CODE_RE.search(title)
        code = code.group(1) if code else None
        out.append({
            "url": href,
            "title": f"[{meeting_code}{(' ' + code) if code else ''}] {title}",
            "published": None,
            "body": (f"[congress_meta] meeting_code={meeting_code} "
                     f"abstract_number={code or ''} session_code={code or ''} "
                     f"source_channel=esmo_aem_program tier=title_only"),
        })
        if len(out) >= max_results:
            break
    logger.info("congress(esmo-aem): %s sessions for %s", len(out), meeting_code)
    return out
```

### Top-level dispatcher inside the connector

`run_listing_crawl` calls **one** function. This routes Crossref/EuropePMC → backbone, Confex/ESMO → program scraper, mirroring how `fetch_openfda` is a single entry point.

```python
def fetch_congress(search_url: str, recency_hours: int = 168,
                   max_results: int = 100, *, source=None,
                   auth_config: dict | None = None) -> list[dict]:
    """Single connector entry point (matches the fetch_<name> contract). Routes by
    host: Crossref/EuropePMC -> license-clean supplement harvester (backbone);
    Confex/ESMO-AEM -> ToS-guarded program-skeleton scraper (best-effort)."""
    host = (urlparse(search_url).hostname or "").lower()
    if "api.crossref.org" in host or "ebi.ac.uk" in host:
        return fetch_congress_supplement(
            search_url, recency_hours, max_results, auth_config=auth_config
        )
    return fetch_congress_program(search_url, recency_hours, max_results, source=source)
```

---

## Part 3 — Registration into the crawl/dispatch scheduler

### 3a. Two-line import + four-line routing (mirrors CT.gov exactly)

**`pharma_ci/crawler/spiders/listing_spider.py`** — add the import beside the others at **line 50** (after `from crawler.sec_edgar import ...`):

```python
from crawler.congress import fetch_congress, is_congress_url
```

Add the routing branch in `run_listing_crawl` at **line 423** (immediately after the `is_pubmed_url` branch, before the `else:` stealth-fetch at line 424):

```python
    elif is_congress_url(source.url):
        candidates = fetch_congress(
            source.url, recency_hours,
            source=source, auth_config=source.auth_config,
        )
        status_code, tier_name = 200, "api"
```

Add congress to the **include-gate skip set** at **lines 497-500** (query-pinned API sources skip the required-topic gate — the supplement query IS the topic filter, exactly as CT.gov/PubMed):

```python
        apply_include_gate = not (
            is_clinicaltrials_url(source.url) or is_sec_url(source.url)
            or is_pubmed_url(source.url) or is_congress_url(source.url)
        )
```

That is the **entire dispatch-side change**. A congress Source created with `scraping_method=scrapy` and `url=https://api.crossref.org/works?meeting=ESMO2026&issn=0923-7534` flows: `dispatch_crawl_batch`/`dispatch_listing_sources` (`crawl_tasks.py:72-123`, which selects `scraping_method in (scrapy, playwright)`) → `crawl_source` (`crawl_tasks.py:244-250`, routes scrapy → `run_listing_crawl`) → `is_congress_url()` fires → `fetch_congress()` → candidates → unchanged dedup/filter/enrich/feed. No new dispatcher, no model field, no Beat entry.

### 3b. The seasonal congress window — driven by the `congresses` table

This is the one genuinely new scheduler concern (appendix Sec H.2 "off-season health auto-disable" hazard; the real trap is `crawl_tasks.py:299` `consecutive_failures >= 5 → SourceStatus.failed`). Off-season a supplement query legitimately returns 0 rows for months; without a guard the source would accrue failures and self-disable, then miss the meeting it exists for. The guard reads the seeded `congresses` rows (appendix Sec C.1 — `start_date`, `end_date`, `program_live_date`, `indication_feeds`) and only dispatches a congress source when its meeting is **in-window**.

**New helper module `pharma_ci/crawler/congress_window.py`** (kept out of the connector so the dispatcher imports it without pulling httpx):

```python
# pharma_ci/crawler/congress_window.py
"""Seasonal congress-window helper. Reads the seeded `congresses` table so the
scheduler crawls a congress supplement/planner source only during its active
window (program-live -> end_date + a tail), and so off-season zero-yield never
trips the consecutive_failures>=5 -> failed disable path (crawl_tasks.py:299)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

from sqlalchemy import select

from app.models.congress import Congress

# Crawl from program-live (or 28d pre-start if program_live_date unset) through
# end_date + this tail (post-meeting supplement deposits + updates lag the event).
_PRE_START_FALLBACK_DAYS = 28
_POST_END_TAIL_DAYS = 21


def _meeting_code_of_url(url: str) -> str:
    qs = parse_qs(urlparse(url).query)
    return (qs.get("meeting") or qs.get("mc") or qs.get("q") or [""])[0].strip()


def congress_is_in_window(db, meeting_code: str, *, now: datetime | None = None) -> bool:
    """True if the named congress is in its active crawl window (or if it's
    unknown — fail-OPEN so a mis-seeded calendar never silently starves a source)."""
    if not meeting_code:
        return True
    now = now or datetime.now(timezone.utc)
    row = db.execute(
        select(Congress).where(Congress.meeting_code == meeting_code)
    ).scalar_one_or_none()
    if row is None or row.start_date is None:
        return True
    start = datetime.combine(row.start_date, datetime.min.time(), tzinfo=timezone.utc)
    end = datetime.combine(row.end_date or row.start_date, datetime.min.time(),
                           tzinfo=timezone.utc)
    if row.program_live_date is not None:
        open_at = datetime.combine(row.program_live_date, datetime.min.time(),
                                   tzinfo=timezone.utc)
    else:
        open_at = start - timedelta(days=_PRE_START_FALLBACK_DAYS)
    close_at = end + timedelta(days=_POST_END_TAIL_DAYS)
    return open_at <= now <= close_at


def source_is_due_by_window(db, source) -> bool:
    """Dispatcher gate for congress sources. Non-congress -> always True."""
    from crawler.congress import is_congress_url  # local import avoids httpx at import
    if not is_congress_url(source.url):
        return True
    return congress_is_in_window(db, _meeting_code_of_url(source.url))
```

**Wire it into the dispatcher** — `dispatch_listing_sources` (`crawl_tasks.py:99-120`). The seasonal filter is applied **after** the existing `due` query, so off-season congress sources are simply not enqueued (they stay `active`, never crawl, never fail):

```python
        source_rows = (
            db.execute(
                select(Source).where(
                    Source.status == SourceStatus.active,
                    Source.scraping_method.in_(
                        [ScrapingMethod.scrapy, ScrapingMethod.playwright]
                    ),
                    due,
                )
            ).scalars().all()
        )
        from crawler.congress_window import source_is_due_by_window
        for i, src in enumerate(s for s in source_rows if source_is_due_by_window(db, s)):
            crawl_source.apply_async(
                (str(src.id),),
                countdown=i * 5 + random.uniform(0, 4),
                queue="crawl",
            )
            dispatched += 1
```

**Belt-and-suspenders (recommended): exempt off-season congress sources from the disable path** so even a hand-run crawl during the off-season can't pin a source to `failed`. In `crawl_source`'s except block (`crawl_tasks.py:299-302`):

```python
            from crawler.congress_window import source_is_due_by_window
            congress_off_season = not source_is_due_by_window(db, source)
            if congress_off_season:
                # Off-season congress source: a zero-yield/upstream error is
                # expected; do NOT escalate to degraded/failed (it would miss the
                # next meeting it exists for). Just record the run.
                pass
            elif source.consecutive_failures >= 5:
                source.status = SourceStatus.failed
            elif source.consecutive_failures >= 2:
                source.status = SourceStatus.degraded
```

### 3c. Source seeding (the `congress_sources.csv` rows for the backbone)

The appendix Sec G.3 seeds **press/newsroom** surfaces. The **backbone supplement sources** are added to the same `congress_sources.csv` (idempotent on URL via `import_sources_csv.py`), with `scraping_method=scrapy` (so they route through `run_listing_crawl` → `is_congress_url`) and `crawl_batch_group=congress_monitor`:

```csv
url,name,feed_key,source_type,trust_score,crawl_batch_group,recency_hours
https://api.crossref.org/works?meeting=ESMO2026&issn=0923-7534,ESMO 2026 Annals of Oncology suppl,BC_HRP,congress,9,congress_monitor,720
https://api.crossref.org/works?meeting=ASCO2026&issn=0732-183X,ASCO 2026 JCO suppl,BC_HRP,congress,9,congress_monitor,720
https://api.crossref.org/works?meeting=SABCS2026&issn=1078-0432,SABCS 2026 Clin Cancer Res suppl,BC_HRP,congress,9,congress_monitor,720
https://api.crossref.org/works?meeting=EASL2026&issn=0168-8278,EASL 2026 J Hepatology suppl,MASH,congress,9,congress_monitor,720
https://api.crossref.org/works?meeting=AASLD2026&issn=0270-9139,AASLD 2026 Hepatology suppl,MASH,congress,9,congress_monitor,720
```

`recency_hours=720` (30d) widens the supplement look-back because deposits lag the meeting; the **seasonal window** (3b) is what actually prevents the rest-of-year churn, so the wide recency only ever runs inside the active window.

---

## Anchor summary (everything grounded in real code)

| Concern | Real anchor | Spec mirror |
|---|---|---|
| Candidate dict `{url,title,published,body}` | `openfda.py:74-79` | `fetch_congress_supplement` out.append |
| URL predicate `is_*_url` | `clinicaltrials.py:37-42` | `is_congress_url` |
| Param extraction `parse_qs(urlparse(...).query)` | `pubmed.py:44-47` | `_meeting_code_of`, `_issns_for` |
| Server-side recency cutoff | `clinicaltrials.py:70-73` | `from_pub_date` |
| `httpx.get(...timeout=_TIMEOUT...).raise_for_status()` | `clinicaltrials.py:75-79` | all fetchers |
| Connector import | `listing_spider.py:47-50` | `from crawler.congress import ...` |
| Routing branch + `status_code,tier_name=200,"api"` | `listing_spider.py:412-423` | new `elif is_congress_url` |
| Include-gate skip for query-pinned API | `listing_spider.py:497-500` | add `is_congress_url` |
| Dispatch (scrapy/playwright selection) | `crawl_tasks.py:99-120` | seasonal-window filter |
| `crawl_source` routes scrapy→`run_listing_crawl` | `crawl_tasks.py:244-250` | unchanged |
| **`consecutive_failures>=5→failed` trap** | `crawl_tasks.py:299` | off-season exemption (3b) |
| `congresses` table (`start_date`/`program_live_date`) | appendix Sec C.1 | `congress_window.py` |
| Supplement ISSN map / DOI dedup / ToS redlines | appendix Sec A.2/A.3, B.1 | Parts 1–2 |
| `Source.auth_config` / `scrapegraph_config` JSONB | `source.py:90,95` | `_scrape_guard` auth-gate check |

**New files this spec creates:** `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\crawler\congress.py`, `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\crawler\congress_window.py`.

**Files edited for registration:** `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\crawler\spiders\listing_spider.py` (lines 50, 423, 497-500), `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\workers\crawl_tasks.py` (lines 99-120 dispatch filter, 299-302 off-season exemption).

**Two pre-build verifications** (both flagged in the appendix and confirmed against real code here): (1) `Congress` model must exist before `congress_window.py` imports it — it's the Phase-2 `pharma_ci\app\models\congress.py` from appendix Sec C.1, so the seasonal window is a **Phase-2** capability; for **Phase-1** the connector ships without the window guard and relies on `recency_hours` + the existing 30-min cadence (acceptable because Phase-1 congress sources are press/newsroom, not seasonal supplement queries). (2) Crossref's `query.bibliographic` meeting-token match is heuristic; if a society's supplement title doesn't carry the meeting token, fall back to ISSN+date-only filtering and let the downstream keyword gate (`congress_keyword_rules.csv`, appendix Sec G.3) enforce topicality.
