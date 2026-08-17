"""Keyword-rule → Google News RSS Search URL builder.

Each row of the Manage-Keywords table is one ``KeywordRule``. A row's columns
(asset / indication / trial_acronym / company / other) are an AND combination;
within a single cell the terms are OR'd together. The compiled string is fed
to Google News' RSS Search endpoint, and the returned feed IS the relevance
filter — there is no separate Stage A/B/C funnel any more.

Example
-------
    terms = {"asset": ["Resmetirom"], "indication": ["MASH", "NASH"]}
    build_query(terms)
        '("Resmetirom") ("MASH" OR "NASH")'
    google_news_rss_url(...)
        'https://news.google.com/rss/search?q=%28...%29+when%3A14d&hl=en-US&...'
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Iterable
from urllib.parse import quote_plus

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.feed_config import KeywordRule

# Google News RSS Search endpoint. ``hl/gl/ceid`` pin English/US results; this
# is the form Google itself emits when you click the RSS link in a search.
_GNEWS_BASE = "https://news.google.com/rss/search"
#: Default Google News locale. Overridable per feed via `settings.google_news_locales`, because
#: hardcoding en-US/US makes the whole platform blind to non-English coverage of the same event —
#: a Chinese biotech's NMPA approval or a Japanese sponsor's readout is frequently reported in the
#: local press days before an English outlet picks it up, and several tracked assets in the KRAS
#: and breast-cancer sheets are developed by companies whose home press is not English.
_GNEWS_LOCALE = "hl=en-US&gl=US&ceid=US:en"


def _locale_params(feed_key: str | None = None) -> list[str]:
    """Google News hl/gl/ceid parameter strings to fan a query across.

    Returns one entry per configured locale, so a rule compiles to N URLs rather than one. Keep
    the list SHORT: every extra locale multiplies the sweep, which is already paced at ~12
    requests/minute and aborts after 3 consecutive rate-limit responses.
    """
    from app.config import settings
    conf = getattr(settings, "google_news_locales", None) or {}
    locales = conf.get((feed_key or "").upper()) or conf.get("*") or []
    if not locales:
        return [_GNEWS_LOCALE]
    out = []
    for loc in locales:
        hl = loc.get("hl") or "en-US"
        gl = loc.get("gl") or "US"
        ceid = loc.get("ceid") or f"{gl}:{hl.split('-')[0]}"
        out.append(f"hl={hl}&gl={gl}&ceid={ceid}")
    return out

# Default recency window — Google News' ``when:Nd`` operator caps results to
# the last N days. 1d is the tightest practical setting (Google rejects sub-day
# units in the RSS endpoint) and powers the "real-time monitoring" feel; the
# fetch task additionally drops any item whose published_at is more than
# ``FRESHNESS_HOURS`` old, so 23-hour-old leftovers don't slip through.
DEFAULT_RECENCY_DAYS = 1


def _clean_terms(values: Iterable[str] | None) -> list[str]:
    """Drop empty/whitespace-only entries; quote-escape is handled downstream."""
    if not values:
        return []
    out: list[str] = []
    for v in values:
        if not isinstance(v, str):
            continue
        s = v.strip()
        if s:
            out.append(s)
    return out


def build_query(terms: dict[str, list[str]]) -> str:
    """Compile a keyword-rule row into a Google News search query string.

    For each non-empty column list, emit ``("t1" OR "t2" OR …)``. Join columns
    with a single space — Google News treats space-separated groups as AND.
    Returns an empty string when every column is empty (the caller should skip
    such rows).
    """
    if not isinstance(terms, dict):
        return ""

    groups: list[str] = []
    for column, raw_values in terms.items():
        values = _clean_terms(raw_values)
        if not values:
            continue
        # Quote each value so multi-word names like "alcoholic hepatitis" stay
        # together; deduplicate while preserving order.
        seen: set[str] = set()
        quoted: list[str] = []
        for v in values:
            key = v.lower()
            if key in seen:
                continue
            seen.add(key)
            quoted.append(f'"{v}"')
        groups.append("(" + " OR ".join(quoted) + ")")

    return " ".join(groups)


def google_news_rss_url(query: str, recency_days: int | None = DEFAULT_RECENCY_DAYS,
                        locale: str | None = None) -> str:
    """Wrap a query in the Google News RSS Search URL.

    ``recency_days`` adds the ``when:Nd`` operator so we only fetch fresh items.
    Pass ``None`` to disable. An empty query returns an empty string so callers
    can ``continue`` on it.
    """
    q = (query or "").strip()
    if not q:
        return ""
    if recency_days is not None and recency_days > 0:
        q = f"{q} when:{int(recency_days)}d"
    return f"{_GNEWS_BASE}?q={quote_plus(q)}&{locale or _GNEWS_LOCALE}"


#: Sized above the real term count, not below it. BC_HRP alone carries ~226 rules and the fleet
#: ~1,341, each with several terms per column — comfortably more than 2,048 distinct terms. Once
#: the cache thrashes, every article recompiles every regex it touches, which is invisible as a
#: bug and shows up only as the matcher getting slower as the watchlist grows.
@lru_cache(maxsize=32768)
def _term_pattern(term: str) -> re.Pattern:
    """Compile a case-insensitive word-bounded regex for ``term``.

    The boundary characters are alphanumerics — so:

    * ``DD-01`` matches ``"DD-01 phase 2 enrolment"`` (boundary on space)
    * ``DD-01`` does NOT match ``"DD-01-K-1234"`` (next char is ``1``, alphanumeric)
    * ``BMS-986263`` matches ``"BMS-986263 results"`` (start + space boundaries)
    * ``MASH`` matches ``"MASH treatment"`` but NOT ``"GoulasMASHi"``

    Hashtags / parentheses / quotes are accepted as boundaries (they're not
    alphanumeric), so a term still matches inside ``"#MASH"`` or ``"(MASH)"``.
    """
    return re.compile(
        r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])",
        re.IGNORECASE,
    )


def _entity_hits(entities, terms: list[str]) -> bool:
    """True if any EXTRACTED ENTITY satisfies one of ``terms`` by token containment.

    The second matching channel, and the reason it cannot simply reuse :func:`_term_hits`:
    an analyst writes the legal name, a journalist writes the short one. Measured on a live
    staging article — a 284-word piece titled "Supporting a Standard of Care: Trodelvy for
    Appropriate Patients with 1L mTNBC and Pretreated HR+/HER2-" — the asset column HIT on
    "Trodelvy" and the company column MISSED, because the rule says ``Gilead Sciences`` and the
    article says ``Gilead``. Word-boundary matching for the full phrase can never bridge that,
    and under admission-by-keyword it costs the whole story about a HIGH-priority tracked asset.

    The enrichment LLM had already extracted ``companies: ['Gilead']`` on that same article and
    written it to the database. This channel is free: no new call, no new prompt.

    Containment is on TOKENS and in both directions, because either side can be the short form:
    ``Gilead`` ⊂ ``Gilead Sciences``, and ``AstraZeneca Pharmaceuticals`` ⊃ ``AstraZeneca``.
    Requiring a token SUBSEQUENCE rather than a bare substring keeps ``Lilly`` from matching
    ``Eli Lilly`` only by accident, and stops single common tokens like ``Pharmaceuticals``
    matching everything — a one-token entity must equal a one-token term, or be the first token
    of a longer one.
    """
    if not entities:
        return False
    ents = []
    for e in entities:
        toks = [t for t in re.split(r"[^a-z0-9]+", str(e).lower()) if t]
        if toks:
            ents.append(toks)
    if not ents:
        return False
    for term in terms:
        t_toks = [t for t in re.split(r"[^a-z0-9]+", str(term).lower()) if t]
        if not t_toks or len("".join(t_toks)) < 4:
            continue
        for e_toks in ents:
            # one is a leading token-run of the other
            short, long_ = (e_toks, t_toks) if len(e_toks) <= len(t_toks) else (t_toks, e_toks)
            if long_[:len(short)] == short:
                return True
    return False


#: Short ALL-CAPS disease/target acronyms that are real topical signals but fall under the
#: 4-character floor. AML, ACC and MYB are each 3 characters, which means the three feeds named
#: after them could not match their own names — every rule built on the bare acronym was inert.
#:
#: They are matched CASE-SENSITIVELY and word-bounded, which is what makes this safe: press
#: writes "AML" and "ACC", not "aml" or "Acc", so the case requirement rejects the collisions the
#: 4-char floor exists to prevent (`acc` inside "account", `aml` inside a surname) while still
#: catching the real usage. They are also NEVER topical on their own — see `_short_token_hits`.
_SHORT_ACRONYMS = frozenset({"AML", "ACC", "MYB", "ALL", "CML", "CLL", "AKI", "IPF", "SLE"})

#: Short ORGANISATION abbreviations. Same problem, same proven answer, different vocabulary.
#:
#: A company column whose every term is under the floor makes the WHOLE rule inert, because
#: columns AND together — measured on staging: four rules, two of them HIGH priority, one of them
#: KRAS's flagship row of 21 asset terms. The usual repair is to add the full legal name
#: (`scripts/repair_unmatchable_columns.py` learns it from the analyst's own rules), and that is
#: strictly better data where the expansion is knowable.
#:
#: It is not always knowable. AML tracks a company the roster only ever calls "BGI", with no
#: expansion anywhere in the data. Inventing one — BGI Genomics? BGI Group? — would put a guessed
#: company name into a live matching rule, which is precisely what the repair script refuses to do.
#: Accepting the analyst's own token is the honest alternative.
#:
#: Safe for the same reason the disease set is: matched CASE-SENSITIVELY and word-bounded, so
#: "BGI" hits a press mention and "bgi" inside a word does not. And these are never topical — a
#: company column is not in the topical set, so the row's AND still has to carry the subject.
#: DELIBERATELY MINIMAL — one entry, and a high bar for a second.
#:
#: The data fix is strictly better than this list wherever the expansion is knowable: the full
#: legal name matches precisely, while a bare abbreviation is a blunt instrument. BMS and NCI were
#: repaired that way and are NOT here; adding them would be redundant recall bought with
#: collision risk. A first draft of this set also carried GSK / MSD / AZ / JNJ / BI / LEO and the
#: regulators — every one of them speculative, with no rule anywhere needing them, and "AZ" and
#: "BI" are two characters and collide freely. They are gone.
#:
#: The bar for adding one: a live rule has a column that is entirely short AND
#: `repair_unmatchable_columns.py` can find no expansion anywhere in the analysts' own data.
_SHORT_COMPANY_ACRONYMS = frozenset({
    "BGI",   # AML roster. Called only "BGI" in every row; no expansion exists in the data, so
             # inventing one (BGI Genomics? BGI Group?) would put a guessed company name into a
             # live matching rule. Accepting the analyst's own token is the honest alternative.
})


def _short_token_hits(text: str, terms: list[str]) -> bool:
    """True if a permitted short ALL-CAPS acronym appears, case-sensitively and word-bounded.

    Deliberately separate from :func:`_term_hits` so the caller can treat the result differently.
    A hit here satisfies a COLUMN but must not, on its own, satisfy ``strict_topic_match`` — a
    bare "ACC" in an article is far weaker evidence than a drug name, and the whole point of the
    4-character floor is that short tokens collide. Requiring the rest of the row's AND to carry
    the topical weight keeps the acronym useful without reopening the collision it was banned for.
    """
    for t in terms:
        t = (t or "").strip()
        if (t in _SHORT_ACRONYMS or t in _SHORT_COMPANY_ACRONYMS) and re.search(
            r"(?<![A-Za-z0-9])" + re.escape(t) + r"(?![A-Za-z0-9])", text
        ):
            return True
    return False


def column_is_unmatchable(terms) -> bool:
    """True if NO term in this column could ever hit — so the column can never be satisfied.

    Because columns AND together, one such column makes the whole rule inert: it looks perfectly
    configured in Manage Keywords and matches nothing, with no error anywhere.

    THE one definition, exported so the authoring and audit tools cannot drift from the runtime.
    They had already drifted four ways: `_term_hits` here allows a term via either acronym set;
    `verify_indication` exempted NEITHER set (so a legitimate `indication: ["AML"]` column would
    have been reported dead); `repair_unmatchable_columns` and `compile_workbook_to_pack` knew
    only the disease set, so both still called a repaired `["BGI"]` column broken after the
    matcher had started accepting it. A tool that disagrees with the runtime about what is
    loadable is worse than no tool — it sends people to fix things that work, and passes things
    that do not.
    """
    real = [str(t).strip() for t in (terms or []) if str(t).strip()]
    if not real:
        return False          # an EMPTY column is absent, not unmatchable; it never blocks the AND
    return all(
        len(t) < 4 and t not in _SHORT_ACRONYMS and t not in _SHORT_COMPANY_ACRONYMS
        for t in real
    )


def _term_hits(text: str, terms: list[str]) -> bool:
    """True if any of ``terms`` appears in ``text`` as a word-bounded match.

    Terms shorter than 4 characters are skipped — even with word boundaries
    they collide too often with surnames, place-name fragments, and postal
    codes (e.g. ``"OCA"`` matches ``"Montes de Oca"``, ``"AUD"`` matches
    ``"AUDio"``). The user can re-introduce them in the Manage Keywords UI
    with explicit longer phrases when needed.
    """
    return any(len(t) >= 4 and _term_pattern(t).search(text) for t in terms)


def match_entry_to_rules(
    text: str, rules: list[KeywordRule], entities=None
) -> KeywordRule | None:
    """Return the first KeywordRule whose ``terms`` match ``text``.

    Used by the FreshRSS ingest path (workers/freshrss_fetch_tasks.py) to
    decide whether a publisher RSS entry matches any of the user's keyword
    rules — and, if it does, which rule (so the entry inherits the rule's
    ``priority`` and ``group_no``).

    Matching semantics — chosen so RSS *snippets* (not full articles) still
    fire reliably:

    * **AND across columns (the default).** Every non-empty column must have at
      least one OR-hit — ``asset`` included. This is what the Manage-Keywords UI
      promises with its AND badges, and it is what makes the rule's ``priority``
      safe to inherit verbatim: ``Roche AND paracetamol`` marked HIGH must not fire
      on an article that only says "paracetamol", because a *different* row
      (``Roche AND cyclopara``, marked LOW) may be the one that really describes it.
    * **Asset short-circuit (legacy, off by default).** Under
      ``settings.keyword_asset_short_circuit`` a hit on any ``asset`` term matched
      the rule on its own. It existed because RSS *snippets* rarely carry the full
      company + mechanism + indication context the Google-side query assumed, so it
      is a recall aid — re-enable it if snippet-sourced recall measurably drops.

    Returns the first matching rule. The caller passes rules pre-sorted by
    priority (high → medium → low) when it wants the highest-priority hit.
    """
    if not text:
        return None
    for rule in rules:
        terms = rule.terms or {}
        if not isinstance(terms, dict) or not terms:
            continue

        # Asset short-circuit — a hit on a specific drug code/INN alone matches the rule.
        # OFF by default: a rule row is an AND-combination and the article now inherits that
        # row's priority verbatim, so letting the asset column fire on its own would assign a
        # band the analyst scoped to a narrower combination. Flag-gated rather than deleted
        # because it exists for a real reason — see settings.keyword_asset_short_circuit.
        from app.config import settings
        asset_terms = _clean_terms(terms.get("asset"))
        if settings.keyword_asset_short_circuit and asset_terms and _term_hits(text, asset_terms):
            return rule

        # AND across every non-empty column. With the short-circuit OFF the asset column takes
        # part like any other — which is what keeps an asset-only rule matchable. (When the
        # short-circuit is ON, asset is excluded here because it was already tried above, and a
        # rule whose only populated column is asset simply cannot reach this branch.)
        all_columns_match = True
        any_column_nonempty = False
        any_raw_hit = False   # entity evidence may COMPLETE an AND, never constitute one
        short_topical = False # a short acronym is topical only WITH another matched column
        matched_columns = 0
        topical_hit = False           # did a feed-SPECIFIC column (asset/indication/trial) hit?
        for column, raw_values in terms.items():
            if column == "asset" and settings.keyword_asset_short_circuit:
                continue
            values = _clean_terms(raw_values)
            if not values:
                continue
            any_column_nonempty = True
            _raw = _term_hits(text, values)
            # A permitted short ALL-CAPS acronym (AML / ACC / MYB) satisfies the column but is
            # NOT counted as a topical signal below — the rest of the row's AND has to carry
            # that weight. Without this the three feeds named after 3-character acronyms could
            # not match their own names at all.
            _short = False if _raw else _short_token_hits(text, values)
            if not _raw and not _short and not _entity_hits(entities, values):
                all_columns_match = False
                break
            if _raw or _short:
                any_raw_hit = True
            matched_columns += 1
            # An asset hit names a specific molecule, so it is as topical as an indication hit
            # and satisfies strict_topic_match on its own — the role the short-circuit used to
            # play for that gate.
            #
            # `trial_id` belongs here too, and its absence was a silent bug: the Keywords UI
            # offers a "Trial ID" tab whose columns are ['trial_id', 'other']
            # (src/news/KeywordsPage.tsx TAB_COLUMNS), so every rule an analyst built there wrote
            # a `trial_id` column that strict_topic_match did not recognise. Those rows matched
            # nothing at all, with no error shown — the UI accepted them, listed them, and they
            # were inert. A registry identifier like NCT06500676 is the single most specific
            # topical signal there is; it names one trial and cannot collide with anything.
            if column in ("indication", "trial_acronym", "trial_id", "asset"):
                if _raw:
                    topical_hit = True
                elif _short:
                    # CONTEXTUAL topical signal. A bare "AML" is far weaker evidence than a drug
                    # name — it is why the 4-char floor exists. So it counts as topical only when
                    # ANOTHER populated column also matched, i.e. the row's AND supplies the
                    # context the acronym cannot supply itself. "AML" alone stays refused;
                    # "AML AND Kura Oncology" qualifies.
                    short_topical = True
        # A short acronym becomes topical once the row's AND supplied real context.
        if short_topical and matched_columns >= 2:
            topical_hit = True
        if any_column_nonempty and all_columns_match and any_raw_hit:
            # strict_topic_match: a company/other column ALONE cannot qualify an article — a
            # topical signal (asset, indication or trial_acronym) is required. Stops a shared
            # big-pharma name (e.g. "Roche") routing an off-topic article into a feed whose rule
            # carries that company. (Cross-feed leak fix, C1.)
            if settings.strict_topic_match and not topical_hit:
                continue
            return rule
    return None


#: Columns that identify WHAT the article is about, as opposed to who is behind it.
#:
#: This tuple and the inline check inside `match_entry_to_rules` are THE SAME SET and must stay
#: that way — they had drifted, with `trial_id` present in the banding path and absent here. The
#: effect was a rule built on the Trial ID tab that could BAND an article but never ADMIT one, so
#: an exact registry identifier — the least ambiguous signal the platform has — was weaker
#: evidence of about-ness than a drug name. `strict_topic_match` reads the inline check; admission
#: reads this one; a divergence between them is invisible because each path works in isolation.
_TOPICAL_COLUMNS = ("asset", "indication", "trial_acronym", "trial_id")


def topical_hit(text: str, rules, entities=None) -> bool:
    """True when any rule's ASSET / INDICATION / TRIAL-ACRONYM column hits — ignoring the AND.

    ADMISSION and BANDING are different questions and must not share a threshold.

    The band must keep the full AND: `Roche AND paracetamol` marked HIGH cannot be inherited by an
    article that only says "paracetamol", because a different row (`Roche AND cyclopara`, LOW) may
    be the one that really describes it. That is the analyst's model and it is correct.

    Admission is a weaker question — "is this about something we track?" — and the full AND is the
    wrong test for it. Measured on staging: "A Phase II Trial to Improve Safety of Capivasertib for
    HR+/HER2- Metastatic Breast Cancer" was refused. Capivasertib is tracked, the scope phrase is
    in the title, and the asset column hit on raw text — but the row also demands `AstraZeneca`,
    which a CT.gov registry listing never carries in its body, and the LLM extracted no companies
    at all from it. A perfectly in-scope trial for a tracked drug, excluded for not naming the
    manufacturer.

    So: a topical hit ADMITS; only the complete row BANDS. An article admitted this way and claimed
    by no row keeps the `ignore` band, which is the honest description of it.
    """
    if not text:
        return False
    for rule in rules:
        terms = getattr(rule, "terms", None) or {}
        if not isinstance(terms, dict):
            continue
        for column in _TOPICAL_COLUMNS:
            values = _clean_terms(terms.get(column))
            if values and (_term_hits(text, values) or _entity_hits(entities, values)):
                return True
    return False


def match_entry_to_all_feeds(
    text: str, rules_by_feed: "dict[str, list[KeywordRule]]", entities=None
) -> "dict[str, KeywordRule]":
    """Match one entry against the rule sets of MANY feeds at once (P2-B1).

    ``rules_by_feed`` maps ``feed_key -> that feed's KeywordRules``, EACH list already
    sorted high→medium→low by the caller (mirroring the per-feed path). Returns
    ``{feed_key: matched_rule}`` for EVERY feed whose rule set fires — i.e. the per-feed
    :func:`match_entry_to_rules` applied to each feed independently, so per-feed match
    semantics are BYTE-IDENTICAL to the legacy per-feed loop (it delegates, never
    reimplements, the asset-short-circuit / AND-across-columns logic). A feed appears at
    most once (its first/highest-priority hit). The result preserves the caller's feed
    iteration order (Python dicts are insertion-ordered), so the caller can pick the
    earliest-registry-order feed as the canonical winner."""
    out: "dict[str, KeywordRule]" = {}
    if not text:
        return out
    for feed_key, rules in rules_by_feed.items():
        matched = match_entry_to_rules(text, rules, entities=entities)
        if matched is not None:
            out[feed_key] = matched
    return out


def feed_queries(
    db: Session,
    feed_key: str,
    *,
    recency_days: int | None = None,
) -> list[dict]:
    """Return every compiled query for one feed (across all keyword tabs).

    Each entry: ``{rule_id, tab, query, rss_url, priority, group_no}``. Rows
    whose terms are all empty are skipped — they would otherwise become the
    bare Google News homepage feed.

    The feed's :class:`FeedFilterConfig` adds two things:
      * the ``when:Nd`` recency is derived from its ``recency_hours`` (unless
        ``recency_days`` is passed explicitly), and
      * its ``include_keywords`` compile into one extra supplementary query
        so the flat include list also widens Google News discovery.
    """
    import math

    from app.config import settings
    from app.models.feed_filter import FeedFilterConfig

    # P3: when CONFIG_TEMPLATE_ENABLED and the feed has a class template, source the keyword rules +
    # the recency / include-keyword list through config_resolver. keyword_rules entries carry the
    # source rule_id (UUID str) so the emitted rule_id stays a valid UUID for article_feeds.
    # matched_rule_id — byte-identical to the raw read (tests/test_feed_queries_consumer.py). A feed
    # with no class template keeps the legacy raw-row path.
    resolved_rules = resolved_fc = None
    if settings.config_template_enabled:
        from app.config_resolver import resolve
        resolved_rules = resolve(db, feed_key, "keyword_rules")
        if resolved_rules is not None:
            resolved_fc = resolve(db, feed_key, "filter_config")

    # DISCOVERY, not qualification. A rule with discovery_eligible=False still routes and bands
    # articles that arrive by any other route (`keyword_rules.rules_for_text` never reads this
    # column) — it just does not become an outbound query here. The filter must be applied in BOTH
    # branches or a feed's discovery set silently depends on whether it has a config template:
    # the sweep is paced and aborts on repeated rate-limiting, so an unfiltered 1,600-rule roster
    # never finishes and the rules at the end of the list are never attempted at all.
    #
    # `.get("discovery_eligible", True)` — a template payload written before this column existed
    # has no such key, and the absence must mean "as before", not "stop fetching".
    if resolved_rules is not None:
        rule_items = [
            (e.get("rule_id"), e.get("tab"), e.get("terms") or {}, e.get("priority"), e.get("group_no"))
            for e in resolved_rules
            if e.get("discovery_eligible", True)
        ]
        fc_recency = (resolved_fc or {}).get("recency_hours")
        include_src = (resolved_fc or {}).get("include_keywords")
    else:
        fcfg = db.get(FeedFilterConfig, feed_key)
        rule_items = [
            (str(r.id), r.tab, r.terms or {}, r.priority, r.group_no)
            for r in db.execute(
                select(KeywordRule)
                .where(KeywordRule.feed_key == feed_key,
                       KeywordRule.active.is_(True),
                       KeywordRule.discovery_eligible.is_(True))
                .order_by(KeywordRule.tab.asc(), KeywordRule.position.asc())
            ).scalars().all()
        ]
        fc_recency = fcfg.recency_hours if fcfg else None
        include_src = fcfg.include_keywords if fcfg else None

    if recency_days is None:
        hours = fc_recency or (DEFAULT_RECENCY_DAYS * 24)
        recency_days = max(1, math.ceil(hours / 24))

    # One entry per (rule x locale). With no locale configured this is exactly one URL per rule,
    # byte-identical to before; a feed that configures extra locales fans out so non-English
    # coverage of the same event is reachable at all. The sweep is paced and aborts on repeated
    # rate-limiting, so every added locale multiplies an already ~25-minute run — this is why the
    # setting is per feed and defaults to empty rather than being on for everyone.
    locales = _locale_params(feed_key)
    out: list[dict] = []
    for rule_id, tab, terms, priority, group_no in rule_items:
        query = build_query(terms)
        if not query:
            continue
        for loc in locales:
            out.append(
                {
                    "rule_id": rule_id,
                    "tab": tab,
                    "query": query,
                    "rss_url": google_news_rss_url(query, recency_days=recency_days, locale=loc),
                    "priority": priority,
                    "group_no": group_no,
                    "locale": loc,
                }
            )

    # Supplementary query from the feed's flat include-keyword list.
    include_kws = _clean_terms(include_src)
    if include_kws:
        seen: set[str] = set()
        quoted: list[str] = []
        for kw in include_kws:
            key = kw.lower()
            if key in seen:
                continue
            seen.add(key)
            quoted.append(f'"{kw}"')
        inc_query = "(" + " OR ".join(quoted) + ")"
        out.append(
            {
                "rule_id": "include-keywords",
                "tab": "include",
                "query": inc_query,
                "rss_url": google_news_rss_url(inc_query, recency_days=recency_days),
                "priority": "medium",
                "group_no": 1,
            }
        )
    return out
