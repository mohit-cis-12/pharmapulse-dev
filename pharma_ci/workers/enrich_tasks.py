"""Enrich-queue tasks — LLM enrichment, embeddings and the newsletter digest.

This queue is intentionally low-concurrency (~4): every task here spends an
LLM / embedding API call, so throughput is capped by provider quotas, not CPU.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select

from app import feature_flags
from app.config import settings
from app.database import SessionLocal
from app.entities import persist_article_entities
from app.filtering import load_filter_config, log_filter_drop
from app.llm import enrich as llm_enrich
from app.models.alert import (
    Alert,
    AlertStatus,
    AlertType,
)
from app.models.article import Article, ArticleStatus
from app.models.article_feed import ArticleFeed
from app.models.enrichment import (
    ArticleAIAnalysis,
    ArticleEmbedding,
    Priority,
    PriorityLLMSignal,
)
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)

PROMPT_VERSION = "v2-keyword-driven"

# Map the keyword-rule priority label (set by the user in the Manage-Keywords
# table) onto the canonical Priority enum used by the enrichment model.
_PRIORITY_FROM_KEYWORD = {
    "high": Priority.high,
    "medium": Priority.medium,
    "low": Priority.low,
}

# Band for an article NO keyword row claimed and no ingest stamp reached.
#
# `ignore`, not `medium`. This was measured, not guessed: on 400 recent BC_HRP articles a
# `medium` default moved 96% of the feed and promoted 368 rows, because 74% of articles are not
# claimed by any rule. It emptied `ignore` (137 -> 0) and `low` (163 -> 3) into `medium`, taking
# FDA towelette warning letters and mini-fan recalls with them, and it would have quadrupled both
# the executive brief and the catalyst LLM spend, which read the band.
#
# The band vocabulary still has four values even though a keyword ROW can only carry three:
# `ignore` is the bin for "no analyst asked for this". Losing it left nowhere to put the junk
# that a feed inevitably accumulates from content/ontology routing, so every unclaimed article had
# to land in a band a reader actually sees. An unclaimed article is not medium-importance news —
# it is news nobody asked for, and the closest honest expression of the analyst-set model is to
# say so rather than assign it a middle rank on the analyst's behalf.
#: Below this many words the stored text is an RSS snippet, not the article body — the same
#: threshold crawl_tasks uses to call an extraction successful. It is the line between "the
#: keyword rules had the whole article to work with" and "they only ever saw a headline", which
#: is exactly the distinction the admission rule turns on.
_MIN_ADMISSION_WORDS = 90

_DEFAULT_PRIORITY = Priority.ignore


def _entity_haystack(enrichment: dict | None) -> list[str]:
    """The entities the enrichment LLM already extracted, as a flat list for the matcher.

    Free evidence: these are written to ``article_ai_analysis`` on every article, at no extra
    call. Returns [] when the model never actually ran — ``_fallback_enrich`` yields
    ``relevant: True`` with empty lists on any exception including a DeepSeek 402, and letting a
    provider outage silently change what matches is how an outage becomes a data problem.
    """
    if not enrichment or (enrichment.get("model") or "") == "heuristic-fallback":
        return []
    out: list[str] = []
    for key in ("companies", "products", "molecules", "affected_assets"):
        vals = enrichment.get(key)
        if isinstance(vals, (list, tuple)):
            out.extend(str(v) for v in vals if v)
    return out


def _matched_rules_all_feeds(db, title: str | None, body: str | None, entities=None) -> dict:
    """``{feed_key: matched keyword rule}`` for this article, across every enabled feed.

    Called ONCE per article and shared by content routing and the band, because the match is the
    most expensive non-LLM step in enrichment — a regex pass over every rule of every feed.

    Best-effort by design: string routing is optional (``strings_route_content``) and must never
    break enrichment, so any failure returns {} and the band falls through to the ingest-stamp
    rung of the ladder in :func:`_band_for_article`.
    """
    try:
        from app.keyword_rules import rules_for_text
        return rules_for_text(db, title, body, entities=entities)
    except Exception:  # noqa: BLE001 - routing is optional; never break enrichment
        db.rollback()
        return {}


def _band_for_article(matched_rule, article) -> tuple[Priority, str]:
    """``(priority, why)`` — the analyst band, inherited verbatim, with an explicit ladder.

    1. the keyword row that matched this article's text for this feed;
    2. else ``article.keyword_priority``, the band stamped at ingest by the discovery query;
    3. else :data:`_DEFAULT_PRIORITY`.

    ``why`` is stored on ``priority_reasoning`` so every band on the screen is traceable.
    """
    if matched_rule is not None:
        band = _PRIORITY_FROM_KEYWORD.get((matched_rule.priority or "").lower())
        if band is not None:
            terms = getattr(matched_rule, "terms", None) or {}
            shape = " AND ".join(
                f"{col}={'/'.join(str(v) for v in vals)}"
                for col, vals in terms.items() if vals
            ) or "rule"
            return band, f"band={band.value} from keyword rule {matched_rule.id} [{shape}]"

    stamped = _PRIORITY_FROM_KEYWORD.get((article.keyword_priority or "").lower())
    if stamped is not None:
        return stamped, f"band={stamped.value} from the ingest keyword stamp"

    return _DEFAULT_PRIORITY, f"band={_DEFAULT_PRIORITY.value} (default — no keyword row matched)"


# LEGACY SHIM. `priority_score` used to be the rule-weight sum that produced the band; now the
# band is the analyst's and nothing computes a score. The column keeps seven readers and one of
# them compares it numerically, so writing NULL would raise rather than degrade. Derive it FROM
# the band instead, which keeps every threshold those readers use aligned with the band
# boundaries they were chosen for. Retire the column by deleting its readers, not by nulling it.
_BAND_SCORE = {
    Priority.high: 75,
    Priority.medium: 50,
    Priority.low: 25,
    Priority.ignore: 0,
}

# Newsletter digest sections — (section title, set of event_type values).
# Anything whose event_type isn't listed falls into "Other Watchlist Items".
_DIGEST_SECTIONS: list[tuple[str, set[str]]] = [
    ("Regulatory Updates", {"regulatory_approval", "regulatory_action", "safety_signal"}),
    ("Clinical Trial Updates", {"clinical_readout", "trial_update"}),
    ("Competitor Moves", {"ma_licensing", "pipeline_update"}),
    ("Market Access & Commercial", {"commercial_launch"}),
]
_DIGEST_FALLBACK_SECTION = "Other Watchlist Items"


def _indication_vocabulary(db) -> set[str]:
    """Enabled therapy-area keys — the valid indication vocabulary (B14 registry).

    The content-based indication guess is filtered against this so a stray label
    can never enter routing. Falls back to the seeded MASH/AUD/ALD defaults if
    the registry table doesn't exist yet (same defensive pattern as
    ``clinicaltrials_landscape.resolve_indication_queries``).
    """
    try:
        from app.models.therapy_area import TherapyArea

        keys = {
            key
            for (key,) in db.execute(
                select(TherapyArea.key).where(TherapyArea.enabled.is_(True))
            )
            if key
        }
        if keys:
            return keys
    except Exception as exc:  # noqa: BLE001 - registry optional
        logger.warning(
            "therapy-area registry unavailable (%s) — using built-in vocabulary", exc
        )
        # The failed SELECT leaves the txn aborted (InFailedSqlTransaction);
        # roll back so the caller's session stays usable.
        db.rollback()
    return {"MASH", "AUD", "ALD"}


def _auto_skill_alert(db, article, analysis) -> tuple[str, str, str] | None:
    """Auto-route this article to a CI skill and generate its branded alert.

    Returns ``(skill_id, headline, text)`` when a skill confidently matched AND produced
    an alert, else ``None`` (the caller then queues the plain AI-summary alert).

    OFF by default (``auto_skill_alerts``, Admin → Feature flags). A skill costs an LLM
    call and produces a CLIENT-BRANDED document, so it runs only when a human asks for
    one — the article's "Run Skill" button, or the Summarize tab. With the flag off no
    .docx is ever generated in the background, and nothing reaches the review queue (and
    from there a client's inbox) that a person did not deliberately create.

    Best-effort even when on: a skill problem must never block the plain alert or cause
    enrichment to retry.
    """
    if not feature_flags.flag("auto_skill_alerts"):
        return None
    try:
        from app.skill_alerts import run_and_store
        from app.skills_runtime import route_skill

        # Route on the clean category signal — AI headline + summary + title + the lead
        # paragraph (category-rich, low cross-talk); the full body drags in off-category
        # words. Indication-scoped, so a breast-cancer article can only reach a Stemline
        # skill (skills_runtime.skills_for).
        route_text = " ".join(
            p for p in (
                analysis.headline, analysis.summary, article.title,
                (article.cleaned_text or "")[:800],
            ) if p
        )
        skill = route_skill(
            route_text,
            event_type=analysis.event_type,
            indications=list(analysis.indications or []),
        )
        if skill is None:
            return None
        row, result = run_and_store(db, article, skill)
        if row is None or not result.ok:
            return None
        return skill.id, result.headline, result.text
    except Exception:  # noqa: BLE001
        logger.exception("auto-alert skill routing failed for %s", article.id)
        return None


def _maybe_create_realtime_alert(db, article, analysis, priority) -> bool:
    """Auto-raise a pending-review real-time alert when the feed's criteria match.

    The decision is delegated to :func:`app.alert_criteria.should_auto_alert`,
    which honours the per-feed Alert-criteria selections (checked topics +
    additional filters) and falls back to HIGH + alert-worthy event when no
    criteria are configured. Idempotent — at most one real-time alert per
    article. NEVER auto-sends: it lands in the review queue for a human to
    approve, which then delivers it over email + Slack.
    """
    from app.alert_criteria import should_auto_alert

    if not settings.auto_alert_enabled:
        return False
    if not should_auto_alert(db, article, analysis, priority):
        return False
    exists = db.execute(
        select(Alert.id).where(
            Alert.article_id == article.id,
            Alert.alert_type == AlertType.real_time,
        )
    ).first()
    if exists is not None:
        return False

    subject = (analysis.headline or article.title or "CI Scientists Alert")[:512]
    body_bits = [analysis.summary, analysis.competitive_implications]
    if analysis.recommended_action:
        body_bits.append(f"Recommended action: {analysis.recommended_action}")
    body_text = "\n\n".join(b for b in body_bits if b)

    # A matching CI skill can write the alert instead: its branded .docx (stored in
    # MinIO, downloadable from the review queue) plus its house-voice text as the body.
    # OFF by default — see _auto_skill_alert.
    skill = _auto_skill_alert(db, article, analysis)
    skill_id = None
    if skill is not None:
        skill_id, skill_headline, skill_text = skill
        subject = (skill_headline or subject)[:512]
        body_text = skill_text or body_text

    db.add(Alert(
        article_id=article.id,
        alert_type=AlertType.real_time,
        subject=subject,
        body_text=body_text,
        status=AlertStatus.pending_review,
        confidence_threshold_passed=bool((analysis.confidence_score or 0) >= 0.7),
    ))
    logger.info(
        "auto-alert queued (%s, high%s): %s",
        analysis.event_type, f", skill={skill_id}" if skill_id else "", subject[:60],
    )
    return True


@celery_app.task(
    name="workers.enrich_tasks.enrich_article",
    bind=True,
    max_retries=3,
    retry_backoff=True,
)
def enrich_article(self, article_id: str, manual_ship: bool = False,
                   analysis_overrides: dict | None = None,
                   force: bool = False) -> dict:
    """Run structured LLM enrichment, gate on relevance, persist analysis.

    ``manual_ship``/``analysis_overrides`` (defaults reproduce today's behavior
    byte-for-byte) are the CI Scientists Live SHIP path (09 §3): bypass the
    relevance drop for a human-curated artifact, keep its ``event_capture``
    content_type + ship-set ``event_date``, and overwrite the analysis with the
    artifact's headline/summary/so-what/event_type.

    ``force`` re-enriches an already-``filtered_out`` article. It exists for the
    deliberate rescue backfills (``backfill_regulator_reenrich``,
    ``backfill_onclive_kol``) and must never be set by an automated sweep — see
    the resurrection guard below.

    The Manage-Keywords query already filtered for topic; this task asks the
    LLM for a safety-net ``relevant`` verdict and, if false, flips the article
    to ``filtered_out`` so it never appears in the feed. Indication and
    priority come from the keyword row that surfaced the article, NOT the LLM.
    """
    started = time.perf_counter()
    try:
        with SessionLocal() as db:
            article = db.get(Article, article_id)
            if article is None:
                return {"article_id": article_id, "status": "not_found"}

            # ---- Resurrection guard (2026-08-06) --------------------------------
            # A drop is FINAL unless a human asks for a re-run. ``filtered_out`` is
            # set by the recency gate in ``fetch_full_text``, by the relevance gate
            # below, and by the low-quality-title pre-gate; every one of those is a
            # considered verdict that a later enrich has no new information to
            # overturn. Without this, ANY re-dispatch silently un-drops the article
            # and writes feed membership.
            #
            # That is not hypothetical. On 2026-08-06 the KRAS feeds filled with
            # press releases back to 2010: ``reenqueue_stranded_articles`` queued an
            # enrich while the article was still legitimately waiting on a backlogged
            # ``fetch_full_text``; the gate then ran and dropped it; the already-queued
            # enrich landed 46 min later and flipped it back to ``processed``.
            # 55-65% of each KRAS feed was older-than-90-day news imported this way.
            if (article.status == ArticleStatus.filtered_out
                    and not manual_ship and not force):
                return {
                    "article_id": article_id,
                    "status": "filtered_out",
                    "reason": "already_filtered",
                }

            # ---- Idempotency guard (2026-08-07) ---------------------------------
            # This article already HAS an analysis row, so this dispatch is a
            # duplicate. Without this the task would pay for the full LLM call and
            # only THEN fail on ix_article_ai_analysis_article_id — which poisons
            # the SQLAlchemy session (PendingRollbackError), so the task cannot
            # recover, retries every 180s, and repeats the paid call forever.
            #
            # Measured 2026-08-07: 2,687 such failures in 6h on production and
            # 2,856 in 2h on staging, across ~124 articles — more enrich attempts
            # FAILING than succeeding, each one a billed DeepSeek call whose result
            # was discarded. It also consumed ~60% of the 4 enrich slots, which is
            # what starved genuinely-new articles into an 8-hour backlog.
            #
            # The resurrection guard above closes one dispatch path (a drop being
            # re-admitted); this closes the write itself, so ANY duplicate dispatch
            # is a cheap no-op rather than an unbounded paid retry loop.
            #
            # An article left in `processing` WITH an analysis row is the other
            # half of the same story: a previous run inserted the analysis and died
            # before setting the terminal status. Finish it here from what is
            # already stored instead of re-running the model.
            existing_analysis = db.execute(
                select(ArticleAIAnalysis.id).where(
                    ArticleAIAnalysis.article_id == article.id
                )
            ).scalar_one_or_none()
            if existing_analysis is not None and not manual_ship and not force:
                stranded = article.status == ArticleStatus.processing
                if stranded:
                    article.status = ArticleStatus.processed
                    db.commit()
                return {
                    "article_id": article_id,
                    "status": "already_enriched",
                    "recovered_stranded": stranded,
                }

            # Belt-and-braces recency re-check, on the SAME verdict ``fetch_full_text``
            # used (``is_stale_for_source``). The guard above closes the observed race;
            # this closes the class — any present or future path that reaches enrichment
            # without passing the crawl gate still cannot import old news. Only the
            # DATED case: an undated row may simply be awaiting its page fetch, and
            # resolving that is ``fetch_full_text``'s job, not ours.
            if article.source_id is not None and not manual_ship and not force:
                from app.filtering import is_query_api_source, is_stale_for_source
                from app.models.source import Source
                _src = db.get(Source, article.source_id)
                if (_src is not None
                        and not is_query_api_source(_src.url)
                        and is_stale_for_source(
                            article.published_at, _src.scrapegraph_config,
                            article.url, article.publisher)):
                    article.status = ArticleStatus.filtered_out
                    log_filter_drop(db, article.id, "stale")
                    db.commit()
                    return {
                        "article_id": article_id,
                        "status": "filtered_out",
                        "reason": "stale",
                    }

            feed_key = article.feed_key
            # Quality pre-gate: scrapy listing scrapers sometimes emit nav / language-switcher
            # links as "articles" ("português", "SEE ALL NEWS") whose scraped body dumps the whole
            # page — so content routing would wrongly tag them onto a feed (and the trusted-regulator
            # carve-out would then surface them). Drop these outright, before the LLM call. Never
            # applies to a human-curated SHIP artifact.
            from app.materiality import is_low_quality_title
            if is_low_quality_title(article.title) and not manual_ship:
                article.status = ArticleStatus.filtered_out
                log_filter_drop(db, article.id, "low_quality_title")
                db.commit()
                return {
                    "article_id": article_id,
                    "status": "filtered_out",
                    "reason": "low_quality_title",
                }
            # Translate non-English articles (China / Japan / Korea sources, multilingual
            # newswires) to English BEFORE the LLM + content routing run — every downstream stage
            # keyword-matches ENGLISH drug/disease vocabulary, so a Korean/Chinese article about a
            # tracked drug would otherwise match nothing and be dropped. Persists detected_lang +
            # cleaned_text_en on the article (committed below); returns the originals unchanged for
            # English / short / undetectable content. ``title_en`` / ``text_en`` are reused for
            # content routing further down so relevance and routing agree on the same text.
            from app.translation import ensure_english
            title_en, text_en = ensure_english(db, article)
            from app import indications
            enrichment = llm_enrich(
                title_en, text_en, feed_topic=feed_key,
                tracked_areas=indications.llm_vocab_block(db),  # P1-D1: registry-injected relevance vocab
            )
            elapsed_ms = int((time.perf_counter() - started) * 1000)

            # METER the call (2026-08-07). This is the pipeline's only per-article paid LLM
            # call, and it wrote nothing to the llm_usage ledger until now — every row in
            # that table was live_transcription, so when the DeepSeek bill went from ~$10 a
            # month to $6.50 in a DAY there was no internal data to attribute it with. Meter
            # BEFORE the relevance gate below: an article the gate drops was still paid for,
            # and those rejections are the bulk of the spend (PubMed rejects ~97% of what it
            # surfaces), so metering after the gate would hide exactly the wasteful half.
            #
            # Writes on its OWN session, never `db`. record_llm_usage commits, and `db` here
            # is mid-transaction (ensure_english has already staged detected_lang /
            # cleaned_text_en on the article, and the PROMOTE below runs in savepoints) — a
            # commit through it would flush half-finished enrichment state and defeat the
            # error paths that expect to roll back. The ledger is an append-only side table,
            # so an independent session is both correct and the whole isolation story.
            try:
                from app.llm_metering import record_llm_usage
                _u = enrichment.get("usage") or {}
                with SessionLocal() as _mdb:
                    record_llm_usage(
                        _mdb, "enrich",
                        model=enrichment.get("model"),
                        prompt_tokens=int(_u.get("prompt_tokens") or 0),
                        completion_tokens=int(_u.get("completion_tokens") or 0),
                        # None (not 0) when the provider reported nothing, so a NULL in the
                        # ledger reads as "not recorded" rather than "nothing was cached".
                        cache_hit_tokens=_u.get("cache_hit_tokens"),
                        cache_miss_tokens=_u.get("cache_miss_tokens"),
                        indication=feed_key,
                        article_id=article.id,
                    )
            except Exception:  # noqa: BLE001 — metering must never break enrichment
                logger.warning("enrich metering failed for article %s", article_id, exc_info=True)

            # Relevance gate — the cheap LLM safety net for fuzzy keyword
            # matches. Honour the feed's filter config: when the AI relevance
            # filter is switched off, never drop an article on the LLM verdict
            # alone (the keyword + exclude rules are then the only filter).
            #
            # Trusted-KOL-publisher carve-out: the relevance verdict is scoped to the
            # single surfacing feed_topic AND the prompt is written to reject "podcasts /
            # opinion pieces" — which is exactly what an OncLive-style expert interview is.
            # For a curated oncology KOL publisher we never hard-drop on that verdict; the
            # item stays and content routing (article_feeds.is_content) decides which feed(s)
            # it appears in, so bypassing the drop can't force off-topic content into a feed.
            from app.materiality import (
                is_trusted_kol_publisher,
                is_trusted_regulatory_source,
            )
            _trusted_pub = is_trusted_kol_publisher(article.url, article.publisher)
            # Authoritative agency docs (FDA / EMA / MHRA / …) are multi-topic by nature — a
            # PRAC/CHMP agenda or an approval letter lists many drugs — so the single-feed
            # relevance verdict ("is this about breast cancer?") wrongly hard-drops them. Never
            # drop a regulator source on that verdict alone; content routing (is_content) still
            # decides which feed(s) it surfaces in. Same rationale as the trusted-KOL carve-out.
            _trusted_reg = is_trusted_regulatory_source(article.url, article.publisher)
            # CURATED-RULE carve-out (2026-08-07). The same rationale as the two above, but
            # the evidence for it is stronger, so it is worth stating plainly.
            #
            # This verdict is NOT reproducible. Measured on staging: the same article, the
            # same prompt, run twice, disagrees on `relevant` about 4 times in 20 — and
            # temperature=0 makes it WORSE (13/20), because the collation model reasons
            # before answering. So `relevant=false` is, for borderline items, close to a
            # coin flip. Hard-dropping on one flip of it silently loses real news, which is
            # the one failure this product cannot have.
            #
            # An article carrying an article_feeds row with routing_basis='keyword_rule' AND
            # a matched_rule_id was surfaced by a SPECIFIC curated rule — a tracked asset
            # code, an asset+company string an analyst wrote — not by a broad query. That is
            # a deliberate human statement that this asset matters, and it should outrank a
            # non-reproducible model verdict.
            #
            # Scoped, not a gate bypass: over 7 days of production, 761 of 4,444 dropped
            # articles (17%) carry such a rule. The other 83% still drop. And a rescued
            # article is not force-fed into a feed — content routing (article_feeds
            # .is_content) still decides where, if anywhere, it appears, exactly as for the
            # trusted-KOL and regulator carve-outs. Worst case it sits in the corpus,
            # searchable and dedup-able, showing in no feed.
            # Collect the feed KEYS rather than a bare exists(): the carve-out only needs the
            # boolean, but the drop-audit below needs to say WHICH curated rules claimed the
            # article. `rule_matches` (the full text match) is not computed until ~40 lines
            # after the drop, so this query is the only rule evidence available at that point.
            _rule_feeds = sorted({
                fk for (fk,) in db.execute(
                    select(ArticleFeed.feed_key).where(
                        ArticleFeed.article_id == article.id,
                        ArticleFeed.routing_basis == "keyword_rule",
                        ArticleFeed.matched_rule_id.isnot(None),
                    )
                ).all()
            })
            _rule_matched = bool(_rule_feeds)
            fcfg = load_filter_config(db, feed_key)
            if (
                fcfg["ai_relevance_enabled"]
                and not bool(enrichment.get("relevant", True))
                and not _trusted_pub
                and not _trusted_reg
                and not _rule_matched
                and not manual_ship            # SHIP: never drop a human-curated live artifact (09 §3.1)
            ):
                # Before discarding a tracked-company PR from the disease NEWS feed, mine it for
                # forward-looking CORPORATE catalysts (earnings / investor days). These name no
                # disease so they can never pass the news gate, but the competitor's earnings date
                # is a real calendar event — capture it to the catalyst calendar (tied to company
                # + this feed's indication) without letting the PR into the news stream. The
                # upsert is flushed by the db.commit() below; best-effort, never blocks the drop.
                try:
                    from app.catalyst_extract import capture_corporate_catalyst
                    capture_corporate_catalyst(db, article)
                except Exception:  # noqa: BLE001
                    # A failed statement aborts the transaction — roll back and re-load the
                    # article so the drop write below still succeeds. Never block the drop.
                    logger.warning(
                        "corporate-catalyst capture failed for %s", article_id, exc_info=True
                    )
                    db.rollback()
                    article = db.get(Article, article_id)
                if article is None:
                    return {"article_id": article_id, "status": "not_found"}
                article.status = ArticleStatus.filtered_out
                # Keep the verdict that caused the drop. This one is worth storing in full
                # because it is the only non-deterministic gate in the chain (~4/20 self-
                # disagreement), so "why did this vanish?" is answerable only if we kept
                # what the model actually said at the time.
                from app.models.enrichment import FilterLogStage
                log_filter_drop(
                    db, article.id, "llm_relevance_false",
                    stage=FilterLogStage.c_llm,
                    llm_response={
                        "relevant": enrichment.get("relevant"),
                        "feed_topic": feed_key,
                        "model": enrichment.get("model"),
                        "priority_reasoning": enrichment.get("priority_reasoning"),
                    },
                    # The EVIDENCE behind the drop, not just the verdict. `matched_keywords`
                    # holds the FEED KEYS whose curated keyword rules already claimed this
                    # article: empty means no analyst rule wanted it and the drop is
                    # uncontroversial; non-empty means the model dropped something a curated
                    # rule had claimed, which is exactly the set worth reviewing. All-empty
                    # entities alongside model='heuristic-fallback' is the fingerprint of a
                    # provider outage rather than a judgement — invisible at the decision
                    # point until now.
                    matched_keywords=_rule_feeds or None,
                    entities_found={
                        "companies": enrichment.get("companies") or [],
                        "products": enrichment.get("products") or [],
                        "molecules": enrichment.get("molecules") or [],
                        "trial_ids": enrichment.get("trial_ids") or [],
                        "event_type": enrichment.get("event_type"),
                        "word_count": article.word_count,
                    },
                )
                db.commit()
                return {
                    "article_id": article_id,
                    "status": "filtered_out",
                    "reason": "llm_relevance_false",
                }

            # Content-based indication assignment (S012): the indication is
            # what the article is actually ABOUT, not which feed surfaced it.
            # The content guess (title+body vs the indication vocabulary) wins
            # when it validates against the enabled therapy areas; the feed key
            # is only a weak, flagged fallback prior — so an off-topic CT.gov
            # trial surfaced by the MASH feed no longer gets stamped MASH.
            from app.materiality import (
                derive_content_type,
                derive_feed_category,
                derive_source_tier,
                is_administrative,
                is_subject,
                tag_indications,
            )

            # P1-D4: one tagging brain — a registry keyword scan widened by ontology
            # resolution of both the keyword hits AND the LLM's free-text disease
            # labels (P1-D2), intersected with the enabled keys. Off-topic -> [].
            # Match the analyst keyword rules ONCE. Two things downstream need it — content
            # routing (which feeds this article belongs to) and the priority band (which row
            # claimed it) — and matching is the most expensive non-LLM step in enrichment: a
            # regex pass over every rule of every feed, ~140ms/article against staging's 1,341
            # rules. Computing it here and handing it to both keeps that cost paid once.
            rule_matches = _matched_rules_all_feeds(
                db, title_en, text_en, entities=_entity_haystack(enrichment))
            content_inds = tag_indications(
                db, title_en, text_en,  # English text so CJK content keyword-matches tracked vocab
                llm_labels=enrichment.get("indications"),
                rule_matches=rule_matches,
            )
            # Feed-SCOPE gate: a keyword scan tags the feed an article is ABOUT, but
            # cannot express a feed's clinical SUB-scope. BC_HRP is HR+/HER2- disease
            # + commercial/clinical intelligence only — so drop a BC_HRP membership
            # for an other-subtype (TNBC / HER2+), non-therapeutic (surgery / imaging
            # / radiotherapy / survivorship), bench-science, or cross-tagged other-
            # cancer item. An explicit HR+/HER2- signal always keeps the item, so a
            # real development is never dropped. No-op for feeds with no scope gate.
            from app.feed_scope import apply_scope_gates
            _kf = enrichment.get("key_facts")
            _scope_body = " ".join(filter(None, [
                enrichment.get("summary"),
                " ".join(_kf) if isinstance(_kf, list) else (_kf or ""),
            ]))
            _scope_dropped: dict = {}
            content_inds = apply_scope_gates(
                content_inds, title_en,
                products=enrichment.get("products"),
                molecules=enrichment.get("molecules"),
                body=_scope_body,
                dropped=_scope_dropped,
            )
            if _scope_dropped:
                # The gates always computed a precise reason and apply_scope_gates threw every one
                # away, so "why is this not in my feed?" had no answer anywhere. Now it is at least
                # in the log, keyed by article, and countable.
                logger.info("scope gate dropped %s for %s: %s", list(_scope_dropped),
                            article_id, _scope_dropped)

            # ── ADMISSION (analyst rule, 2026-08-13) ──────────────────────────────────────
            # "If the AI is able to scrape out the whole article, then the keyword match should be
            #  there, and that should be the only way the news gets into the feed. If it is not
            #  able to fetch the whole article and has to decide on the title itself, then the AI
            #  should take the call."
            #
            # Today the dominant route in is the body-wide vocabulary scan inside tag_indications:
            # any tracked phrase anywhere in the text admits the article, with no analyst rule
            # involved. Measured on 300 live BC_HRP articles, 52% arrives that way — the article
            # appears with no band, because no row claimed it. This makes the analyst's sheet the
            # gate it was always meant to be.
            #
            # FLAG-GATED, DEFAULT OFF, and per feed. This is the single most consequential change
            # in the pipeline: afterwards a missing sheet row costs the STORY, not just the label.
            # It stays dark until the discovery and sheet gaps are closed and measured.
            _admit_feeds = [] if manual_ship else [
                _fk for _fk in content_inds if feature_flags.admission_enabled(_fk)
            ]
            if _admit_feeds:
                _full_text = (article.word_count or 0) >= _MIN_ADMISSION_WORDS
                # ADMISSION uses a weaker test than BANDING, deliberately.
                #
                # The band must keep the full AND — `Roche AND paracetamol` marked HIGH must not be
                # inherited by an article that only says "paracetamol". Admission is a different
                # question: "is this about something we track?"
                #
                # Measured on staging with the full AND as the admission test: "A Phase II Trial to
                # Improve Safety of Capivasertib for HR+/HER2- Metastatic Breast Cancer" was
                # REFUSED. Capivasertib is tracked, the scope phrase is in the title, the asset
                # column hit on raw text — but the row also demands `AstraZeneca`, which a CT.gov
                # registry listing never carries in its body, and the LLM extracted no companies at
                # all from it. A perfect in-scope trial for a tracked drug, excluded for not naming
                # the manufacturer. That is the opposite of the goal.
                #
                # So a TOPICAL hit (asset / indication / trial acronym) admits; only the complete
                # row bands. An article admitted this way that no row claimed keeps `ignore`, which
                # is the honest description of it.
                from app.keyword_rules import topical_feeds_for_text
                _ents = _entity_haystack(enrichment)
                _topical = topical_feeds_for_text(db, title_en, text_en, entities=_ents)
                _kept, _refused = [], {}
                for _fk in content_inds:
                    if _fk not in _admit_feeds:
                        _kept.append(_fk)      # this feed has not opted in
                    elif rule_matches.get(_fk) is not None or _fk in _topical:
                        _kept.append(_fk)                       # an analyst term claimed it
                    elif not _full_text:
                        # Title-only. Try the analyst's own rules against the TITLE before handing
                        # the decision to the model — the rule is the same rule, it simply has less
                        # text to work with, and a title match is far better evidence than a
                        # verdict that self-disagrees ~4 times in 20.
                        if (_matched_rules_all_feeds(db, title_en, "",
                                                     entities=_ents).get(_fk) is not None
                                or _fk in topical_feeds_for_text(db, title_en, "", entities=_ents)):
                            _kept.append(_fk)
                        elif (enrichment.get("model") or "") == "heuristic-fallback":
                            # The model never actually ran — a provider outage returns
                            # relevant=True with empty entities. Undecided is NOT relevant; a
                            # billing lapse must not admit everything it could not read.
                            _refused[_fk] = "title-only, enrichment unavailable"
                        elif bool(enrichment.get("relevant", True)):
                            _kept.append(_fk)                   # the AI takes the call
                        else:
                            _refused[_fk] = "title-only, AI said not relevant"
                    else:
                        _refused[_fk] = "full text, no keyword rule matched"
                if _refused:
                    logger.info("admission refused %s for %s: %s", list(_refused),
                                article_id, _refused)
                content_inds = _kept

            vocab = _indication_vocabulary(db)
            valid_content_inds = [i for i in content_inds if i in vocab]
            if valid_content_inds:
                indications = valid_content_inds
                indication_source = "content"
                indication_confidence = float(
                    enrichment.get("confidence_score") or 0.7
                )
            else:
                # No validated content signal — fall back to the feed key as a weak
                # prior, flagged via indication_source + low confidence. (The LLM's
                # raw free-text labels were already resolved by tag_indications above;
                # they are NOT written here as keys — P1-D2.)
                indications = [feed_key] if feed_key else []
                indication_source = "feed_prior"
                indication_confidence = 0.3

            # Priority — inherited VERBATIM from the analyst keyword row that matched.
            #
            # The band is a property of the whole AND-combination row, not of the event: a row
            # `company=Roche AND asset=paracetamol` marked HIGH makes every article it surfaces
            # HIGH, while `company=Roche AND asset=cyclopara` marked LOW makes an otherwise
            # identical story LOW. Nothing is computed, capped or demoted. This replaced a
            # weight-sum over `priority_rule_weights` plus a floor that silently downgraded a
            # configured HIGH to MEDIUM; both are gone, and so is the notion that the system
            # knows better than the person who wrote the rule.
            #
            # `rules_for_text` returns the highest-priority matching row per feed for free — its
            # rule lists are pre-sorted high→medium→low and the matcher takes the first hit.
            matched_rule = rule_matches.get(feed_key) if feed_key else None
            priority, priority_basis = _band_for_article(matched_rule, article)
            score = _BAND_SCORE.get(priority, 0)  # legacy shim, see _BAND_SCORE

            # Debuggable reasoning: which row decided the band, plus the LLM's own take.
            _llm_reason = enrichment.get("priority_reasoning") or ""
            priority_reasoning = (f"{_llm_reason} | {priority_basis}").strip(" |")

            llm_signal_raw = (enrichment.get("llm_signal") or "low").lower()
            llm_signal = {
                "high": PriorityLLMSignal.high,
                "medium": PriorityLLMSignal.medium,
            }.get(llm_signal_raw, PriorityLLMSignal.low)

            analysis = ArticleAIAnalysis(
                article_id=article.id,
                headline=enrichment.get("headline"),
                summary=enrichment.get("summary"),
                key_facts=enrichment.get("key_facts"),
                event_type=enrichment.get("event_type"),
                companies=enrichment.get("companies"),
                products=enrichment.get("products"),
                molecules=enrichment.get("molecules"),
                therapy_areas=enrichment.get("therapy_areas"),
                indications=indications,
                indication_source=indication_source,
                indication_confidence=indication_confidence,
                feed_prior=feed_key or None,
                geography=enrichment.get("geography"),
                regulatory_body=enrichment.get("regulatory_body"),
                trial_ids=enrichment.get("trial_ids"),
                trial_phase=enrichment.get("trial_phase"),
                competitive_implications=enrichment.get("competitive_implications"),
                affected_assets=enrichment.get("affected_assets"),
                priority=priority,
                priority_score=score,
                priority_llm_signal=llm_signal,
                priority_reasoning=priority_reasoning,
                business_impact=enrichment.get("business_impact"),
                recommended_action=enrichment.get("recommended_action"),
                confidence_score=enrichment.get("confidence_score"),
                model_version=enrichment.get("model") or "unknown",
                prompt_version=PROMPT_VERSION,
                processing_time_ms=elapsed_ms,
                tokens_used=enrichment.get("tokens_used"),
            )
            # Feed redesign (Phase 0): classify + grade so the feed sorts and the
            # Coverage views/filters work without a separate backfill pass.
            # Override the LLM when it mislabels a non-CI administrative filing
            # (equity grants, 10b5-1) as a material event — so materiality drops
            # and the leadership brief / agent exclude it deterministically.
            if is_administrative(article.title):
                analysis.event_type = "administrative"
            # SHIP passthrough (09 §3.3): a live-capture article keeps its ship-set
            # content_type='event_capture' — derive_content_type is URL-only and would
            # otherwise clobber it back to 'news'.
            ctype = ("event_capture" if article.content_type == "event_capture"
                     else derive_content_type(article.url))
            article.content_type = ctype
            article.source_tier = derive_source_tier(article.url, article.publisher)
            # Reader-facing category bucket for the feed's category filter. Uses the
            # Source's source_type when a Source row exists (Google-News items have
            # none — the host/publisher heuristics classify those); event_type is the
            # enrichment's, already admin-overridden above.
            _src_type = None
            if article.source_id:
                from app.models.source import Source
                _src = db.get(Source, article.source_id)
                _src_type = _src.source_type.value if _src and _src.source_type else None
            article.feed_category = derive_feed_category(
                article.url, article.publisher, ctype, analysis.event_type, _src_type,
            )
            if not manual_ship:
                # Rank by the TRUE publish date; leave NULL when undated (don't fall back to
                # scraped_at, which would lift undated items to the top of the feed as if fresh).
                article.event_date = article.published_at
            # (manual_ship keeps the ship-set event_date = live_events.starts_at, 09 §2)
            # Judged on the SAME English text routing and the relevance gate used, so the three
            # cannot disagree about what the article says. word_count drives the short-body
            # carve-out: a blocked full-text fetch must never read as "off topic".
            analysis.subject_match = is_subject(
                db, feed_key, ctype, article.title, indications,
                body=text_en, word_count=article.word_count,
            )
            # DERIVE (P2 CUTOVER, decision B): content_indications[] is now a derived CACHE
            # of the authoritative article_feeds membership plane, not a direct content-scan
            # write (mechanism #2 / r4-fleet-coordinator.md §2c). Seed it with the raw content
            # guess as a FAIL-SAFE; the PROMOTE+DERIVE below overwrites it from the plane. If
            # that step fails, the array keeps this value (never empty). Off-topic -> [].
            analysis.content_indications = content_inds
            # SHIP overrides (09 §3.2): our curated artifact fields win over the generic
            # enrichment; subject_match + manual indication so materiality lands high and the
            # item is unambiguously ours. Applied BEFORE scoring so materiality reflects them.
            if manual_ship and analysis_overrides:
                ov = analysis_overrides
                if ov.get("headline"):
                    analysis.headline = ov["headline"]
                if ov.get("summary"):
                    analysis.summary = ov["summary"]
                if ov.get("event_type"):
                    analysis.event_type = ov["event_type"]
                if ov.get("competitive_implications"):
                    analysis.competitive_implications = ov["competitive_implications"]
                if ov.get("companies"):
                    analysis.companies = ov["companies"]
                analysis.subject_match = True
                analysis.indication_source = "manual"
                analysis.indication_confidence = 1.0
                if ov.get("affected_assets"):
                    _cur = list(analysis.affected_assets or [])
                    analysis.affected_assets = list(dict.fromkeys(_cur + list(ov["affected_assets"])))
            # No materiality write. The 0-100 score is gone: it read as a second, competing
            # importance number next to the band and nobody could say what it meant, so the
            # card carries one signal now — the analyst's band. `subject_match` and
            # `source_tier` are still derived above; they remain useful as filters and as
            # alert-pass inputs.
            db.add(analysis)
            # PROMOTE (P2-2.4) then DERIVE (P2 cutover): write the content-derived membership
            # into the authoritative article_feeds plane, then cache it back into the
            # content_indications array — so article_feeds is the SOURCE and the array is the
            # cache. The single-row ingest carve-out (mechanism #2 / r4-fleet-coordinator.md:134,
            # §2c) — not a fleet rewrite, no plane lock. feed_keys_for derives the FULL plane
            # membership (every routing_basis), the SAME rule as the N1.05 bulk reconciler
            # (app/reconcile.py), so ingest and the batch DERIVE never disagree. PROMOTE is
            # isolated in a SAVEPOINT; the whole step is best-effort so an article_feeds hiccup
            # can never fail enrichment (the array keeps its fail-safe value above).
            try:
                from app.membership import content_feed_keys_for, promote_article_feeds
                with db.begin_nested():
                    promote_article_feeds(db, article.id, content_inds)
                # Cache the CONTENT (about-ness) membership only, not the full surfacing∪content
                # union — so content_indications never carries an off-topic shared-source feed
                # (the cross-feed leak fix; B2). Surfacing membership still lives on article_feeds.
                content = content_feed_keys_for(db, article.id)
                analysis.content_indications = content
                # PER-FEED BAND. `analysis.priority` is a single scalar taken from the article's
                # ONE surfacing feed, but `rule_matches` already holds the matched row for EVERY
                # feed and the rest was being discarded. That mattered twice: an article in three
                # feeds showed two of them a band set by a different feed's rule, and
                # `decide_alert` — which runs per feed — indexed the alert matrix with that same
                # scalar, so feed B's matrix was read at feed A's column.
                #
                # Written AFTER promote_article_feeds, because its step (3) DELETEs demoted rows
                # and would otherwise take these updates with it. Written explicitly as 'ignore'
                # rather than left NULL, so "no row claimed it here" stays distinguishable from
                # "never computed".
                from sqlalchemy import text as _sql
                for _fk in content:
                    _band, _ = _band_for_article(rule_matches.get(_fk), article)
                    db.execute(_sql(
                        "UPDATE article_feeds SET keyword_priority = :b "
                        "WHERE article_id = :a AND feed_key = :f "
                        "  AND keyword_priority IS DISTINCT FROM :b"),
                        {"b": _band.value, "a": str(article.id), "f": _fk})
                # Keep the scalar Article.feed_key consistent with the content routing — readers
                # that still use the scalar (alert_criteria auto-alert gate, dedup, and the
                # relevance re-enrich topic) must point at a feed the article is actually ABOUT.
                # Prefer the SURFACING feed when the article is a genuine content member of it —
                # it is the most trustworthy primary. Only when the surfacing feed is NOT a content
                # member (surfaced by X, actually about Y) do we pick another: the feed the article
                # is the SUBJECT of, falling back to registry order. This replaces the old
                # min-registry-position pick, which made the lowest-position feed (e.g. MASH at
                # position 0) the primary for a breast-cancer article that merely name-dropped a
                # term, then poisoned the relevance re-enrich (feed_topic=MASH -> "not relevant to
                # MASH" -> filtered_out).
                if content:
                    from app import indications as _ind
                    order = {k: i for i, k in enumerate(_ind.get_enabled_keys(db))}
                    if feed_key and feed_key in content:
                        primary = feed_key
                    else:
                        subj = [
                            k for k in content
                            if is_subject(db, k, ctype, article.title, indications,
                                          body=text_en, word_count=article.word_count)
                        ]
                        primary = min(subj or content, key=lambda k: order.get(k, 1_000))
                    if primary and article.feed_key != primary:
                        article.feed_key = primary
            except Exception as promo_exc:  # noqa: BLE001
                logger.warning("article_feeds PROMOTE/DERIVE failed for %s: %s", article.id, promo_exc)
            # Persist the LLM-extracted entities as queryable, alias-normalized
            # article_entities rows (Plan.txt §6).
            persist_article_entities(
                db, article.id, enrichment,
                confidence=enrichment.get("confidence_score"),
            )
            article.status = ArticleStatus.processed
            # NO alert decision here any more. Alerting is a separate pass that runs AFTER the
            # article has landed (workers/alert_tasks.decide_alert): it needs the article to be
            # visible, it needs an LLM read of the article against the feed's ticked criteria
            # labels, and deciding it inline meant the verdict was reached one statement before
            # the only commit — against a feed_key that PROMOTE may since have rewritten.
            db.commit()

            # Fire any user-defined event-triggered workflows that match.
            try:
                from app.workflows_runtime import fire_event_workflows
                fire_event_workflows(db, article.id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("fire_event_workflows failed: %s", exc)

            generate_embedding.delay(str(article.id))

            # Guarantee the CT.gov version-to-version change is computed for every
            # trial-update we capture, so the feed item + article page can show the
            # exact diff. Async on the polite ``ctgov`` lane; best-effort.
            if article.content_type == "trial_update":
                from app.trial_change_feed import extract_nct
                if extract_nct(article.canonical_url, article.url):
                    celery_app.send_task(
                        "workers.intelligence_tasks.compute_trial_change_for_article",
                        args=[str(article.id)], queue="ctgov",
                    )

            return {
                "article_id": article_id,
                "priority_score": score,
            }

    except Exception as exc:  # noqa: BLE001
        logger.exception("enrich_article failed for %s", article_id)
        raise self.retry(exc=exc) from exc


@celery_app.task(name="workers.enrich_tasks.reenqueue_stranded_articles")
def reenqueue_stranded_articles(max_age_minutes: int = 15, limit: int = 300,
                                stuck_fetch_minutes: int = 360) -> dict:
    """Self-heal: re-dispatch enrichment for articles stuck in ``processing``.

    The happy path is fetch -> fetch_full_text -> ``enrich_article``, which flips
    the article to ``processed`` / ``filtered_out`` within seconds. But a worker
    restart (deploy, crash, or the health-watchdog recreating the container)
    drops any in-flight ``enrich_article`` task — and NOTHING else ever retries
    it, so the article is stranded in ``processing`` forever with full text but
    no ``article_ai_analysis`` (and is therefore invisible in the feed, which
    INNER-JOINs the analysis). This happened twice on 2026-06-24 (98 then 56
    articles, each needing a manual re-enqueue).

    This periodic sweep re-dispatches ``enrich_article`` for every article still
    ``processing`` after ``max_age_minutes`` (well past the few-second happy
    path). ``limit`` bounds the burst so a large backlog drains over several
    ticks instead of flooding the enrich queue at once.

    **Only once ``fetch_full_text`` has finished with the row.** The original
    sweep defined "stranded" as ``processing`` + older than 15 min — which is
    also exactly what a perfectly healthy article waiting in a backlogged fetch
    queue looks like. On 2026-08-06 the KRAS onboarding put ``fetch_full_text``
    2h+ behind; the sweep enriched articles the recency gate had not yet judged,
    and its enrich landed AFTER the gate's drop, undoing it. It also re-picked
    the same rows every tick (they stay ``processing`` until the fetch runs),
    hitting the 300 cap on 11 consecutive runs and duplicate-enriching rows —
    the "swept article stops matching next tick" claim this docstring used to
    make was simply false under backlog. Gating on the raw document's terminal
    ``extraction_status`` fixes both: it is precisely the "fetch_full_text is
    done, enrichment is what went missing" condition the sweep was written for.

    A raw doc stuck ``pending`` is the OTHER failure (the fetch task itself was
    dropped), so it is re-dispatched to ``fetch_full_text`` rather than skipped —
    at a deliberately longer ``stuck_fetch_minutes`` so a merely-backlogged queue
    is left alone to drain.
    """
    from app.models.document import ExtractionStatus, RawDocument
    from workers.crawl_tasks import fetch_full_text

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=max_age_minutes)
    fetch_cutoff = now - timedelta(minutes=stuck_fetch_minutes)
    with SessionLocal() as db:
        ids = db.execute(
            select(Article.id)
            .outerjoin(RawDocument, RawDocument.id == Article.raw_doc_id)
            .where(
                Article.status == ArticleStatus.processing,
                Article.created_at < cutoff,
                # No raw doc (RSS / Google-News / API rows never had one) or the
                # fetch has reached a terminal state — either way the recency gate
                # has had its say and enrichment is the only missing step.
                or_(
                    Article.raw_doc_id.is_(None),
                    RawDocument.extraction_status != ExtractionStatus.pending,
                ),
            )
            .order_by(Article.created_at.asc())
            .limit(limit)
        ).scalars().all()
        stuck_raw = db.execute(
            select(RawDocument.id)
            .join(Article, Article.raw_doc_id == RawDocument.id)
            .where(
                Article.status == ArticleStatus.processing,
                RawDocument.extraction_status == ExtractionStatus.pending,
                Article.created_at < fetch_cutoff,
            )
            .order_by(Article.created_at.asc())
            .limit(limit)
        ).scalars().all()
    for aid in ids:
        enrich_article.delay(str(aid))
    for rid in stuck_raw:
        fetch_full_text.delay(str(rid))
    if ids:
        logger.info(
            "reenqueue_stranded_articles: re-dispatched enrich for %d stranded "
            "(processing > %d min, fetch complete)", len(ids), max_age_minutes,
        )
    if stuck_raw:
        logger.info(
            "reenqueue_stranded_articles: re-dispatched fetch_full_text for %d raw "
            "doc(s) stuck pending > %d min", len(stuck_raw), stuck_fetch_minutes,
        )
    return {"reenqueued": len(ids), "refetched": len(stuck_raw)}


@celery_app.task(name="workers.enrich_tasks.generate_embedding")
def generate_embedding(article_id: str) -> dict:
    """Embed an article, then run Level-3 semantic dedup.

    The embedding powers semantic search and dedup. Once computed, the article
    is compared against recent same-feed articles — a near-identical match (a
    paraphrased republication) flags this article as a duplicate so the feed
    shows the story once, not five times.
    """
    from app.dedup import find_semantic_duplicate, mark_duplicate
    from app.embeddings import active_model_name, embed_text

    with SessionLocal() as db:
        article = db.get(Article, article_id)
        if article is None:
            return {"article_id": article_id, "status": "not_found"}

        # Idempotency — never embed an article twice (a second row would make
        # it appear twice in semantic search).
        already = db.execute(
            select(ArticleEmbedding.id).where(
                ArticleEmbedding.article_id == article.id
            )
        ).first()
        if already is not None:
            return {"article_id": article_id, "status": "already_embedded"}

        # Embed the NORMALISED story (AI headline + summary), not the raw body.
        # The same FDA action written by five outlets has five different bodies
        # but nearly-identical AI summaries — so embedding the summary is what
        # lets Level-3 dedup actually collapse the same story across sources.
        analysis = db.execute(
            select(ArticleAIAnalysis).where(
                ArticleAIAnalysis.article_id == article.id
            )
        ).scalar_one_or_none()
        if analysis is not None and (analysis.headline or analysis.summary):
            embed_input = " ".join(
                p for p in (analysis.headline, analysis.summary) if p
            )
        else:
            embed_input = article.cleaned_text or article.title or ""
        vector = embed_text(embed_input)
        if vector is None:
            # No embedding (no key / API error) — skip silently; the article
            # stays fully usable, just not semantically searchable.
            return {"article_id": article_id, "status": "embedding_skipped"}

        db.add(
            ArticleEmbedding(
                article_id=article.id,
                embedding=vector,
                model_name=active_model_name(),
            )
        )

        outcome = "embedded"
        dup = find_semantic_duplicate(db, article, vector)
        if dup is not None:
            primary, similarity = dup
            # ingest carve-out (guard_plane=False): mark + fold this article's article_feeds
            # membership onto the primary + inline re-DERIVE the primary's cache (P2-D2 / G26).
            mark_duplicate(db, article, primary, similarity)
            outcome = "duplicate"

        db.commit()
    return {"article_id": article_id, "status": outcome}


@celery_app.task(name="workers.enrich_tasks.create_alert")
def create_alert(article_id: str) -> dict:
    """Create a real-time alert in the human review queue (never auto-sent)."""
    with SessionLocal() as db:
        article = db.get(Article, article_id)
        if article is None:
            return {"article_id": article_id, "status": "not_found"}

        analysis = db.execute(
            select(ArticleAIAnalysis).where(
                ArticleAIAnalysis.article_id == article.id
            )
        ).scalar_one_or_none()

        subject = (analysis.headline if analysis else None) or article.title
        alert = Alert(
            article_id=article.id,
            alert_type=AlertType.real_time,
            subject=subject,
            body_text=(analysis.summary if analysis else None),
            status=AlertStatus.pending_review,
            confidence_threshold_passed=bool(
                analysis and (analysis.confidence_score or 0) >= 0.7
            ),
        )
        db.add(alert)
        db.commit()
        db.refresh(alert)
    return {"article_id": article_id, "alert_id": str(alert.id)}


@celery_app.task(name="workers.enrich_tasks.run_newsletter_digest")
def run_newsletter_digest() -> dict:
    """Daily 07:00 UTC — bundle the last 24h of processed articles into a digest.

    Articles are grouped into the six newsletter sections by their enrichment
    ``event_type``. The digest is created as a ``pending_review`` Alert — like
    every other alert it is emailed only once a reviewer approves it (no
    auto-send), via the review-queue approve action.
    """
    import html as _html

    from app.email_sender import wrap_html

    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    today = datetime.now(timezone.utc).date()

    with SessionLocal() as db:
        rows = db.execute(
            select(Article, ArticleAIAnalysis)
            .outerjoin(
                ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id
            )
            .where(
                Article.status == ArticleStatus.processed,
                Article.created_at >= cutoff,
            )
            .order_by(Article.created_at.desc())
        ).all()
        if not rows:
            logger.info("Newsletter digest: nothing to send")
            return {"articles": 0, "alert_id": None}

        # Bucket each article into its newsletter section by event_type.
        buckets: dict[str, list] = {}
        for article, analysis in rows:
            event_type = (analysis.event_type if analysis else None) or "other"
            section = _DIGEST_FALLBACK_SECTION
            for name, types in _DIGEST_SECTIONS:
                if event_type in types:
                    section = name
                    break
            buckets.setdefault(section, []).append((article, analysis))

        section_order = [name for name, _ in _DIGEST_SECTIONS]
        section_order.append(_DIGEST_FALLBACK_SECTION)

        html_parts: list[str] = []
        text_parts: list[str] = []
        for name in section_order:
            items = buckets.get(name)
            if not items:
                continue
            html_parts.append(
                f'<h2 style="margin:22px 0 8px;font-size:14px;color:#0f766e;'
                f'border-bottom:1px solid #e2e8f0;padding-bottom:4px;">'
                f"{_html.escape(name)} ({len(items)})</h2>"
            )
            text_parts.append(f"\n{name} ({len(items)})")
            for article, analysis in items:
                title = _html.escape(article.title or "(untitled)")
                url = _html.escape(article.url or "#")
                summary = _html.escape(
                    ((analysis.summary if analysis else None) or "")[:240]
                )
                html_parts.append(
                    f'<p style="margin:0 0 12px;line-height:1.5;">'
                    f'<a href="{url}" style="color:#0f172a;font-weight:600;'
                    f'text-decoration:none;">{title}</a>'
                    + (
                        f'<br><span style="color:#64748b;font-size:13px;">{summary}</span>'
                        if summary
                        else ""
                    )
                    + "</p>"
                )
                text_parts.append(f"- {article.title}\n  {article.url}")

        body_html = wrap_html(f"Daily CI Digest — {today}", "".join(html_parts))
        body_text = "\n".join(text_parts).strip()

        digest = Alert(
            article_id=rows[0][0].id,
            alert_type=AlertType.digest,
            subject=f"CI Scientists digest — {len(rows)} items ({today})",
            body_html=body_html,
            body_text=body_text,
            status=AlertStatus.pending_review,
        )
        db.add(digest)
        db.commit()
        db.refresh(digest)
    return {"articles": len(rows), "alert_id": str(digest.id)}


# --------------------------------------------------------------------------
# Scoring helpers. LLM enrichment lives in app/llm.py; the hybrid priority
# score lives in app/priority.py; embeddings + dedup in app/embeddings.py
# and app/dedup.py.
# --------------------------------------------------------------------------
# The priority band is inherited from the matched keyword row by _band_for_article above.
