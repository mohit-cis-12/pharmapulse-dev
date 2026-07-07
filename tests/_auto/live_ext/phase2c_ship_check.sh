#!/usr/bin/env bash
# Phase 2c (SHIP core) acceptance — DOCS 09, 18 §5 "SHIP".
# Regression contract: enrich_article gains manual_ship/analysis_overrides (defaults
# unchanged) + EVENT_WEIGHT["earnings_call"]=80. Then finalize→ship→reship→unship on a
# scratch DB (full schema; enrich enqueue stubbed): the articles row is a native feed
# item (content_type=event_capture, source_tier=1, event_date=starts_at, feed_key),
# attached on article_feeds, logged in live_ship_log, event shipped; 412/403/422 guards;
# re-ship updates the SAME article (no duplicate); unship hides it. No prod touch.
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
from sqlalchemy import select
from app.database import Base, engine, SessionLocal
import app.models
from app.models.therapy_area import TherapyArea
from app.models.user import User, UserRole
from app.models.live_event import LiveEvent, LiveArtifact, LiveShipLog
from app.models.article import Article, ArticleStatus
from app.models.article_feed import ArticleFeed
from app.security import create_access_token
import workers.enrich_tasks as ET
cv = ET.enrich_article.run.__code__.co_varnames
assert "manual_ship" in cv and "analysis_overrides" in cv
from app.materiality import EVENT_WEIGHT
assert EVENT_WEIGHT["earnings_call"]==80
class _Stub:
    @staticmethod
    def delay(*a, **k): return None
ET.enrich_article = _Stub()
Base.metadata.create_all(engine)   # full schema (vector extension enabled)
# The UNIQUE(article_id, feed_key) that attach_article_to_feeds ON CONFLICTs on is added by
# the real init script (create_article_feeds_table), not the ORM model — mirror it here.
from sqlalchemy import text as _sqltext
with engine.begin() as _conn:
    _conn.execute(_sqltext("ALTER TABLE article_feeds ADD CONSTRAINT uq_article_feeds_test UNIQUE (article_id, feed_key)"))
with SessionLocal() as db:
    db.add(TherapyArea(key="BC_HRP", label="BC", enabled=True, is_default=True, position=0, onboarding_status="active", activity_tier="standard"))
    admin = User(email="ship-admin@t", role=UserRole.admin, is_active=True, permissions=[])
    member = User(email="ship-member@t", role=UserRole.member, is_active=True, permissions=[])
    db.add_all([admin, member]); db.commit(); db.refresh(admin); db.refresh(member); aid=str(admin.id); mid=str(member.id)
    ev = LiveEvent(title="AZN Q2", company="AstraZeneca", ticker="AZN", event_type="earnings_call", feed_keys=["BC_HRP"], starts_at=datetime.datetime(2026,7,29,11,30,tzinfo=datetime.timezone.utc), timezone="Asia/Kolkata", duration_min=60, status="ready")
    db.add(ev); db.flush()
    db.add(LiveArtifact(event_id=ev.id, version=1, status="draft", exec_summary="AZN oncology +14%.", full_md="# AZN Q2 line", qa_pairs=[{"idx":0,"assets":["Enhertu"]}], highlights=[{"asset":"Dato"}], llm_meta={"summary":{"headline":"AZN Q2 +14%","so_what":"Pressure."}}))
    db.commit(); eid=str(ev.id)
from fastapi.testclient import TestClient
from app.main import app
c = TestClient(app); A={"Authorization": f"Bearer {create_access_token(aid)}"}; M={"Authorization": f"Bearer {create_access_token(mid)}"}
assert c.post(f"/live/events/{eid}/ship", headers=A, json={"feed_keys":["BC_HRP"],"headline":"AZN Q2"}).status_code==412
assert c.post(f"/live/events/{eid}/artifact/finalize", headers=A).json()["status"]=="final"
assert c.post(f"/live/events/{eid}/ship", headers=M, json={"feed_keys":["BC_HRP"],"headline":"x"}).status_code==403
assert c.post(f"/live/events/{eid}/ship", headers=A, json={"feed_keys":["NOPE"],"headline":"x"}).status_code==422
r = c.post(f"/live/events/{eid}/ship", headers=A, json={"feed_keys":["BC_HRP"],"headline":"AZN Q2: Enhertu +42%","event_type":"earnings_call"})
assert r.status_code==201, r.text
art_id = r.json()["article_id"]
with SessionLocal() as db:
    a = db.get(Article, art_id)
    assert a.content_type=="event_capture" and a.source_tier==1 and a.publisher=="CI Scientists Live" and a.feed_key=="BC_HRP"
    assert a.event_date.date()==datetime.date(2026,7,29) and a.status==ArticleStatus.processing and a.cleaned_text.startswith("# AZN Q2")
    assert [x.feed_key for x in db.execute(select(ArticleFeed).where(ArticleFeed.article_id==art_id)).scalars().all()]==["BC_HRP"]
    assert db.execute(select(LiveShipLog).where(LiveShipLog.article_id==art_id)).scalars().first().action=="ship"
    e = db.get(LiveEvent, eid); assert e.status=="shipped" and str(e.article_id)==art_id
r2 = c.post(f"/live/events/{eid}/reship", headers=A, json={"feed_keys":["BC_HRP"],"headline":"AZN Q2 (revised)"})
assert r2.status_code==201 and r2.json()["article_id"]==art_id
with SessionLocal() as db:
    assert db.get(Article, art_id).title=="AZN Q2 (revised)" and len(db.execute(select(Article)).scalars().all())==1
    assert any(l.action=="reship" for l in db.execute(select(LiveShipLog).where(LiveShipLog.article_id==art_id)).scalars().all())
assert c.post(f"/live/events/{eid}/unship", headers=A).json()["unshipped"] is True
with SessionLocal() as db:
    assert db.get(Article, art_id).status==ArticleStatus.filtered_out and db.get(LiveEvent, eid).status=="ready"
print("  ok  regression kwargs + EVENT_WEIGHT; finalize->ship->reship->unship + guards (412/403/422)")
print("PHASE2C_CORE_OK")
PYEOF
'
rc=$?
set -e
docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;"' >/dev/null 2>&1
[ $rc -eq 0 ] && echo "PHASE2C SHIP CORE: ALL GREEN" || { echo "PHASE2C SHIP CORE: FAILED"; exit 1; }
