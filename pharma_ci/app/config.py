"""Centralised application configuration.

All settings are loaded from environment variables (or a local .env file).
No connection strings are ever hardcoded — see .env.example for the contract.
"""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed view over the process environment."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Database
    database_url: str = "postgresql://postgres:password@localhost:5432/pharma_ci"
    postgres_db: str = "pharma_ci"
    postgres_user: str = "postgres"
    postgres_password: str = "password"

    # Redis / Celery
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # S3 / MinIO
    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket_raw: str = "pharma-ci-raw"
    s3_bucket_pdfs: str = "pharma-ci-pdfs"
    s3_bucket_screenshots: str = "pharma-ci-screenshots"
    # Branded CI-alert .docx files produced by the skills runtime.
    s3_bucket_alerts: str = "pharma-ci-alerts"

    # LLM APIs
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    deepseek_api_key: str = ""
    voyage_api_key: str = ""

    # Master key for encrypting API keys/tokens stored in ai_model_configs and
    # transcription_configs (app.crypto — Fernet/AES128+HMAC). Generate ONCE with
    # `python scripts/generate_key.py` and keep it stable — like auth_secret_key,
    # rotating it makes every already-saved key undecryptable (it is then treated as
    # opaque legacy plaintext; see app.crypto.decrypt_secret). Blank is fine for a
    # fresh DB with nothing saved; a Save in AI/Transcription Settings fails loudly
    # until it is set.
    encryption_key: str = ""

    # Claude SUBSCRIPTION backend (app.claude_subscription) — bills a Pro/Max plan
    # instead of API credits, by shelling out to the Claude Code CLI. Optional; the
    # token is normally pasted into AI Settings → Document Generation instead (this
    # env var is the fallback, so a rebuild isn't needed to set it).
    #   Mint with: claude setup-token
    # NOTE: anthropic_api_key above is deliberately STRIPPED from the CLI's child
    # environment (see claude_subscription._SCRUB) — with it present, the CLI would
    # always bill API credits and ignore the subscription.
    claude_code_oauth_token: str = ""
    claude_cli_bin: str = ""          # override the `claude` lookup on PATH
    claude_cli_timeout_s: int = 240   # node cold start + an agent turn, not an SDK call
    # OpenAI model used for the relevance gate and article enrichment.
    # Override in .env (OPENAI_MODEL) — never hardcoded in the workers.
    openai_model: str = "gpt-4o-mini"
    # Embedding model for semantic search + semantic dedup. Must be able to
    # output 1024-dim vectors (text-embedding-3-small supports `dimensions`).
    embedding_model: str = "text-embedding-3-small"
    # Embeddings provider: "ollama" (default — LOCAL, keyless), "openai", or
    # "voyage". Ollama serves bge-m3 (1024-dim) from the in-stack service, so a
    # fresh clone gets working semantic dedup/search with no API key. Override
    # with EMBEDDING_PROVIDER=openai (+OPENAI_API_KEY) / =voyage (+VOYAGE_API_KEY).
    embedding_provider: str = "ollama"
    voyage_model: str = "voyage-3"
    # Ollama (local, keyless) embedding model. bge-m3 (BAAI) is 1024-dim and
    # multilingual (EN + ZH) — it matches the vector(1024) column AND our mixed
    # English/Chinese pharma sources (Innovent, Simcere, Alphamab, Fosun, …), so a
    # Chinese-language PR and its English re-report embed into the same space.
    ollama_embedding_model: str = "bge-m3"

    # Per-process AI defaults. These seed the ai_model_configs table on first
    # run; afterwards the in-app AI Settings page is the source of truth.
    # News collation is high-volume → defaults to the free local model.
    # Alert generation is low-volume → defaults to OpenAI for quality.
    # In-stack Ollama service (docker-compose `ollama`), OpenAI-compatible API.
    # Was host.docker.internal for a host-run Ollama; now points at the container
    # so chat-ollama AND embeddings-ollama both reach the bundled server.
    ollama_base_url: str = "http://ollama:11434/v1"
    # DeepSeek is OpenAI-SDK-compatible — same SDK, different base URL.
    deepseek_base_url: str = "https://api.deepseek.com"
    # Ask DeepSeek to answer WITHOUT emitting a chain-of-thought first.
    #
    # The live collation model (deepseek-v4-flash) is a reasoning model, and measured on
    # staging 2026-08-07 it spends 68-75% of its billed output tokens on a reasoning trace
    # we parse away and never store. Setting this cuts completion tokens ~77% per article
    # -- and completion is the expensive side of the bill.
    #
    # DEFAULT OFF, deliberately. A/B over 20 real articles found the relevance verdict
    # statistically unchanged (15/20 agreement with reasoning off, against a 16/20 control
    # where reasoning-ON was compared with ITSELF -- i.e. the difference is inside the
    # model's own run-to-run noise), but field completeness was modestly worse: 60 empty
    # optional fields vs 44 across the same sample. That is an analysis-quality trade for
    # money, so it is the operator's call, not a silent default. Flip it in .env.
    llm_disable_thinking: bool = False
    collation_provider: str = "ollama"
    collation_model: str = "gemma3:4b"
    alert_provider: str = "openai"
    alert_model: str = "gpt-4o-mini"
    # CI Scientists Live — text-role model defaults (DOCS 17 §11). These seed the
    # ai_model_configs `event_structuring` / `event_exec_summary` profiles on first
    # PUT; the in-app AI Settings page is the source of truth afterwards.
    # event_structuring: bulk JSON structuring stages (S1/S3/S4/S5/S6) on the local-
    # Whisper transcription path → DeepSeek (cheap, schema-shaped).
    live_structuring_provider: str = "deepseek"
    live_structuring_model: str = "deepseek-v4-flash"
    # event_exec_summary: analyst-ready exec summary + so-what (always run for tone)
    # → Gemini flash by default (cost-conscious), switchable to Anthropic in the UI.
    live_exec_summary_provider: str = "gemini"
    live_exec_summary_model: str = "gemini-flash-latest"

    # ── CI Scientists Live — storage, transcription engine + retention ──────────
    # (DOCS 04 §5, 17 §11). Media bucket + shared volume for in-call audio chunks.
    s3_bucket_live: str = "pharma-ci-live"
    live_media_dir: str = "/app/live_media"
    # PRIMARY transcription engine (17 §12.1). Gemini whole-file does transcription
    # + structuring in ONE multimodal call; faster_whisper is the TERMINAL local
    # fallback — NEVER the default (a faster_whisper default would silently skip the
    # cloud deliverable, the most dangerous silent failure for a hands-off loop; 18 §8).
    live_asr_engine: str = "gemini"
    live_asr_model_final: str = "distil-large-v3"   # local fallback final-pass model
    live_asr_model_live: str = "small.en"           # local live-pane model
    live_asr_compute_type: str = "int8"
    live_asr_device: str = "cpu"
    # Groq (OpenAI-SDK-compatible) — optional fast-cloud whisper. NEW env keys.
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    # Disk budget + retention (12 §5). live_keep_raw_audio keeps audio.webm for reprocessing.
    live_max_disk_gb: int = 40
    live_retention_days: int = 120
    live_keep_raw_audio: bool = True

    # ── CI Scientists Live — CONCURRENCY / SCALE (4-5 simultaneous live calls) ──
    # The box (i5-1235U, 12 threads, 15.7 GB, co-resident Docker stack) is the
    # binding constraint. Every knob here is env-overridable so capacity can be
    # dialed in after a load test WITHOUT a rebuild. The interim live pane runs on
    # a THREADS-pool worker sharing ONE resident model (not one-per-process); the
    # decode gate + model num_workers are pinned EQUAL so the decode ceiling is a
    # single honest number.
    live_interim_asr_model: str = "base.en"          # revisable pane; the FINAL restores quality
    live_interim_cpu_threads: int = 2                # CT2 cpu_threads per decode
    live_interim_beam_size: int = 1                  # greedy — 2.5-4x faster than beam5 for the pane
    live_max_concurrent_decodes: int = 3             # == interim model num_workers == decode-gate size
    live_final_cpu_threads: int = 6                  # local (embargoed) final pass gets more threads
    live_overlap_chunks: int = 1                     # prior-chunk overlap for cross-boundary context
    live_guard_ms: int = 1500                        # trailing window kept "unstable" (revised next cycle)
    live_loop_renew_s: int = 540                     # self-renew the transcriber loop every ~9 min
    live_lock_ttl_s: int = 900                       # SETNX loop-lock TTL, refreshed each cycle as a heartbeat
    # ── FUTURE-PROOF horizontal scale (10+ concurrent calls) ───────────────────
    # The laptop's LOCAL CPU tops out at ~4-5 concurrent decodes, so scale beyond
    # that comes from OFFLOADING the interim pane to fast cloud STT for events
    # whose audio may egress (i.e. NOT embargoed/medical_congress). Local stays a
    # small bounded RESERVE for embargoed/congress + the offline/no-key fallback;
    # cloud-routed sessions consume NO local slot, so concurrency is bound by cheap
    # cloud rate limits (Groq turbo ≈ $0.04/audio-hr), not this box.
    live_interim_prefer_cloud: bool = True           # non-embargoed interim → cloud STT when a key exists
    live_interim_cloud_engine: str = "groq"          # groq(whisper-large-v3-turbo) | openai | gemini
    live_max_local_sessions: int = 4                 # admission cap on LOCAL (embargoed/no-key) live loops
    live_max_sessions: int = 16                      # overall soft cap (cloud-routed) — headroom for 10+
    # Beyond one box: add more live_worker_interim replicas (this queue is Celery/
    # Redis-distributed) on additional machines — no code change needed.
    # Incremental (delta-only) transcription kills the O(n^2) whole-call recat, but
    # depends on WebM continuation-chunk decode behaviour — GATED OFF until the
    # empirical capture test proves timestamps are correct (then flip via .env).
    live_incremental_transcription: bool = False
    # Delta-decode window: when incremental is ON, re-ASR only the last N seconds of
    # audio each cycle and REUSE the frozen prefix (interim segments already written
    # before the window) — turning the per-cycle interim cost from O(call length)
    # into O(window). Below live_incremental_min_call_s the whole-decode is cheap
    # enough that windowing is skipped (returns to the robust whole path).
    live_incremental_window_s: int = 150
    live_incremental_min_call_s: int = 60
    # Gemini-ONLY mode for Live Events (user directive): all transcription runs on
    # Gemini whole-file — NO local faster-whisper anywhere (no fallback, no forced-
    # local for congress/embargo, no local interim pane). The interim live-transcript
    # loop is skipped entirely; the shipped transcript is Gemini's post-call pass.
    # Set false to restore the multi-engine + local-fallback behavior.
    live_gemini_only: bool = True
    # Windowed Gemini for LONG calls: split the finalized audio into overlapping
    # ~20-min windows (ffmpeg-cut), transcribe+structure each on its own Gemini call,
    # then merge/dedup at the seams. This keeps each call's OUTPUT under the model's
    # 64k-token ceiling (a 2h whole-file call would truncate) AND sharpens extraction
    # (full attention on a short span, no "lost in the middle"). Below the threshold
    # a single whole-file call is used.
    # 1-MINUTE windows (was 5 min, before that 10): the in-call pane only emits COMPLETE
    # windows, so the window length IS the analyst's worst-case wait for the first text.
    # 60s minimises that wait and gives a visible block every 60s (step = window -
    # overlap = 60 - 0, overlap unchanged at 0 below). Tradeoff accepted 2026-07-28:
    # ~5x more Gemini calls per live session than the old 300s window (retry/backoff on
    # 429 is the only safety net, same mechanism behind the 2026-07-21 Novartis quota
    # incident) — deliberate, not an oversight.
    live_gemini_window_s: int = 60              # 1-minute windows
    # 2026-07-21 (assembly-quality review): overlap was 30. Every seam therefore
    # DOUBLE-COVERED 30s of audio, transcribed independently by two windows (in-call vs
    # backfill, or two adjacent in-call windows). The two passes word the seam slightly
    # differently AND land ~30s apart after each window's timestamps are normalised
    # independently, so the merge dedup (which needs BOTH a ≤overlap time match AND exact
    # text) could not catch them — the same passage shipped twice under two speaker
    # labels (observed: the Kesimpta block as both "Vas" @4:00 and "Exec" @4:30). 0 =
    # non-overlapping windows: no double-covered span, so there is nothing to duplicate.
    # Cost: a sentence straddling a 300s boundary may split into two halves (~9
    # boundaries/call, ~1 word each) — strictly better than full-passage duplication.
    live_gemini_overlap_s: int = 0              # 0 = non-overlapping windows (no seam dupes)
    live_gemini_window_threshold_s: int = 330   # window the FINAL once audio exceeds ~5.5 min
    # THE 2026-07-21 NOVARTIS-CALL INCIDENT: this was 65536 (the model max). A single
    # window covers AT MOST ~5.5 min of audio (window_s / the non-windowed threshold) —
    # nowhere near needing 64k tokens. On a dense Q&A stretch the model repeatedly spent
    # 7-17 MINUTES generating toward that ceiling before giving up truncated, which
    # silently expired the in-call Redis lock (killing the live pane) and, worse, made
    # the post-call BACKFILL of missing windows take 40+ minutes per window — the
    # finalize task was still running 41 minutes in when it was killed. 24576 is
    # generous for even a very dense multi-speaker window while capping worst-case
    # generation time to a fraction of what 65536 allowed.
    live_gemini_max_output_tokens: int = 24576
    # Thinking-token budget, SEPARATE from max_output_tokens (types.ThinkingConfig).
    # Root-cause finding: these are "thinking" models; with no thinking_config at all,
    # reasoning tokens drew from the SAME budget as the JSON output, so a confusing
    # stretch of audio could let the model "think" its way through the entire ceiling
    # before writing a single output token (the 2026-07-21 incident — 7-17 min/window,
    # repeated MAX_TOKENS truncation, at pro-tier prices → a single 1h call billed ₹549).
    # 0 = thinking DISABLED entirely (user directive: "thinking should be zero"), which
    # is the cheapest and safest setting and is the RIGHT one for transcription — a
    # mechanical verbatim task that does not benefit from reasoning. NOTE: this is only
    # valid because every transcription call now runs on flash/flash-lite;
    # gemini-pro-latest REJECTS budget=0 ("this model only works in thinking mode",
    # 400) — so if live_gemini_final_model is ever pointed back at a pro model, this
    # MUST become a small nonzero budget (e.g. 2048) or the final pass 400s.
    live_gemini_thinking_budget: int = 0
    # Hard per-HTTP-call timeout (ms, via types.HttpOptions) covering file upload, the
    # ACTIVE-state polls, and generate_content itself. Nothing bounded these calls
    # before — a pathological generation could and did block for 5+ minutes with no
    # way to abort it. 90s is generous for a properly-token-budgeted window call; a
    # transcription profile the general-chat app/llm.py path already uses the same
    # HttpOptions(timeout=...) pattern at 60s (_LLM_TIMEOUT_S) for plain text.
    live_gemini_request_timeout_s: int = 90
    # Wall-clock ceiling on the FINALIZE backfill loop (workers.live_tasks
    # ._finalize_progressive). It attempts to recover every window the in-call loop
    # missed; on the incident call that meant 8 windows, several of them pathological,
    # with no time limit at all — the task was still running 41 minutes in in when
    # killed. Once this budget is spent, ship whatever was recovered and log the rest
    # as a known gap rather than risk the task's own 7500s hard Celery limit (which
    # would SIGKILL it and lose every already-recovered window, not just the slow one).
    live_gemini_backfill_budget_s: int = 1200   # 20 minutes
    # Model for the POST-CALL final/shipped pass. BLANK = use the same model as the
    # in-call pane (ENGINE_DEFAULT_MODEL['gemini'] = gemini-3.1-flash-lite, the cheapest
    # tier). User directive 2026-07-21: cheapest model EVERYWHERE — the pro tier's
    # marginal accuracy on dense pharma terms is not worth ~25x the output-token price
    # when the per-event vocabulary glossary already carries the drug/trial names.
    # (Point this at "gemini-pro-latest" to restore the higher-quality final pass — but
    # then live_gemini_thinking_budget MUST be nonzero, see above.)
    live_gemini_final_model: str = ""
    live_gemini_progress_poll_s: int = 30       # progressive loop: how often to check for a ready window
    # Browser MediaRecorder timeslice — MUST match the `timeslice` passed to
    # MediaRecorder.start() in src/live/capture/recorder.ts. The progressive loop derives
    # captured-seconds from the chunk COUNT (last_seq+1) * this, rather than probing a
    # container header: MediaRecorder writes streaming WebM with NO duration element, so
    # a header probe returns N/A and any scheduling built on it never fires at all.
    live_chunk_seconds: int = 5

    # Proxy pool
    proxy_pool_enabled: bool = False
    proxy_pool_url: str = ""
    proxy_username: str = ""
    proxy_password: str = ""

    # Crawling
    default_crawl_concurrency: int = 16
    default_request_timeout: int = 15
    default_retry_attempts: int = 3
    respect_robots_txt: bool = True

    # FreshRSS (publisher-feed aggregator)
    freshrss_base_url: str = "http://freshrss/api/greader.php"
    freshrss_api_user: str = ""
    freshrss_api_password: str = ""

    # Email (SMTP) — outbound alert + newsletter delivery. Defaults target
    # Gmail; smtp_password must be a Gmail App Password, not the account
    # password. Leave smtp_user/password blank to disable sending.
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""

    # Slack delivery — an Incoming Webhook URL. When set, approved alerts are
    # posted to that Slack channel in addition to email. Leave blank to disable.
    slack_webhook_url: str = ""

    # Auto-alert: when enabled, a High-priority alert-worthy event auto-creates a
    # review-queue alert (still NEVER auto-sent — a reviewer must approve it).
    auto_alert_enabled: bool = True

    # P2-B1 fetch convergence. OFF by default = today's behavior EXACTLY (the 3 per-feed
    # FreshRSS Beat tasks run). ON = a single fetch_all_feeds() pulls the global stream
    # once and the 3 per-feed tasks self-gate to no-ops. Read at task RUNTIME, so toggling
    # only takes effect after a worker+beat restart (settings is @lru_cache'd per process).
    ingest_nm_enabled: bool = False

    # P2 membership EXPANSION. OFF by default = today's behavior EXACTLY (no keyword_rule /
    # source_crawl rows written at crawl; feed readers filter the scalar Article.feed_key). ON =
    # each ingest path attaches ALL its surfacing feed(s) as article_feeds rows AND the feed
    # readers JOIN article_feeds — so one article becomes a member of every feed it matches
    # (content ∪ surfacing). INDEPENDENT of ingest_nm_enabled. Read at request/task RUNTIME.
    # Flipping this is the deliberate behavior change where content_indications expands and the
    # zero-diff (A)≡(B) probe legitimately goes >0 (the hard gate stays green).
    ingest_nm_expand: bool = False

    # Content-qualified routing (cross-feed leak fix). With ingest_nm_expand ON, a shared source
    # would otherwise surface EVERY crawled article into EVERY feed it supplies, regardless of
    # content (source_crawl rows). source_crawl_surface_all=False stops that content-blind fan-out
    # (the article still routes via its scalar feed_key + the content-scan PROMOTE). Set True only
    # to restore the legacy "firehose" surfacing behavior.
    source_crawl_surface_all: bool = False
    # strict_topic_match: a keyword rule's company/other column ALONE cannot qualify an article —
    # a topical column (asset short-circuit, or indication/trial_acronym) must also hit. Stops a
    # shared big-pharma name (e.g. "Roche") from routing an off-topic article into a feed.
    strict_topic_match: bool = True
    # strings_route_content: the per-feed keyword RULES (analyst "strings") are a content-routing
    # signal for ALL ingestion (scraped + RSS), UNIONED with the keyword_terms/ontology classifier
    # in tag_indications — so a scraped article qualifying a feed's string is collated under that
    # feed. Off = strings drive discovery/RSS-matching only (legacy).
    strings_route_content: bool = True
    # keyword_asset_short_circuit: legacy recall aid — a hit on a rule's `asset` column alone
    # matched the rule, without the other columns. It existed because RSS *snippets* rarely carry
    # the full company + indication context the Google-side query assumed. It is OFF by default
    # now: a rule row is an AND-combination, the Manage-Keywords UI badges it as one, and the
    # article inherits that ROW's priority verbatim — so `Roche AND paracetamol` firing on the
    # asset alone would hand an article a band the analyst scoped to a narrower rule. Turn it back
    # on only if snippet-sourced recall measurably drops.
    keyword_asset_short_circuit: bool = False
    # subject_gate_news: judge ABOUT-ness for NEWS, not just for trials. `materiality.is_subject`
    # returned True unconditionally for news, which made `exclude_mention_only` — seeded ON in the
    # default views and correctly wired in app/api/feed.py — a no-op for every news article ever
    # processed. With this on, a news item is subject-true only when the feed's disease vocabulary
    # is in its TITLE or it names an asset/trial-acronym the analyst tracks. OFF by default: this is
    # the first gate that removes articles from a view, so it ships dark and is enabled per feed
    # only after the distribution has been measured on live traffic (see the short-body carve-out —
    # without it the gate would correlate with fetch failure rather than with relevance).
    subject_gate_news: bool = False
    # google_news_locales: per-feed Google News locale fan-out, e.g.
    #   {"KRAS": [{"hl": "en-US", "gl": "US"}, {"hl": "zh-CN", "gl": "CN"}]}
    # Keyed by feed, with "*" as a fleet-wide default. Empty = today's behaviour, en-US/US only.
    # Non-English coverage routinely breaks a story days before the English press: an NMPA
    # approval or a Japanese sponsor's readout appears in the local outlet first, and several
    # tracked assets are developed by companies whose home press is not English. Keep the list
    # short — each locale multiplies an already 25-minute sweep that aborts on rate limiting.
    google_news_locales: dict = {}

    # admission_requires_keyword: an article with a RETRIEVABLE FULL BODY enters a feed only when
    # one of that feed's analyst keyword rows matched it. Where only the title is available the
    # rules are tried against the title first and, failing that, the relevance AI decides — the
    # analyst's own words: "if the AI is able to scrape out the whole article then the keyword
    # match should be there, and that should be the only way the news gets into the feed; if it
    # cannot fetch the whole article and has to decide on the title, then the AI should take the
    # call."
    #
    # Today the dominant route in is the body-wide vocabulary scan in tag_indications, which needs
    # no analyst rule at all; 52% of BC_HRP arrives that way, measured over 300 live articles.
    #
    # OFF by default and enabled per feed, because it is the most consequential gate in the
    # pipeline: after it, a missing row in the sheet costs the STORY rather than the band. It must
    # not be switched on until discovery coverage and sheet hygiene are closed and measured.
    admission_requires_keyword: bool = False


    # Trusted KOL / expert-interview publishers (oncology trade press — the MJH Life Sciences
    # family + peers). Their KOL-interview / expert-discussion content is editorially valuable
    # ("Dr X on the FDA approval of ...") but the generic relevance prompt is written to reject
    # "podcasts, opinion / blog pieces", so these get dropped. For a trusted publisher we DO NOT
    # hard-drop on the single-feed LLM relevance verdict, and we exempt it from the aggressive
    # recency purge (KOL analysis is evergreen). Visibility is still gated by content routing
    # (article_feeds.is_content), so this never force-shows off-topic content in a feed. Matched
    # against the article URL host and the publisher name (substring, case-insensitive).
    trusted_kol_publishers: list[str] = [
        "onclive.com", "cancernetwork.com", "targetedonc.com",
        "hcplive.com", "oncnursingnews.com", "urologytimes.com",
    ]
    # Recency window (hours) a listing source's articles are held to at the stale gate. Applies
    # unless the source pins its own ``scrapegraph_config.recency_hours``. 48h is the standing
    # product rule (2026-08-06): these feeds are a news monitor, not an archive.
    default_source_recency_hours: int = 48
    # Recency window (hours) applied to trusted-KOL-publisher articles at the stale gate, instead
    # of the source's short news window — so evergreen KOL interviews aren't purged after ~24h.
    trusted_kol_recency_hours: int = 2160  # ~90 days

    # Crawl batch groups whose sources were hand-picked in a client handover rather than
    # discovered by a query. Their undated articles are admitted to enrichment instead of
    # being dropped at crawl time — see ``filtering.is_curated_source`` for the evidence.
    # Kept as config (not a schema column) so it is reversible and so onboarding a client
    # is still a data change; add the new pack's ``crawl_batch_group`` when it ships.
    curated_crawl_groups: list[str] = ["remix_monitor"]

    # Oncology therapy-area keys — the feeds a trusted ONCOLOGY publisher's content may route into.
    # Kept as config (not a schema column) so it's reversible; extend when onboarding a new oncology
    # indication. Content routing still decides the exact feed(s) an item lands in by keyword match,
    # so this is only a guardrail set, never a force-attach-to-all list.
    oncology_feed_keys: list[str] = [
        "BC_HRP",
        # KRAS family — the parent is listed too: it receives content_indications tags
        # from the union scan like any other key, so a trusted oncology publisher's
        # item must be allowed to route into it under the same guardrail.
        "KRAS",
        "KRAS_PDAC",
        "KRAS_NSCLC",
        "KRAS_CRC",
        # ES-SCLC — added on the production box during that onboarding but never
        # committed; carried into git here so a DR restore reproduces it.
        "ES_SCLC",
        # Remix Therapeutics. AML and ACC are oncology indications; MYB is the target
        # class they compete in, and it takes content_indications tags from the union
        # scan like any other key, so a trusted oncology publisher's item must be
        # allowed to route into it under the same guardrail.
        #
        # SCZ is deliberately ABSENT: schizophrenia is not oncology, and this list is
        # what decides whether an OncLive/Targeted-Oncology item may route to a feed.
        "AML",
        "ACC",
        "MYB",
    ]

    # Trusted REGULATORY / agency domains (FDA / EMA / MHRA / PMDA / …). An official agency
    # document — an approval letter, a PRAC / CHMP agenda, a safety communication — is
    # authoritative even when, taken as a whole, it is not "genuinely about" one indication (a
    # PRAC agenda lists dozens of drugs across every therapy area), so the generic single-feed
    # relevance prompt would hard-drop it. Exactly like ``trusted_kol_publishers`` we skip that
    # relevance drop for these hosts; visibility is STILL gated by content routing
    # (``article_feeds.is_content``), so an agency doc only surfaces in a feed whose drug/topic
    # its own text actually names — this never force-shows off-topic content.
    trusted_regulatory_domains: list[str] = [
        "fda.gov", "accessdata.fda.gov", "ema.europa.eu", "mhra.gov.uk",
        "gov.uk", "pmda.go.jp", "hc-sc.gc.ca", "canada.ca", "tga.gov.au",
        "swissmedic.ch", "nmpa.gov.cn", "ec.europa.eu", "nice.org.uk",
        # The US federal rulemaking portal — an official agency source that the
        # monitoring source lists already carry (13 rows) but this list omitted.
        # Deliberately NOT added: bpiq.com and fdatracker.com, which the source lists
        # also type as "regulator". They are commercial trackers, not agencies, and
        # must not inherit an agency's carve-outs.
        "regulations.gov",
    ]

    # P3 Config-as-Template. OFF by default = today's behavior EXACTLY (every config consumer reads
    # its raw per-feed rows). ON = consumers that have been wired read their effective config through
    # config_resolver.resolve (the feed's class template ⊕ its stored overrides) instead — proven
    # byte-identical to the raw-row read by the per-consumer zero-diff gates before this is flipped.
    # A feed with no class template always keeps its legacy raw-row path (resolve returns None).
    # Read at request/task RUNTIME (settings is @lru_cache'd per process → restart to pick up).
    config_template_enabled: bool = False

    # P3-A5 resolver merged-payload cache. OFF by default = recompute the class merge on every resolve.
    # ON = cache the merged class payload keyed on the chain's (class_key, version) signature, so a
    # template write (which bumps version, P3-A7/migration) auto-invalidates it on next read. Avoids
    # re-folding the inheritance chain for a class shared by many feeds. Read at RUNTIME.
    config_resolver_cache: bool = False

    # P5-A1/A2 live-graph skill context. OFF by default = today's behavior (skills read their frozen
    # references/companies/*.md corpus). ON = run_skill assembles company background LIVE from the
    # entity graph + accumulated intel + the indication's landscape competitors (skills_runtime
    # .live_background) and swaps the closed-corpus prompt rule for a grounded-context one — so a skill
    # works for ANY indication with no per-indication corpus. A8: thin context flags the alert
    # 'preliminary'. Read at RUNTIME; needs a db passed to run_skill (callers do when on).
    live_graph_context: bool = False

    # Auto-fire a CI skill on an enriched article. OFF: a skill runs ONLY when a human presses
    # "Run Skill" on the article (or the Summarize tab) — nothing is generated in the background,
    # so no LLM spend and no branded .docx is produced or attached to an alert without a person
    # asking for it. The plain auto-alert still lands in the review queue (subject + summary from
    # the AI analysis); it just carries no skill document. ON = the previous behaviour: a
    # confidently-routed skill generates its .docx and its house-voice text replaces the alert body.
    # Read at RUNTIME via feature_flags, so the admin toggle takes effect without a restart.
    auto_skill_alerts: bool = False

    # P3-C1 recipients-from-assignments. OFF by default = today's behavior EXACTLY (alert recipients
    # come only from the email-keyed feed_recipients rows). ON = ADDITIVELY union in the
    # user_indication_assignment rows (role='recipient', channel to|bcc) joined to users — so
    # registered-user recipients are added WITHOUT ever dropping external (non-user) feed_recipients
    # emails. With the assignment table empty this is a no-op (zero-diff). Read at RUNTIME.
    recipients_from_assignments: bool = False

    # P4-A7 scheduling cutover. OFF by default = today's behavior EXACTLY (the 6 hardcoded
    # publisher/google MASH/AUD/ALD per-feed beats fire on their fixed crontabs). ON = those 6 beats
    # are replaced by two registry-driven dispatcher beats (publisher-dispatch every 5 min, google-
    # dispatch every 15 min) that fan out fetch_publisher_feed/fetch_feed only to the indications whose
    # tier cadence is due (app/scheduling.select_due_indications) — so onboarding #3,001 adds a row,
    # never a beat. Read at BEAT STARTUP (beat_schedule is built at import); restart beat to switch.
    # Rollback = flip the flag + restart (no schema change). The per-feed tasks are unchanged.
    use_feed_dispatchers: bool = False

    # P4-B1 parallel landscape sync. OFF by default = today's behavior EXACTLY (sync_landscape runs
    # the serial sync_all in-process). ON = sync_landscape builds a Celery chord — group(
    # sync_one_indication per DUE indication, tier-capped) | finalize_sync (the 4 global-once passes,
    # run once on fan-in) — on the dedicated rate-limited ctgov queue, with per-task session isolation
    # so one bad indication never fails the batch. Read at task RUNTIME; the chord needs a worker on
    # the ctgov queue. Rollback = flip flag (no schema change).
    use_sync_chord: bool = False

    # P4-C1 tier-aware alert-rule sweep. OFF by default = today's behavior EXACTLY (every enabled rule
    # is evaluated on every hourly sweep). ON = a rule is skipped on a sweep unless its tier cadence
    # (hot every sweep / standard ~3h / longtail ~12h, by the fastest tier among its
    # conditions.indications; a global rule = hot, never throttled) has elapsed since its last_swept_at
    # — bounding the hourly sweep at 3,000-indication scale. Read at task RUNTIME.
    tier_sweep_cadence: bool = False

    # P4-C7 per-indication alert-volume cap. OFF by default = today's behavior (no ceiling on immediate
    # fires). ON = beyond a tier ceiling per (indication, sweep) — hot 50 / standard 20 / longtail 5 —
    # further matches for that indication route to the DIGEST instead of firing immediate (nothing is
    # lost, just rolled up), so one noisy indication can't flood reviewers. Read at task RUNTIME.
    tier_alert_cap: bool = False

    # P4-C9 cross-indication alert dedup. OFF by default = today's behavior (the same underlying event
    # matched by several indications' rules fires several immediate alerts). ON = within one sweep, an
    # event whose cluster key already fired an immediate alert is not fired again — so one deal/readout
    # touching 5 indications produces ONE alert, not five. Uses the candidate's indication-independent
    # dedup key (e.g. trial_change:NCT:field:version), so distinct events never over-collapse.
    cross_indication_dedup: bool = False

    # P4-C8 digest rollup by indication. OFF by default = today's behavior (one digest Alert per RULE).
    # ON = the daily flush groups unflushed items by their INDICATION instead, so a user owning many
    # indications gets one rolled-up digest per indication (covering all rules), not one per rule.
    # Read at task RUNTIME.
    digest_rollup_by_indication: bool = False

    # P4-D3 tier-weighted catalyst budget. OFF by default = today's behavior (the global catalyst LLM
    # budget of `limit` articles/day is filled purely by recency). ON = a wider candidate pool is
    # fetched then re-ranked so HOT-indication articles fill the SAME fixed `limit` budget first
    # (spend the flat budget where it matters). LLM call count stays = `limit` (cost flat, D2 holds).
    tier_weighted_catalysts: bool = False

    # P4-C2 tier-aware monitor cadence. OFF by default = today's behavior (a monitor is due by its own
    # hourly/6h/daily cadence). ON = a minimum re-run FLOOR is added by the monitor's indication tier
    # (standard ≥6h, longtail ≥24h; hot none), derived from the indication predicate(s) in the
    # monitor's filter (no indication → hot, no floor) — so longtail monitors don't all run on the
    # hourly floor at scale. Read at task RUNTIME.
    tier_monitor_cadence: bool = False

    # ── Team login / RBAC ───────────────────────────────────────────────────
    # Secret used to sign JWT session tokens. MUST be set to a long random
    # string in production (e.g. `python -c "import secrets;print(secrets.token_urlsafe(48))"`).
    # If left blank the API refuses to start, so tokens can never be forged with
    # an empty key.
    auth_secret_key: str = ""
    # How long a login stays valid before the user must sign in again.
    auth_token_ttl_hours: int = 720  # 30 days — convenient for a small trusted team

    # First-run admin seed. The init container creates this account (role=admin)
    # if it does not already exist. Change the password after first login.
    admin_email: str = ""
    admin_password: str = ""
    admin_name: str = "Admin"

    # Comma-separated list of browser origins allowed by CORS. For the team
    # deployment set this to your Tailscale URL, e.g.
    # "https://pharma-pc.tailNNNN.ts.net". Localhost dev origins are always
    # allowed. Leaving it blank keeps CORS open ("*") for single-machine use.
    web_origins: str = ""

    # Absolute path to the built React SPA (the Vite `dist/` folder) mounted
    # into the container. When set and present, the API also serves the web app
    # so the whole product is reachable from one origin/URL. Blank = API only.
    static_dir: str = ""

    # ── Source-health alerting ──────────────────────────────────────────────
    # Notify when monitored sources break (failed / repeatedly failing / stale).
    # The hourly monitor alerts only on transitions (new breakages + recoveries).
    health_alert_enabled: bool = True
    health_alert_recipients: str = ""  # comma-separated; falls back to SMTP_FROM
    health_stale_hours: int = 72  # active source with no success in this long = stale
    health_failure_threshold: int = 3  # consecutive failures → degraded → alert

    # ── Automated source-URL repair (weekly self-heal for failed/degraded sources) ──
    # A company restructuring its site (mostly HTTP 404s) is the dominant failure mode
    # once a source has been live a while — this searches for a replacement URL, checks
    # it, and either auto-applies (high confidence) or flags it via the same health-alert
    # channel above. See app/source_repair.py.
    source_repair_enabled: bool = True
    brave_search_api_key: str = ""  # blank = task no-ops (logs + skips, no error)
    source_repair_min_confidence: float = 0.75  # LLM verify score to auto-apply vs flag
    source_repair_retry_days: int = 7  # don't re-search the same still-broken source more often


@lru_cache
def get_settings() -> Settings:
    """Return a process-wide cached Settings instance."""
    return Settings()


settings = get_settings()
