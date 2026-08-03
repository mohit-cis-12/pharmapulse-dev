"""FastAPI application entrypoint for the Pharma CI operating system."""
from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.responses import FileResponse

from app.config import settings
from app.api import (
    admin,
    ai_settings,
    alert_rules,
    alerts,
    analytics,
    article_alerts,
    articles,
    audit,
    auth,
    brief,
    catalysts,
    chat,
    collections,
    comments,
    config_templates,
    dashboard,
    deals,
    debrief,
    dedup_review,
    feature_flags,
    entities,
    onboarding as onboarding_api,
    events,
    export,
    feed,
    feed_config,
    feed_views,
    trial_changes,
    trial_page,
    filter_config,
    forecast,
    foresight,
    generate,
    graph,
    health,
    intel_analytics,
    investigators,
    landscape,
    live_events,
    live_sessions,
    monitors,
    notifications,
    ontology,
    position_watch,
    predict,
    registries,
    resolution,
    review,
    scheduling,
    screening,
    search,
    signals,
    source_allowlist,
    source_health,
    sources,
    synthesis,
    therapy_areas,
    transcription_settings,
    unsubscribe,
    watchlist,
    workflows,
)

# Fail fast if the token-signing secret is missing, so JWTs can never be forged
# with an empty key. (Only the API process imports this module; the init and
# worker containers are unaffected.)
if not settings.auth_secret_key:
    raise RuntimeError(
        "AUTH_SECRET_KEY is not set. Generate one and put it in pharma_ci/.env:\n"
        '  python -c "import secrets; print(secrets.token_urlsafe(48))"'
    )

app = FastAPI(
    title="Pharma CI",
    description=(
        "Industrial-grade pharma competitive-intelligence operating system. "
        "Monitors ~1000 sources daily through a distributed crawl, filter and "
        "AI-enrichment pipeline."
    ),
    version="0.1.0",
)

# CORS. For the team deployment the SPA is served from this same origin (so CORS
# is moot), but the owner's Electron/dev build still calls cross-origin from
# localhost. When WEB_ORIGINS is set we lock the allow-list to it + localhost
# dev; left blank, CORS stays open for single-machine use.
_DEV_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]
_configured_origins = [o.strip() for o in settings.web_origins.split(",") if o.strip()]
_allow_origins = (_configured_origins + _DEV_ORIGINS) if _configured_origins else ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allow_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(sources.router)
app.include_router(articles.router)
app.include_router(alerts.router)
app.include_router(alert_rules.router)
app.include_router(review.router)
app.include_router(dashboard.router)
app.include_router(feed.router)
app.include_router(feed_views.router)
app.include_router(trial_changes.router)
app.include_router(trial_page.router)
app.include_router(feed_config.router)
app.include_router(filter_config.router)
app.include_router(source_allowlist.router)
app.include_router(source_health.router)
app.include_router(article_alerts.router)
app.include_router(ai_settings.router)
app.include_router(transcription_settings.router)
app.include_router(generate.router)
app.include_router(workflows.router)
app.include_router(entities.router)
app.include_router(debrief.router)
app.include_router(watchlist.router)
app.include_router(search.router)
app.include_router(screening.router)
app.include_router(export.router)
app.include_router(monitors.router)
app.include_router(analytics.router)
app.include_router(chat.router)
app.include_router(landscape.router)
app.include_router(live_events.router)
app.include_router(live_sessions.router)
app.include_router(investigators.router)
app.include_router(graph.router)
app.include_router(forecast.router)
app.include_router(predict.router)
app.include_router(foresight.router)
app.include_router(events.router)
app.include_router(catalysts.router)
# Token-authenticated .ics feed — registered separately BECAUSE it must stay session-free
# (calendar clients send no Authorization header). See catalysts.public_router.
app.include_router(catalysts.public_router)
app.include_router(signals.router)
app.include_router(position_watch.router)
app.include_router(registries.router)
app.include_router(resolution.router)
app.include_router(ontology.router)
app.include_router(synthesis.router)
app.include_router(deals.router)
app.include_router(comments.router)
app.include_router(therapy_areas.router)
app.include_router(config_templates.router)
app.include_router(scheduling.router)
app.include_router(onboarding_api.router)
app.include_router(feature_flags.router)
app.include_router(dedup_review.router)
app.include_router(collections.router)
# Public share-link view — session-free by design. See collections.public_router.
app.include_router(collections.public_router)
app.include_router(audit.router)
app.include_router(intel_analytics.router)
app.include_router(notifications.router)
app.include_router(brief.router)
app.include_router(unsubscribe.router)


# ── Static web app (SPA) ─────────────────────────────────────────────────────
# When STATIC_DIR points at a built Vite `dist/`, serve the whole UI from this
# same origin so the product is reachable from one URL (and the team never hits
# CORS). All API routers are registered ABOVE, so they always take precedence
# over the SPA catch-all defined here.
_static_dir = settings.static_dir.strip()
_index_file = os.path.join(_static_dir, "index.html") if _static_dir else ""
# Only mount the SPA if it's actually built (index.html present) — an empty
# bind-mount must not turn every route into a 500.
if _static_dir and os.path.isfile(_index_file):
    _assets_dir = os.path.join(_static_dir, "assets")
    if os.path.isdir(_assets_dir):
        app.mount("/assets", StaticFiles(directory=_assets_dir), name="assets")

    _static_root = os.path.realpath(_static_dir)

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str) -> FileResponse:
        """Serve a real static file if it exists, else the SPA's index.html.

        ROOT CONTAINMENT (load-bearing): ``full_path`` is attacker-controlled and can
        contain ``../``. Without the realpath check below, ``os.path.join(_static_dir,
        "../.env.bak")`` escapes the web root and this catch-all would serve any file the
        process can read — the sibling ``.env.bak*`` at ``/app`` carry live secrets. The
        edge (uvicorn/httptools) rejects ``../`` in the public path with 400, but that is
        an accident of the fronting stack, not a control; a direct caller on the bound
        port is unprotected. Resolve the candidate and confirm it stays under the web
        root before serving; anything else falls through to index.html (the SPA router).
        """
        if full_path:
            candidate = os.path.realpath(os.path.join(_static_dir, full_path))
            # `+ os.sep` so `/app/web-secret` can't pass a `/app/web` prefix check.
            within_root = candidate == _static_root or candidate.startswith(
                _static_root + os.sep
            )
            if within_root and os.path.isfile(candidate):
                return FileResponse(candidate)
        return FileResponse(_index_file)

else:

    @app.get("/", tags=["root"])
    def root() -> dict:
        """Service banner (shown when the SPA bundle isn't mounted)."""
        return {"service": "pharma-ci", "version": app.version, "docs": "/docs"}
