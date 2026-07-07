#!/usr/bin/env bash
# Phase 2c (SHIP rendering) acceptance — DOCS 09 §6-7, 04 §4.
# EventCaptureSidecar builder: a shipped event-capture article yields an inline
# sidecar (hero slide + top Q&A ≤3 + metrics ≤5 + counts); FeedNewsItem gains the
# event_capture field; and the CI-Skill template map resolves earnings_call/
# conference types to real TEMPLATES ids. Full scratch schema; no prod touch.
set -euo pipefail
cd "$(dirname "$0")/../../.."
COMPOSE="pharma_ci/docker-compose.yml"
export MSYS_NO_PATHCONV=1
SRC="/$(pwd)/pharma_ci/app"; WORKERS="/$(pwd)/pharma_ci/workers"; STORAGE="/$(pwd)/pharma_ci/storage"

docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;" -c "CREATE DATABASE live_selftest;"; psql -U "$POSTGRES_USER" -d live_selftest -q -c "CREATE EXTENSION IF NOT EXISTS vector;"' >/dev/null 2>&1
set +e
docker compose -f "$COMPOSE" run --rm --no-deps -T -v "${SRC}:/app/app:ro" -v "${WORKERS}:/app/workers:ro" -v "${STORAGE}:/app/storage:ro" api sh -c '
export DATABASE_URL="${DATABASE_URL%/*}/live_selftest"
python - <<PYEOF 2>/dev/null
import datetime
from app.database import Base, engine, SessionLocal
import app.models
from app.models.article import Article, ArticleStatus
from app.models.live_event import LiveEvent, LiveArtifact, LiveSession, LiveSlide
from app.schemas.feed import FeedNewsItem, EventCaptureSidecar
from app.live import feed as live_feed
Base.metadata.create_all(engine)
# FeedNewsItem carries the new field
assert "event_capture" in FeedNewsItem.model_fields
with SessionLocal() as db:
    a = Article(url="https://live.ci-scientists/e/x", title="AZN Q2", cleaned_text="# AZN", language="en", status=ArticleStatus.processing, content_type="event_capture", feed_key="BC_HRP", event_date=datetime.datetime(2026,7,29,11,30,tzinfo=datetime.timezone.utc))
    db.add(a); db.flush()
    ev = LiveEvent(title="AZN Q2", company="AstraZeneca", event_type="earnings_call", feed_keys=["BC_HRP"], starts_at=datetime.datetime(2026,7,29,11,30,tzinfo=datetime.timezone.utc), timezone="Asia/Kolkata", status="shipped", article_id=a.id)
    db.add(ev); db.flush()
    db.add(LiveArtifact(event_id=ev.id, version=2, status="final", full_md="# AZN Q2",
        qa_pairs=[{"idx":i,"asker":f"A{i}","question":"q","answerer":"CFO","answer":"a"} for i in range(5)],
        metrics=[{"label":f"m{i}","value":"$1B","t_ms":0} for i in range(7)]))
    sess = LiveSession(event_id=ev.id, status="done"); db.add(sess); db.flush()
    db.add(LiveSlide(session_id=sess.id, idx=0, ts_ms=1000, phash="ff", image_key="live/e/x/s/00000.jpg", starred=True))
    db.add(LiveSlide(session_id=sess.id, idx=1, ts_ms=2000, phash="ee", image_key="live/e/x/s/00001.jpg"))
    db.commit(); aid=a.id
    sc = live_feed.sidecars_for_articles(db, [aid])
    s = sc[aid]
    assert isinstance(s, EventCaptureSidecar)
    assert s.event_type=="earnings_call" and s.company=="AstraZeneca" and s.artifact_version==2
    assert s.qa_count==5 and len(s.top_qa)==3 and len(s.metrics)==5     # capped 3 / 5
    assert s.slide_count==2 and s.hero_slide_url=="/live/media/live/e/x/s/00000.jpg"   # starred first
print("  ok  EventCaptureSidecar: hero(starred)/qa(cap3)/metrics(cap5)/counts + FeedNewsItem.event_capture")
# CI-Skill template map resolves to real ids
from app.alert_templates import _EVENT_TYPE_TO_TEMPLATE_ID
assert _EVENT_TYPE_TO_TEMPLATE_ID["earnings_call"]=="Earnings"
assert _EVENT_TYPE_TO_TEMPLATE_ID["investor_conference"]=="Conference" and _EVENT_TYPE_TO_TEMPLATE_ID["medical_congress"]=="Conference"
print("  ok  template map: earnings_call->Earnings, conference-family->Conference")
print("PHASE2C_RENDER_OK")
PYEOF
'
rc=$?
set -e
docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;"' >/dev/null 2>&1
[ $rc -eq 0 ] && echo "PHASE2C SHIP RENDER: ALL GREEN" || { echo "PHASE2C SHIP RENDER: FAILED"; exit 1; }
