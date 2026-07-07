# CI Scientists Live — autonomous build acceptance harness

Machine-checkable gates for the Live event-capture extension (DOCS/Video-Extension-Platform,
authoritative build spec: `18-BUILD-READINESS.md` §5). Built by the `/loop` autonomous build.

## How these run WITHOUT disturbing production

The prod stack (`pharma_ci-*`) runs from `../../pharma_ci` and **COPYs** app code into the image
(see `docker-compose.yml:179`) — so new backend code is NOT live in the running containers until a
rebuild. Rebuilding prod is disruptive, so the loop does **not** do it. Instead these gates run new
code against the **live DB** using a throwaway one-off container that bind-mounts the working-tree
`app/` over the image:

```
docker compose -f pharma_ci/docker-compose.yml run --rm --no-deps \
    -v "//c/.../pharma_ci/app:/app/app:ro" api python - < test.py
```

`--no-deps` reuses the already-running postgres/redis/minio; the mount makes the container run the
**edited** code. Nothing is written to the prod schema unless a test explicitly commits (they don't;
DDL gates use a scratch throwaway database).

## Gate status legend

- **GREEN**  — asserted and passing here.
- **AMBER**  — cannot be verified in this environment (missing cloud key, needs a real live call, or
  needs a prod/staging rebuild); documented, NOT a build failure (per 18 §3/§4).
- **RED**    — a real failure to fix before proceeding.

## Human gates (18 §3 — the loop must NOT fake these)

- A real live earnings call captured in production, confirmed end-to-end (feed item + .docx).
- Real copyrighted webcast fixtures (the loop builds a **synthetic** substitute instead — §6).
- Cloud provider API keys the loop does not hold (GEMINI_API_KEY, GROQ_API_KEY are unset here →
  those engines are AMBER until a key is added in Settings/.env).

## Scripts

| Script | Phase | What it asserts |
|---|---|---|
| `phase0t_check.sh` | 0-T | TEXT provider-switching: new profiles resolve, defaults correct, validator, existing profiles intact |
| `phase0_dblayer_check.sh` | 0 | DDL valid+idempotent on a scratch DB, 9 tables, no articles FK, composite PK, compose-chain wiring, full-app import + perms/config/section-key registered |
| `phase0_backend_check.sh` | 0 | /live route registration + Celery live-queue/routes/tasks/time-limits + tz/catalyst logic (Tier 1); full TestClient events-CRUD round-trip on scratch DB — POST→201 IST→UTC, catalyst sync, 422 validation, list/get/patch, cancel (Tier 2) |
| `phase0_frontend_check.sh` | 0 | tsc --noEmit + production vite build (throwaway; prod dist untouched) + Playwright E2E (`live_events.pw.spec.ts`, config `pw.config.ts`): real Chromium drives the built bundle with a mocked backend — login-bypass → Live Events tab → New Event → save → detail → back → list |
| `phase1_capture_check.sh` | 1a | Session-lifecycle API round-trip on scratch DB: Go Live (create+resume), chunk idempotency/gap-422/oversize-413, slide store + server near-dup guard + manual bypass, markers (qa_start singular), poll (segments/slides/health), authed media proxy (+404), end→processing/409-after-close |
| `phase1b_transcriber_check.sh` | 1b | Lazy-import guard (app loads w/o faster-whisper, `warm()` amber) + `session_transcriber` loop with mocked ASR: concat→upsert `source='live'` idx0..N, mark chunks transcribed, exit-on-close, in-place revision (no dup rows) |
| `phase1b_asr_check.sh` | 1b | **HEAVY** (pip + model download): actually installs faster-whisper, loads `tiny.en`, decodes a synthetic stdlib-`wave` WAV → proves the local ASR path runs on this box (18 §4.2). AMBER if no network |
| `phase1c_studio_check.sh` | 1c | tsc + build + Playwright Studio E2E (`studio.pw.spec.ts`): fabricated getDisplayMedia stream (canvas+oscillator) drives the REAL recorder/detector/uploader/poll — Go Live→Studio→start→live transcript+slide+chunk-upload+Mark-Q&A→End→processing |

| `phase2a_switching_check.sh` | 2a | `resolve_transcription_engine` precedence (force-local congress/embargo/offline, explicit override, DB row, env default) + `_fallback_chain` (dedup, terminal faster_whisper, force-local is local-only) + `/transcription-settings` API (GET no-key-leak, PUT persist+resolve, 422/404 validation, RBAC 403, POST /test probe) |
| `phase2b_structuring_check.sh` | 2b | `run_structuring` S1-S9 (mocked classify_json) → §6 shapes (t_ms/idx/feed_key/why/weight) + S9 slide alignment + full_md; `process_event` on scratch DB BOTH engine paths (mocked transcribe) → live_artifacts (§6) + final segments + event `ready` |
| `phase2c_ship_check.sh` | 2c | enrich_article `manual_ship`/`analysis_overrides` kwargs (regression contract) + EVENT_WEIGHT[earnings_call]=80; finalize→ship→reship→unship on full scratch schema (enqueue stubbed): articles row (event_capture/tier1/event_date=starts_at/feed_key) + article_feeds attach + live_ship_log + event shipped; 412/403/422 guards; re-ship no duplicate; unship hides |

**Deployed-stack check-in** (run after deploy, against the LIVE api at :8000):
`deployed_api_check.sh` — mints an admin token and does a real authenticated HTTP round-trip
(create→list→detail→patch→catalyst-sync→cancel→delete cleanup); proves the deployed backend +
catalyst calendar + RBAC work against the prod DB, leaving no residue. (`deployed_smoke.pw.spec.ts`
+ `pw.deployed.config.ts` are a browser variant for a live stack; headless can hang on the full app
boot in some environments — the API check + the mocked-bundle browser gates cover the same flow.)

Playwright configs: `pw.config.ts` (serves the throwaway prod bundle via `vite preview`, fake-media launch flags). Both `*.pw.spec.ts` specs are selected per-gate with `-g`. The Live Models settings tab (`LiveTranscriptionSettings.tsx`) is covered by tsc + the 2a backend API gate.
