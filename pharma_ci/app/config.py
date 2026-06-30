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
    collation_provider: str = "ollama"
    collation_model: str = "gemma3:4b"
    alert_provider: str = "openai"
    alert_model: str = "gpt-4o-mini"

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


@lru_cache
def get_settings() -> Settings:
    """Return a process-wide cached Settings instance."""
    return Settings()


settings = get_settings()
