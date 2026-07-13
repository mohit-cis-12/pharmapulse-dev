# 12 — Deployment & Ops

Target: the existing single Windows-11 prod box running the compose stack behind a Cloudflare
tunnel (01-audit §1). Staging first (worktree, port 8001), then promote (merge → main →
`Start-Production.ps1` rebuild) — unchanged process.

## 1. New/changed pieces

| Piece | Change |
|---|---|
| **Python deps** (`pharma_ci/requirements.txt`) | `faster-whisper>=1.0` (pulls ctranslate2, tokenizers — **currently ABSENT; must be added**, it is the design-chosen local engine), `silero-vad` (VAD for the local live pass), `Pillow` (thumbnails), `imagehash` optional. **No new dep for Groq/Gemini/OpenAI** — Groq reuses the existing `openai` SDK via base_url; Gemini uses the already-pinned `google-genai`. |
| **System dep** | `ffmpeg` — add to the backend `Dockerfile` (`apt-get install -y ffmpeg`); used by live decode + finalize |
| **docker-compose.yml** | new service `live_worker` + volume `live_media` (also mounted into `api`) + `ollama` unchanged |
| **init chain** | append `python scripts/create_live_event_tables.py && python scripts/seed_live_defaults.py` (sources row, ai profile, RBAC keys) |
| **MinIO** | bucket `pharma-ci-live` auto-created at api startup (same pattern as existing bucket bootstrap) |
| **Config** (`app/config.py` + `.env.example`) | keys from 04 §5 |
| **SPA** | `npm run build` → live-mounted `dist/` (deliberate-timing gotcha, 01-audit §10.6) |

### `live_worker` service (compose sketch)

```yaml
  live_worker:
    build: .
    command: celery -A workers.celery_app worker -Q live -c 2 --max-tasks-per-child=0
    restart: unless-stopped
    environment: { <same env as celery_worker> }
    volumes:
      - live_media:/app/live_media
      - whisper_models:/root/.cache/huggingface   # persist model downloads
    shm_size: "512mb"
    depends_on: [redis, postgres, minio]
volumes:
  live_media: {}
  whisper_models: {}
```
`--max-tasks-per-child=0` (never recycle): the warm Whisper model must survive across tasks —
opposite of the crawl workers' recycle-at-75 policy (Chromium leak mitigation doesn't apply here).
`api` also mounts `live_media:/app/live_media` (chunk writes land there).

## 2. Resource envelope (existing box)

| Component | RAM | CPU |
|---|---|---|
| `small.en` int8 warm | ~0.7 GB | realtime transcription uses 1–2 cores in bursts |
| `distil-large-v3` int8 during post-pass | ~1.5 GB | 4 cores for 10–20 min |
| ffmpeg pipes | negligible | — |

One live session + normal pipeline load fits current hardware; two simultaneous live sessions is
the tested ceiling (concurrency 2). Post-pass runs queued, one at a time.

## 3. Cloudflare tunnel considerations

- All studio traffic is standard HTTPS request/response — no WS config needed (ADR-002).
- Upload sizes (≤1 MB chunks, ≤2 MB slides) are far below Cloudflare's 100 MB request cap; the
  `POST /recover` full-recording upload should chunk client-side at 50 MB parts.
- Quick-tunnel URL changes on restart (memory `laptop-migration-2026-06`) — the studio derives
  API base from `window.location`, so nothing breaks; but bookmarked event links die with the URL
  (named tunnel recommended for real use — already supported by `Start-Production.ps1` via
  `CLOUDFLARE_TUNNEL_TOKEN`).
- Tunnel outage mid-call: 03 §6 recovery path (local buffer + `/recover`).

## 4. Runbook

| Task | How |
|---|---|
| First deploy | staging worktree: add deps → `docker compose build` → `docker compose up -d` (init runs new scripts) → `npm run build` → smoke: `GET /live/health`, preflight probe |
| Daily start | unchanged `Start-Production.ps1` (new service starts with the stack) |
| Watch a live session | Console → Live health card; `docker logs -f pharma_ci-live_worker-1`; Flower (5555) queue `live` |
| ASR model change | AI-agnostic: edit `.env` (`LIVE_ASR_MODEL_*`) or per-event config; restart `live_worker` (models re-download into the volume) |
| Structuring model change | AI Settings UI → `event_structuring` profile (no restart — resolved per call) |
| Disk check | `GET /live/health` gauge; `docker system df`; MinIO console :9001 bucket size |
| Backup | live_* tables ride the existing pg backup scripts; MinIO `pharma-ci-live` added to the backup script's bucket list |

## 5. Disk budget & retention (the 81-GB lesson, 01-audit §10.3)

- Hard gate: before accepting Go-Live, api checks media disk usage < `live_max_disk_gb` (default
  40 GB) — refuse with a clear error, never die mid-call.
- `live_janitor` beat task (daily, queue `live`): delete chunk files for finalized sessions > 7 d;
  transient wavs (should already be gone); unstarred full videos > `live_retention_days`;
  audio+slides of **unshipped** events > `live_retention_days`; orphaned MinIO keys (no DB row).
  Shipped events keep audio + slides (sidecar references them) unless admin-archived.
- Janitor logs a one-line summary into the source-health alert channel when it frees > 5 GB or
  when usage > 80 % of budget.

## 6. Known environment risks

- **Seqrite EDR vs Docker/WSL** (memory `docker-wsl-seqrite-block`): symptom WSL 0xd0000022 on
  vhdx attach → Docker Desktop won't start. If it recurs, the whole stack (not just Live) is down;
  workaround history lives in that memory + `DOCS/Monitoring details/` watchdog.
- **Windows sleep during a call**: capture dies with the lid. Pre-flight reminds; optionally
  `Setup-AutoStart.ps1`-style powercfg guidance (`powercfg /change standby-timeout-ac 0`) in the
  runbook.
- **Browser throttling**: keep the Studio tab visible (06 §7).

## 7. GPU note (optional future)

If the box ever gets a CUDA GPU: set `LIVE_ASR_DEVICE=cuda`, `LIVE_ASR_MODEL_FINAL=large-v3`,
compute float16 — post-pass drops to ~2–4 min/hour and live pass can run `distil-large-v3`.
Requires the nvidia container runtime on Docker Desktop; no code changes (07 §6).

## 8. Monitoring hooks

`/live/health` feeds the Console card; the existing source-health alert path (hourly monitor,
transitions-only — `app/config.py:281-287`) gains two checks: live_worker heartbeat stale > 10 min
while a session is `recording` (page the analyst — the call is silently not transcribing), and
disk > 90 % budget.
