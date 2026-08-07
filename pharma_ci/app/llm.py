"""Multi-provider LLM access for relevance gating, enrichment and alerts.

Two independently-configurable *profiles* exist (see ``app.models.ai_config``):

* ``collation`` — drives ``relevance_gate`` + ``enrich`` (runs on every
  article, so it defaults to a free local model).
* ``alert``     — drives ``run_template`` + ``humanize_text`` (the
  Trigger-Alert button; defaults to OpenAI for quality).

Each profile picks one of five providers — ``openai`` / ``ollama`` (local) /
``anthropic`` / ``gemini`` / ``deepseek`` — plus a model name. The active
configuration is read from the ``ai_model_configs`` DB table; when a profile
has no row, the environment defaults in ``app.config`` are used.

DEGRADES GRACEFULLY. If a profile resolves to a provider with no usable key
(or the provider call fails), the original heuristic fallbacks run, so the
pipeline keeps working un-keyed.
"""
from __future__ import annotations

import json
import logging
import re

from app import claude_subscription
from app.config import settings
from app.crypto import decrypt_secret

logger = logging.getLogger(__name__)

# Profile names — the keys of the ai_model_configs table.
PROFILE_COLLATION = "collation"
PROFILE_ALERT = "alert"
# The client-ready branded .docx (skills_runtime._llm_spec) and NOTHING else.
# Split out of `alert` deliberately: `alert` is the DEFAULT profile of
# classify_json(), so it also drives catalyst_extract / entity_intel on EVERY
# ingested article, plus RAG / foresight / battlecards. Pointing the document
# toggle at `alert` would therefore change all of those too — and, on the Claude
# subscription backend, fork a CLI process per article. `document` inherits the
# alert profile until it is explicitly changed, so today's behaviour is unchanged.
PROFILE_DOCUMENT = "document"
# Drives the listing monitor's LLM extraction (Scrapegraph-ai fallback) — the
# model used when a page must be read by an LLM to find article links. Kept
# separate so it can run on a cheap/local model independent of enrichment.
PROFILE_SCRAPE = "scrape"
# CI Scientists Live — two switchable TEXT roles (DOCS 17 §3). Ordinary chat/JSON
# completions, so they reuse the ai_model_configs dispatch verbatim (no new code
# in _chat). Audio transcription is a different modality and lives elsewhere
# (app/live/transcription.py) — never routed through this module.
PROFILE_EVENT_STRUCTURING = "event_structuring"
PROFILE_EVENT_EXEC_SUMMARY = "event_exec_summary"

# A real cloud key is far longer than this; shorter values are placeholders.
_MIN_KEY_LEN = 20

# Hard caps on characters of article body sent to a model.
_MAX_BODY_CHARS = 8000
_MAX_TEMPLATE_BODY_CHARS = 16000

# Wall-clock timeout (seconds) on EVERY LLM API call. Without it a stalled
# provider response hangs the calling task forever — the 2026-06-17 ingestion
# freeze was enrich_article stuck on a no-timeout DeepSeek call, which (with no
# Celery time limit either) deadlocked all 8 worker slots. Belt to the Celery
# time-limit braces.
_LLM_TIMEOUT_S = 60

# --------------------------------------------------------------------------
# RELEVANCE CRITERIA — the single place to swap in the detailed criteria form.
# --------------------------------------------------------------------------
# P1-D1: the tracked-areas list is INJECTED at call time from the registry
# (indications.llm_vocab_block), so a newly-onboarded indication's articles pass
# relevance with no prompt edit. _DEFAULT_TRACKED_AREAS is the no-DB fallback
# (the seeded defaults + the obesity/cardiometabolic competitive adjacency note).
_DEFAULT_TRACKED_AREAS = """\
  - MASH  (metabolic dysfunction-associated steatohepatitis; also MASLD / NASH / NAFLD / fatty liver)
  - AUD   (alcohol use disorder)
  - ALD   (alcohol-associated / alcoholic liver disease, incl. alcoholic hepatitis)
  - Obesity / cardiometabolic — GLP-1, GIP and amylin agonists and weight-management
    drugs (e.g. semaglutide, tirzepatide, retatrutide). Tracked because these assets
    compete directly in, and are pipeline-adjacent to, MASH."""

RELEVANCE_CRITERIA = """\
You are filtering news for a pharmaceutical COMPETITIVE INTELLIGENCE team that
tracks these therapeutic areas:
{tracked_areas}

An article is RELEVANT only if its PRIMARY SUBJECT is a substantive scientific,
clinical, regulatory, or strategic-pharma development such as:
  - regulatory action (FDA/EMA/MHRA approval, CRL, designation, label change, warning letter)
  - clinical trial results, readouts, starts, or stops — with mechanism / endpoint detail
  - drug pipeline / asset updates that describe the science or the asset itself
  - M&A, licensing, or partnership deals that change the competitive landscape
  - commercial launches, label expansions, or market-access decisions
  - safety signals
AND it relates to one of the tracked therapeutic areas above, or a company/asset
competing in or pipeline-adjacent to them.

NOT relevant (set relevant=false even when the indication or a drug name appears):
  - Stock-price / valuation / "what this means for shareholders" / target-price commentary
  - Quarterly earnings recaps, revenue beats, sales growth analysis, analyst rating changes
  - Generic investing or trading content; "is X stock a buy?" pieces
  - Generic health, wellness, or lifestyle content
  - Job postings, conference logistics, podcasts, opinion / blog pieces with no hard news
  - Routine SEC filings with no substantive news
  - Press-release rewrites that only restate prior-quarter financial metrics
  - Articles whose title or framing is dominated by ticker symbols, financial ratios, or
    Wall Street estimates — even if the drug is mentioned in passing

Rule of thumb: if a CI analyst would learn nothing new about the SCIENCE, the
DRUG, the TRIAL, or the COMPETITIVE LANDSCAPE — and would only learn something
about the STOCK or investor sentiment — set relevant=false.
"""


# --------------------------------------------------------------------------
# Profile resolution — read the active config for a process.
# --------------------------------------------------------------------------
def _profile_defaults(profile: str) -> dict:
    """Environment-driven defaults used when the DB has no row for a profile."""
    if profile == PROFILE_DOCUMENT:
        # No row yet → inherit whatever `alert` currently RESOLVES to (its DB row
        # included, not just the env defaults). That makes the .docx byte-identical
        # to today until someone actually changes the Document Generation card —
        # falling back to the env defaults here would silently downgrade an existing
        # deployment whose alert row says anthropic/claude-opus back to gpt-4o-mini.
        alert = resolve_profile(PROFILE_ALERT)
        return {
            "provider": alert["provider"],
            "model": alert["model"],
            "api_key": alert["api_key"],
            "endpoint": alert["endpoint"],
        }
    if profile == PROFILE_ALERT:
        return {
            "provider": settings.alert_provider,
            "model": settings.alert_model,
            "api_key": "",
            "endpoint": "",
        }
    if profile == PROFILE_SCRAPE:
        # Reliable out-of-the-box default for the LLM-extraction fallback;
        # switch to a local model (ollama/gemma3:4b) or any OpenAI-compatible
        # provider from the AI Settings page.
        return {
            "provider": "openai",
            "model": settings.openai_model,
            "api_key": "",
            "endpoint": "",
        }
    if profile == "embeddings":
        # Embeddings profile — drives app.embeddings (semantic search / dedup).
        # Model default tracks the provider: ollama -> bge-m3, voyage -> voyage-3,
        # else the OpenAI model — never hand the OpenAI model to a local server.
        prov = (settings.embedding_provider or "openai").strip().lower()
        if prov == "ollama":
            emb_model, emb_endpoint = settings.ollama_embedding_model, settings.ollama_base_url
        elif prov == "voyage":
            emb_model, emb_endpoint = settings.voyage_model, ""
        else:
            emb_model, emb_endpoint = settings.embedding_model, ""
        return {
            "provider": prov,
            "model": emb_model,
            "api_key": "",
            "endpoint": emb_endpoint,
        }
    if profile == PROFILE_EVENT_STRUCTURING:
        # CI Scientists Live — bulk JSON structuring stages on the local-Whisper
        # path (DeepSeek by default; switch in AI Settings). DOCS 17 §3.1.
        return {
            "provider": settings.live_structuring_provider,
            "model": settings.live_structuring_model,
            "api_key": "",
            "endpoint": "",
        }
    if profile == PROFILE_EVENT_EXEC_SUMMARY:
        # CI Scientists Live — exec-summary/so-what (Gemini flash default,
        # switchable to Anthropic for tone). DOCS 17 §3.1.
        return {
            "provider": settings.live_exec_summary_provider,
            "model": settings.live_exec_summary_model,
            "api_key": "",
            "endpoint": "",
        }
    return {
        "provider": settings.collation_provider,
        "model": settings.collation_model,
        "api_key": "",
        "endpoint": "",
    }


def resolve_profile(profile: str) -> dict:
    """Return the active ``{provider, model, api_key, endpoint}`` for a profile.

    Reads the ``ai_model_configs`` row; falls back to the env defaults. The
    DB lookup is a tiny primary-key SELECT, so it is done per call — that way
    a change made in the AI Settings page takes effect on the very next
    article with no worker restart.
    """
    defaults = _profile_defaults(profile)
    try:
        from app.database import SessionLocal
        from app.models.ai_config import AIModelConfig

        with SessionLocal() as db:
            row = db.get(AIModelConfig, profile)
            if row is None:
                return defaults
            return {
                "provider": (row.provider or defaults["provider"]).strip().lower(),
                "model": (row.model or defaults["model"]).strip(),
                # THE single decrypt choke point for the ai_model_configs key. Every
                # consumer of cfg["api_key"] reads it from here — _effective_key/_chat
                # (the 4 SDK providers), claude_subscription.chat/probe/token, and
                # embeddings._resolve — so decrypting once at the source hands them all
                # plaintext. Do NOT add a second decrypt in those callers (double-decrypt
                # would raise). Written encrypted by app/api/ai_settings.py; legacy
                # plaintext rows pass through unchanged (app.crypto.decrypt_secret).
                "api_key": decrypt_secret((row.api_key or "").strip()),
                "endpoint": (row.endpoint or "").strip(),
            }
    except Exception as exc:  # noqa: BLE001
        logger.warning("resolve_profile(%s) failed (%s) — using env defaults", profile, exc)
        return defaults


def resolve_document_profile() -> dict:
    """The profile that builds the client-ready .docx — with the lane split applied.

    The subscription is a HUMAN lane. Celery's auto-fire alert path
    (enrich_tasks → skill_alerts.run_and_store) runs the same `document` profile,
    so if we simply handed it the subscription config it would raise
    ``SubscriptionError("background")`` and every automatic alert would silently
    lose its branded .docx and fall back to a plain one.

    So: when `document` is on the subscription but the caller is NOT a human-
    triggered request, fall back to the `alert` profile (an ordinary API provider).
    That is a deliberate lane split, not a silent fallback-on-failure — a human
    click that fails still errors loudly and never quietly bills API credits.
    It is also what the AI Settings copy promises: "background auto-alerts stay on
    the API provider".
    """
    cfg = resolve_profile(PROFILE_DOCUMENT)
    if cfg["provider"] == claude_subscription.PROVIDER and not claude_subscription.is_allowed():
        alert = resolve_profile(PROFILE_ALERT)
        if alert["provider"] != claude_subscription.PROVIDER:  # can't happen (PUT-guarded)
            logger.info(
                "document profile is on the Claude subscription; this is a background "
                "call, so it runs on the alert profile (%s) instead",
                alert["provider"],
            )
            return alert
    return cfg


def _effective_key(provider: str, configured_key: str) -> str:
    """Return the key to use — the configured one, or the env fallback."""
    if configured_key:
        return configured_key
    if provider == claude_subscription.PROVIDER:
        # Not an API key: the OAuth token from `claude setup-token`.
        return settings.claude_code_oauth_token or ""
    if provider == "openai":
        return settings.openai_api_key or ""
    if provider == "anthropic":
        return settings.anthropic_api_key or ""
    if provider == "gemini":
        return settings.gemini_api_key or ""
    if provider == "deepseek":
        return settings.deepseek_api_key or ""
    return ""  # ollama needs no key


def _profile_enabled(cfg: dict) -> bool:
    """True when the resolved profile can actually make a call."""
    provider = cfg["provider"]
    if provider == "ollama":
        return True  # no key needed; a dead endpoint just triggers fallback
    if provider == claude_subscription.PROVIDER:
        # Usable only when the CLI is installed AND a token exists. Note this
        # returns True in a Celery worker too: the "human-triggered only" rule is
        # enforced in claude_subscription.chat(), which RAISES there. That is
        # deliberate — reporting "not enabled" in the background would send the
        # caller down the heuristic-fallback path and quietly ship stub prose as a
        # client deliverable. It must fail loudly instead.
        return bool(
            claude_subscription.token(cfg["api_key"]) and claude_subscription.cli_path()
        )
    key = _effective_key(provider, cfg["api_key"])
    return len(key.strip()) >= _MIN_KEY_LEN


# --------------------------------------------------------------------------
# Provider-agnostic chat calls.
# --------------------------------------------------------------------------
_openai_clients: dict[tuple, object] = {}


def _openai_compatible_client(api_key: str, base_url: str | None):
    """Build (and cache) an OpenAI-SDK client — used for openai AND ollama."""
    cache_key = (api_key, base_url)
    client = _openai_clients.get(cache_key)
    if client is None:
        from openai import OpenAI

        client = OpenAI(api_key=api_key or "not-needed", base_url=base_url or None)
        _openai_clients[cache_key] = client
    return client


def _extract_json(text: str) -> dict:
    """Tolerantly parse a JSON object out of a model response.

    Cloud JSON-mode returns clean JSON, but local models and Anthropic often
    wrap it in prose or ```json fences. Strip fences, then fall back to the
    first ``{`` … last ``}`` slice.
    """
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        start, end = raw.find("{"), raw.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(raw[start : end + 1])
            except Exception:  # noqa: BLE001
                pass
    return {}


def _chat(cfg: dict, system: str, user: str, *, want_json: bool, max_tokens: int,
          usage_out: dict | None = None) -> tuple[str, int]:
    """One chat completion against the profile's provider. Returns (text, total_tokens).

    ``usage_out``, when supplied, is FILLED IN PLACE with the per-call token breakdown:
    ``prompt_tokens`` / ``completion_tokens`` / ``total_tokens`` and, for DeepSeek,
    ``cache_hit_tokens`` / ``cache_miss_tokens``. It is an out-parameter rather than a
    richer return value so the ~6 existing ``content, tokens = _chat(...)`` call sites keep
    working unchanged — and it is per-call state, so unlike a module-level "last usage"
    global it is safe under the worker's concurrent pool.

    The breakdown is what makes spend attributable: the ledger could only ever record a
    single total before, which is why a 20x DeepSeek bill (2026-08-07) could not be traced
    to a lane. The cache split matters even more than the prompt/completion split —
    DeepSeek bills a cached prompt prefix at roughly a tenth of a fresh one, so
    ``cache_hit_tokens`` is the direct read-out on whether our prompt layout is earning
    that discount.
    """
    provider = cfg["provider"]
    model = cfg["model"]
    if usage_out is not None:
        usage_out.clear()
        usage_out.update({"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
                          "cache_hit_tokens": 0, "cache_miss_tokens": 0,
                          "provider": provider, "model": model})

    if provider in ("openai", "ollama", "deepseek"):
        if provider == "ollama":
            base_url = cfg["endpoint"] or settings.ollama_base_url
            client = _openai_compatible_client("ollama", base_url)
        elif provider == "deepseek":
            base_url = cfg["endpoint"] or settings.deepseek_base_url
            client = _openai_compatible_client(
                _effective_key("deepseek", cfg["api_key"]), base_url
            )
        else:
            client = _openai_compatible_client(
                _effective_key("openai", cfg["api_key"]), None
            )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        kwargs: dict = {
            "model": model,
            "messages": messages,
            "timeout": _LLM_TIMEOUT_S,
        }
        if provider == "deepseek" and settings.llm_disable_thinking:
            # Suppress the chain-of-thought. Measured on staging 2026-08-07 against
            # deepseek-v4-flash: completion 1,473 -> 320 tokens on the same prompt, with
            # `reasoning_tokens` going from 1,096 to absent and the JSON still parsing.
            # Sent via extra_body because it is a provider extension, not an OpenAI field.
            # `reasoning_effort` was also probed and is the WRONG knob here -- "low"
            # INCREASED the trace to 1,310 tokens.
            kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
        if want_json:
            if provider == "deepseek" and "reasoner" in model:
                # deepseek-reasoner rejects response_format — ask for JSON in
                # the prompt instead; _extract_json tolerates the raw reply.
                messages[0]["content"] += (
                    "\n\nReply with a single valid JSON object and nothing else."
                )
            else:
                kwargs["response_format"] = {"type": "json_object"}
        resp = client.chat.completions.create(**kwargs)
        content = resp.choices[0].message.content or ""
        tokens = 0
        u = getattr(resp, "usage", None)
        if u is not None:
            tokens = getattr(u, "total_tokens", 0) or 0
            if usage_out is not None:
                # prompt_cache_hit_tokens / prompt_cache_miss_tokens are DeepSeek
                # extensions; absent on OpenAI/Ollama, hence the getattr defaults.
                usage_out.update({
                    "prompt_tokens": getattr(u, "prompt_tokens", 0) or 0,
                    "completion_tokens": getattr(u, "completion_tokens", 0) or 0,
                    "total_tokens": tokens,
                    "cache_hit_tokens": getattr(u, "prompt_cache_hit_tokens", 0) or 0,
                    "cache_miss_tokens": getattr(u, "prompt_cache_miss_tokens", 0) or 0,
                })
        return content, tokens

    if provider == "anthropic":
        from anthropic import Anthropic

        client = Anthropic(api_key=_effective_key("anthropic", cfg["api_key"]))
        sys_prompt = system
        if want_json:
            sys_prompt += "\n\nReply with a single valid JSON object and nothing else."
        resp = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=sys_prompt,
            messages=[{"role": "user", "content": user}],
            timeout=_LLM_TIMEOUT_S,
        )
        content = "".join(
            block.text for block in resp.content if getattr(block, "type", "") == "text"
        )
        tokens = 0
        if getattr(resp, "usage", None) is not None:
            tokens = (resp.usage.input_tokens or 0) + (resp.usage.output_tokens or 0)
            if usage_out is not None:
                usage_out.update({
                    "prompt_tokens": resp.usage.input_tokens or 0,
                    "completion_tokens": resp.usage.output_tokens or 0,
                    "total_tokens": tokens,
                })
        return content, tokens

    if provider == "gemini":
        from google import genai
        from google.genai import types as genai_types

        client = genai.Client(
            api_key=_effective_key("gemini", cfg["api_key"]),
            http_options=genai_types.HttpOptions(timeout=_LLM_TIMEOUT_S * 1000),
        )
        gen_config = genai_types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json" if want_json else "text/plain",
            max_output_tokens=max_tokens,
        )
        resp = client.models.generate_content(
            model=model, contents=user, config=gen_config
        )
        content = resp.text or ""
        tokens = 0
        meta = getattr(resp, "usage_metadata", None)
        if meta is not None:
            tokens = getattr(meta, "total_token_count", 0) or 0
            if usage_out is not None:
                usage_out.update({
                    "prompt_tokens": getattr(meta, "prompt_token_count", 0) or 0,
                    "completion_tokens": getattr(meta, "candidates_token_count", 0) or 0,
                    "total_tokens": tokens,
                    "cache_hit_tokens": getattr(meta, "cached_content_token_count", 0) or 0,
                })
        return content, tokens

    if provider == claude_subscription.PROVIDER:
        # Not an SDK call — a `claude -p` subprocess on the user's Pro/Max plan.
        # Raises SubscriptionError rather than ever falling back to the API key.
        return claude_subscription.chat(cfg, system, user, want_json=want_json)

    raise ValueError(f"Unknown AI provider: {provider!r}")


def _chat_json(cfg: dict, system: str, user: str, *, max_tokens: int = 4096,
               usage_out: dict | None = None) -> tuple[dict, int]:
    """Run one JSON chat completion. Returns (parsed_dict, total_tokens).

    ``usage_out`` is passed straight through to ``_chat`` — see its docstring."""
    content, tokens = _chat(cfg, system, user, want_json=True, max_tokens=max_tokens,
                            usage_out=usage_out)
    return _extract_json(content), tokens


def classify_json(
    system: str, user: str, profile: str = PROFILE_ALERT, *, max_tokens: int = 512
) -> dict:
    """Public JSON helper for agentic features (e.g. RAG query planning, forecasts).

    Returns the parsed object, or ``{}`` when the profile is unusable or the
    call fails — callers should treat ``{}`` as "fall back". ``max_tokens`` lifts
    the default for richer structured outputs (e.g. the grounded forecast).
    """
    cfg = resolve_profile(profile)
    if not _profile_enabled(cfg):
        return {}
    try:
        data, _ = _chat_json(cfg, system, user, max_tokens=max_tokens)
        return data or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("classify_json failed: %s", exc)
        return {}


def translate(text: str, *, source_lang: str | None = None, max_tokens: int = 3000) -> str:
    """Translate ``text`` into English via the collation profile (DeepSeek is strong on CJK).

    Preserves drug / company / target names and numbers verbatim — those are the tokens content
    routing matches on. Returns ``""`` when the profile is unusable or the call fails, so the
    caller degrades to the original text (no worse than today's no-translation behaviour).
    """
    text = (text or "").strip()
    if not text:
        return ""
    cfg = resolve_profile(PROFILE_COLLATION)
    if not _profile_enabled(cfg):
        return ""
    system = (
        "You are a professional pharmaceutical / biotech translator. Translate the user's text "
        "into clear, natural English. Preserve drug names, company names, gene / target symbols, "
        "trial identifiers (NCT / acronyms) and all numbers EXACTLY as written. Do not summarise, "
        "omit, or add commentary. Output ONLY the English translation — no preamble, no quotes."
    )
    user = text[:_MAX_BODY_CHARS]
    if source_lang:
        user = f"[source language: {source_lang}]\n{user}"
    try:
        out, _ = _chat(cfg, system, user, want_json=False, max_tokens=max_tokens)
        return (out or "").strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("translate failed: %s", exc)
        return ""


# --------------------------------------------------------------------------
# Stage C — relevance gate (collation profile)
# --------------------------------------------------------------------------
def relevance_gate(title: str, body: str, *, tracked_areas: str | None = None) -> dict:
    """Decide whether an article is worth full enrichment.

    Returns ``{"relevant": bool, "reason": str, "model": str}``.
    """
    cfg = resolve_profile(PROFILE_COLLATION)
    if not _profile_enabled(cfg):
        return _fallback_relevance(body)

    try:
        system = (
            "You are a pharma competitive-intelligence relevance filter. "
            "Reply with a single JSON object and nothing else."
        )
        user = (
            f"{RELEVANCE_CRITERIA.format(tracked_areas=tracked_areas or _DEFAULT_TRACKED_AREAS)}\n\n"
            'Return JSON exactly: {"relevant": <true|false>, '
            '"reason": "<one short sentence>"}\n\n'
            f"TITLE: {title}\n\nARTICLE:\n{(body or '')[:_MAX_BODY_CHARS]}"
        )
        data, _ = _chat_json(cfg, system, user)
        return {
            "relevant": bool(data.get("relevant")),
            "reason": str(data.get("reason") or "")[:500],
            "model": f"{cfg['provider']}:{cfg['model']}",
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("relevance_gate call failed (%s) — using fallback", exc)
        return _fallback_relevance(body)


# --------------------------------------------------------------------------
# Enrichment — structured analysis (collation profile)
# --------------------------------------------------------------------------
_ENRICH_KEYS = (
    "headline", "summary", "key_facts", "event_type", "companies", "products",
    "molecules", "therapy_areas", "indications", "geography", "regulatory_body",
    "trial_ids", "trial_phase", "competitive_implications", "affected_assets",
    "priority_score", "llm_signal", "priority_reasoning", "business_impact",
    "recommended_action", "confidence_score", "relevant",
)

# The output schema — a MODULE CONSTANT, not an inline f-string fragment, because its
# byte-for-byte stability is what earns the DeepSeek context-cache discount. It sits in the
# prompt AHEAD of the per-feed topic line and the article, so `system + criteria + schema`
# forms one long prefix that is identical on every call and bills at roughly a tenth of the
# fresh-input rate. Interpolating anything into this block would silently break that prefix
# for every subsequent call, so keep it constant: put variable text after it, never inside.
_ENRICH_SCHEMA = """\
Analyse the article below and return JSON with EXACTLY these keys:
  "relevant": true|false — is this article genuinely about one of the tracked
       therapeutic areas listed above, set false for unrelated lifestyle, generic
       health, off-topic finance or other-indication content
  "headline": concise headline, max 18 words
  "summary": 2-4 sentence factual summary for a CI analyst
  "key_facts": array of short factual bullet strings
  "event_type": one of "regulatory_approval","regulatory_action","clinical_readout",
       "trial_update","pipeline_update","ma_licensing","commercial_launch",
       "safety_signal","other"
  "companies": array of company names mentioned
  "products": array of drug/brand names
  "molecules": array of molecule/compound names
  "therapy_areas": array of therapy areas
  "indications": array of the disease/condition NAMES the article is about, as free
       text (e.g. "MASH", "breast cancer", "alcohol use disorder"); [] if none — the
       platform resolves these names to its tracked indications post-hoc
  "geography": array of countries/regions
  "regulatory_body": e.g. "FDA","EMA","MHRA" or null
  "trial_ids": array of trial identifiers (e.g. NCT numbers)
  "trial_phase": e.g. "Phase 2","Phase 3" or null
  "competitive_implications": one paragraph, or null
  "affected_assets": array of competing assets affected
  "priority_score": integer 0-100 — how important this is to a CI team
  "llm_signal": "high","medium" or "low" — competitive relevance
  "priority_reasoning": one sentence explaining the score
  "business_impact": one sentence, or null
  "recommended_action": short suggested next step
  "confidence_score": number 0.0-1.0 — your confidence in this analysis"""


def enrich(title: str, body: str, *, feed_topic: str | None = None,
           tracked_areas: str | None = None) -> dict:
    """Produce the structured CI analysis for one article.

    Always returns a dict carrying every key in ``_ENRICH_KEYS`` plus
    ``tokens_used`` and ``model``, so callers can persist it without checks.
    """
    cfg = resolve_profile(PROFILE_COLLATION)
    if not _profile_enabled(cfg):
        return _fallback_enrich(title, body)

    try:
        system = (
            "You are a senior pharmaceutical competitive-intelligence analyst. "
            "Read the article and return one JSON object and nothing else."
        )
        topic_line = (
            f"This article was surfaced for the {feed_topic} feed; "
            "the 'relevant' field must reflect whether it is genuinely about "
            f"the {feed_topic} therapeutic area."
            if feed_topic
            else "The 'relevant' field reflects whether the article is genuinely "
            "on-topic for the surfacing feed."
        )
        crit = RELEVANCE_CRITERIA.format(tracked_areas=tracked_areas or _DEFAULT_TRACKED_AREAS)
        # ORDER IS A COST DECISION, not a style one. Everything stable goes first —
        # criteria (changes only when the registry changes), then the fixed output schema —
        # so the longest possible identical prefix precedes anything variable. The per-feed
        # topic line used to sit BETWEEN the criteria and the schema, which truncated the
        # cacheable prefix at ~470 tokens and made us re-buy the ~700-token schema at the
        # full cold rate on every single article. Same words, same roles; the topic line now
        # sits next to the article it qualifies. Keep variable text below this point.
        user = f"""\
{crit}

{_ENRICH_SCHEMA}

{topic_line}

TITLE: {title}

ARTICLE:
{(body or '')[:_MAX_BODY_CHARS]}
"""
        usage: dict = {}
        data, tokens = _chat_json(cfg, system, user, usage_out=usage)
        out = {k: data.get(k) for k in _ENRICH_KEYS}
        out["tokens_used"] = tokens
        out["model"] = f"{cfg['provider']}:{cfg['model']}"
        # Token breakdown for the llm_usage ledger. This is THE paid call in the pipeline
        # (one per article, relevance + analysis together), and until 2026-08-07 it wrote
        # nothing to the ledger at all — every row in llm_usage was live_transcription, so
        # a 20x jump in the DeepSeek bill was invisible in our own data.
        out["usage"] = usage
        # Normalise the few fields downstream code is strict about.
        if not out.get("headline"):
            out["headline"] = (title or "")[:200]
        if not out.get("summary"):
            out["summary"] = (body or "")[:500]
        out["llm_signal"] = str(out.get("llm_signal") or "low").lower()
        try:
            out["priority_score"] = int(out.get("priority_score") or 0)
        except (TypeError, ValueError):
            out["priority_score"] = 0
        # Default missing relevance to True — we'd rather show a borderline
        # article than hide an on-topic one because the model forgot a field.
        out["relevant"] = bool(data.get("relevant", True))
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("enrich call failed (%s) — using fallback", exc)
        return _fallback_enrich(title, body)


# --------------------------------------------------------------------------
# Template-driven alert generation (alert profile)
# --------------------------------------------------------------------------
def run_template(
    system_prompt: str,
    article_body: str,
    background_intel: str | None = None,
) -> dict:
    """Run a template's system prompt against an article body.

    When ``background_intel`` is supplied (a full company markdown profile),
    it is appended to the system prompt exactly as the Summarize tab does on
    the frontend. Returns ``{"content": str, "tokens_used": int, "model": str}``.
    Falls back to a stub string when the alert profile is not usable.
    """
    cfg = resolve_profile(PROFILE_ALERT)
    if not _profile_enabled(cfg):
        return {
            "content": _fallback_template_output(article_body),
            "tokens_used": 0,
            "model": "heuristic-fallback",
        }

    full_system = (
        f"{system_prompt}\n\nBACKGROUND INTEL:\n{background_intel}"
        if background_intel
        else system_prompt
    )
    user = (article_body or "")[:_MAX_TEMPLATE_BODY_CHARS]
    try:
        content, tokens = _chat(
            cfg, full_system, user, want_json=False, max_tokens=8192
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("run_template call failed: %s", exc)
        return {
            "content": _failed_template_output(cfg, exc, article_body),
            "tokens_used": 0,
            "model": "heuristic-fallback",
        }
    return {
        "content": (content or "").strip(),
        "tokens_used": tokens,
        "model": f"{cfg['provider']}:{cfg['model']}",
    }


def humanize_text(system_prompt: str, alert_text: str) -> dict:
    """Apply a humanization style template to an already-generated alert.

    The input is the prior alert body (NOT the article). Returns the same
    shape as ``run_template``.
    """
    return run_template(system_prompt, alert_text)


# --------------------------------------------------------------------------
# Heuristic fallbacks — used when a profile is unusable or a call fails.
# --------------------------------------------------------------------------
def _fallback_template_output(article_body: str) -> str:
    """Plain text the UI can render when no alert model is available."""
    snippet = (article_body or "").strip().splitlines()[:5]
    preview = "\n".join(snippet)[:500]
    return (
        "(Alert generation unavailable — no AI model configured for the "
        "alert profile.)\n\n"
        f"Article preview:\n{preview}"
    )


def _failed_template_output(cfg: dict, exc: Exception, article_body: str) -> str:
    """Plain text for the UI when the configured model errored on the call.

    Distinct from the "not configured" stub: the model IS configured, so tell
    the admin what actually failed (quota, auth, network) instead of the
    misleading "no AI model configured".
    """
    reason = str(exc)
    if isinstance(exc, claude_subscription.SubscriptionError):
        reason = {
            "auth": "your Claude subscription token was rejected or revoked. Run "
                    "`claude setup-token` again and re-save it in AI Settings",
            "rate_limit": f"your Claude subscription usage limit was reached — {exc.detail[:160]}",
            "busy": "another document is already generating on the Claude subscription "
                    "(one at a time) — try again in a moment",
            "cli_missing": "the Claude CLI is not installed in this container "
                           "(rebuild the backend image)",
            "not_configured": "no Claude subscription token is saved",
            "background": exc.detail,
            "timeout": "the Claude CLI timed out",
        }.get(exc.kind, exc.detail[:300])
    elif "insufficient_quota" in reason or "exceeded your current quota" in reason:
        reason = (
            f"the {cfg['provider']} account has no remaining credits/quota. "
            "Add billing credits, or switch the provider in AI Settings"
        )
    elif "401" in reason or "invalid_api_key" in reason or "authentication" in reason.lower():
        reason = f"the {cfg['provider']} API key was rejected. Check it in AI Settings or .env"
    else:
        reason = reason[:300]
    snippet = (article_body or "").strip().splitlines()[:5]
    preview = "\n".join(snippet)[:500]
    return (
        f"(Alert generation failed — {cfg['provider']}:{cfg['model']} returned an error: "
        f"{reason}.)\n\n"
        f"Article preview:\n{preview}"
    )


def _fallback_relevance(body: str) -> dict:
    """Length heuristic — the original Stage C stub behaviour."""
    relevant = len(body or "") > 200
    return {
        "relevant": relevant,
        "reason": "passes length heuristic" if relevant else "too short / thin",
        "model": "heuristic-fallback",
    }


def _fallback_enrich(title: str, body: str) -> dict:
    """Original enrichment stub — keeps the pipeline alive without a model."""
    return {
        "headline": (title or "")[:200],
        "summary": (body or "")[:500],
        "key_facts": [],
        "event_type": "other",
        "companies": [],
        "products": [],
        "molecules": [],
        "therapy_areas": [],
        "indications": [],
        "geography": [],
        "regulatory_body": None,
        "trial_ids": [],
        "trial_phase": None,
        "competitive_implications": None,
        "affected_assets": [],
        "priority_score": 0,
        "llm_signal": "low",
        "priority_reasoning": "heuristic fallback — no LLM configured",
        "business_impact": None,
        "recommended_action": "review",
        "confidence_score": 0.3,
        "relevant": True,
        "tokens_used": 0,
        "model": "heuristic-fallback",
        # Present and zeroed so metering callers can read enrichment["usage"]
        # unconditionally — a fallback is a real (free) enrichment, not an absent one.
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
                  "cache_hit_tokens": 0, "cache_miss_tokens": 0},
    }
