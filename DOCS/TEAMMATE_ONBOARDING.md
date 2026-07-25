# Setting Up PharmaPulse CI On a Teammate's PC

> A step-by-step guide for getting a **full, independent copy** of the platform running on
> a new teammate's own Windows PC — including the option to expose it (Tailscale/Cloudflare)
> and run the same watchdog/backup/autostart safety net as the primary machine.
>
> This is the front door for *this specific scenario*. For deeper detail on any one topic,
> jump to the linked doc in each section rather than re-deriving it here.

---

## 1. Requirements checklist

| Requirement | Why | Notes |
|---|---|---|
| **Windows 10/11** | The ops scripts (`*.ps1`) are PowerShell-only | |
| **Docker Desktop** (WSL2 backend) | The entire backend — Postgres, Redis, MinIO, FastAPI, Celery, Ollama — runs in Docker | You do **not** need Python or Postgres installed on the host. A reboot is usually required after install. |
| **Node.js 20 LTS or newer + npm** | Needed on the host only to build/run the frontend | The Vite build output (`dist/`) is mounted read-only into the API container — the backend doesn't build it. |
| **Git** | To get and update the code | Recommended even if you initially copy the code some other way — you'll want normal `git pull` afterwards. |
| **cloudflared** *(optional)* | Only if exposing the instance publicly | The launcher script installs it automatically via `winget` if missing. |
| **Tailscale** *(optional)* | Only if exposing the instance to teammates over a private network instead | Free personal plan covers 3 users / 100 devices. |

**Hardware headroom:** aim for **16GB+ RAM** and **~40GB free disk**. The stack pulls a local
LLM (`gemma3:4b` via Ollama, CPU inference) and an embedding model (`bge-m3`), plus a stealth
Chromium browser layer (`scrapling install`, ~1GB) for anti-bot crawling. This isn't theoretical
caution — a duplicated instance of this stack once pinned a CPU at 695% running `gemma3:4b`
inference and starved the API into 500/502s on the primary machine. Give it real headroom,
especially if anything else is running on the same box.

---

## 2. Getting the code onto the teammate's PC

Pick **one** of these two options.

### Option A (recommended): clone the private GitHub repo

The platform has a private, secret-scrubbed mirror at `github.com/dikshantbhatia09/pharmapulse-ci`
that exists specifically for this kind of onboarding — separate from the internal dev repo, which
has no git remote at all.

**Before inviting the teammate:** this mirror needs to be re-synced first if it's more than a few
days stale (check the last commit date). Re-syncing means re-running the snapshot procedure —
`git archive HEAD` from the dev repo → extract into the publish folder → scrub any credential
literals from test files → grep-gate for leaked secrets → commit → push. Do this before handing
out access so the teammate doesn't start from stale code.

Then:
1. Add the teammate as a collaborator on the GitHub repo.
2. They run: `git clone https://github.com/dikshantbhatia09/pharmapulse-ci.git`

### Option B (faster, if immediate freshness matters more than clean git history): shared-drive snapshot

`Publish-ToSharedDrive.ps1` (repo root) already exists for exactly this purpose — its own
docstring says "a new hire is about to be given access." Run it from the primary PC:

```powershell
powershell -ExecutionPolicy Bypass -File .\Publish-ToSharedDrive.ps1
```

It stages a sanitized snapshot of the **current** live tree (not whatever was last pushed to
GitHub) into a shared OneDrive folder, with a hard gate that aborts the whole publish if any
key-shaped string is detected. Good when the teammate is already on the same OneDrive tenant.

### ⚠️ Critical gotcha — regardless of which option you use

**The teammate's working copy must live in a plain local folder — never inside a
OneDrive/Dropbox/Google Drive–synced path.** Docker bind-mounts the repo folder directly; cloud
sync clients turn files into on-demand placeholders, which silently breaks those mounts. This is
exactly what took production down once already. If you used Option B, the teammate must **copy
the snapshot folder out** of their synced OneDrive to somewhere like `C:\Dev\pharmapulse-ci\`
before running anything in it.

---

## 3. Secrets — what to reuse, what to generate fresh, what to leave blank

All config lives in **`pharma_ci/.env`** (copy it from `pharma_ci/.env.example` — **not** the
root-level `.env.example`, which is an unrelated leftover from a different project scaffold and
isn't read by anything in this codebase).

| Category | Variables | What to do |
|---|---|---|
| **Generate fresh — never copy from the primary instance** | `AUTH_SECRET_KEY`, `ENCRYPTION_KEY`, `ADMIN_EMAIL` / `ADMIN_PASSWORD` | `AUTH_SECRET_KEY`: leave blank — the launcher scripts auto-generate one; or run `python -c "import secrets; print(secrets.token_urlsafe(48))"`. `ENCRYPTION_KEY`: run `python scripts/generate_key.py` inside the backend — fine to leave blank too, since there's no cloned encrypted data on a fresh DB that needs decrypting. `ADMIN_EMAIL`/`ADMIN_PASSWORD`: the teammate's **own** login, not the primary admin's. |
| **Reuse — transfer over a secure channel (password manager, not git/email/Slack in plaintext)** | `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `VOYAGE_API_KEY`, `BRAVE_SEARCH_API_KEY` | These are the ones with real provisioning cost — reuse the team's existing keys here. All are optional and degrade gracefully if left blank (the pipeline falls back to local Ollama / heuristics), so only copy what's actually needed for the teammate's work. |
| **Leave blank — do NOT copy** | `SMTP_USER` / `SMTP_PASSWORD`, `SLACK_WEBHOOK_URL`, `HEALTH_ALERT_RECIPIENTS`, `CLOUDFLARE_TUNNEL_TOKEN` | If copied, a second independent instance runs its own Celery Beat on the same schedule and would **double-send real alert emails/Slack messages to the same live recipients.** `CLOUDFLARE_TUNNEL_TOKEN` is bound to the primary instance's named-tunnel DNS route — reusing it conflicts with that route. If the teammate wants their own tunnel later, they provision their own token/domain. |
| **Leave at `.env.example` defaults** | `DATABASE_URL`, `POSTGRES_*`, `REDIS_URL`, `CELERY_*`, `S3_*` (MinIO) | Internal Docker-network-only credentials, never exposed on a host port. No reason to change them. |

---

## 4. First boot

```powershell
cd pharma_ci
copy .env.example .env      # then edit .env per the table above
docker compose up -d --build
```

This builds the app image, starts every service, and runs a one-shot `init` container that
applies DB migrations and seeds reference data (~1000 monitored sources, priority-rule weights,
ontology). It's idempotent, so re-running `docker compose up` later is always safe.

```powershell
docker compose ps           # "init" should show Exited (0); everything else "running"
docker compose logs init    # migration + seed output, if you want to watch it
```

Then, from the **repo root** (not `pharma_ci/`):

```powershell
npm install
npm run dev                 # http://localhost:3000
```

No frontend `.env` is needed — the app resolves the backend at `http://localhost:8000` by
default automatically (`src/pipeline/api.ts`), and that can be overridden later from within the
app's UI if the backend ever runs somewhere else.

---

## 5. Verify it's actually working

```powershell
curl http://localhost:8000/health              # db / redis / s3 all "connected"
curl http://localhost:8000/sources/stats/summary
```

- Open the API docs: <http://localhost:8000/docs>
- MinIO console: <http://localhost:9001> (default `minioadmin` / `minioadmin`)
- Flower (Celery jobs): <http://localhost:5555>
- Log in to the web app (`http://localhost:3000` in dev, or `:8000` once built) with the
  teammate's own `ADMIN_EMAIL` / `ADMIN_PASSWORD`.
- Confirm Ollama finished pulling its models: `docker compose logs ollama-pull`
- The dashboard is empty until the pipeline actually runs a cycle. Celery Beat dispatches crawls
  every 30 minutes automatically; to trigger one immediately:
  ```powershell
  docker compose exec celery_worker celery -A workers.celery_app call workers.crawl_tasks.dispatch_crawl_batch
  ```

---

## 6. Optional — exposing the instance to others

Only needed if the teammate wants other people to reach *their* instance. Not required for solo
local development.

- **Team-only, private network:** `powershell -ExecutionPolicy Bypass -File .\Start-Team-Server.ps1`
  (uses Tailscale). Full walkthrough: [`DOCS/TEAM_ACCESS.md`](TEAM_ACCESS.md).
- **Public URL, anyone with the link:** `powershell -ExecutionPolicy Bypass -File .\Start-Public-Server.ps1`
  (uses a free Cloudflare quick tunnel by default; a permanent named tunnel needs the teammate's
  own domain). Full walkthrough: [`DOCS/PUBLIC_ACCESS.md`](PUBLIC_ACCESS.md).

Either way: all service ports bind to `127.0.0.1` only, LLM keys never reach the browser bundle,
and changing `AUTH_SECRET_KEY` signs everyone out.

---

## 7. Optional — keeping it alive 24/7

Only relevant if this PC is meant to stay always-on as a real second host, not just a dev
sandbox:

- `Setup-AutoStart.ps1` — restarts the stack at login after a reboot/Windows Update.
- `Setup-Watchdog.ps1` — a 5-minute health check with one self-heal attempt and an email alert if
  still down.
- `Setup-Backups.ps1` — a nightly `pg_dump` + MinIO tar to the teammate's own OneDrive, 14-day
  retention.

Mechanics for each: [`DOCS/BACKUP_RESTORE.md`](BACKUP_RESTORE.md) and
[`DOCS/Platform-Architecture/12-deployment-environments-and-operations.md`](Platform-Architecture/12-deployment-environments-and-operations.md).

---

## 8. Optional — if the teammate will also ship code changes

The primary PC uses a test-on-staging-then-promote workflow: a sibling git **worktree** on the
`staging` branch (`Start-Staging.ps1`), promoted into `main` via
`Promote-StagingToProduction.ps1` (which backs up the DB first, merges, rebuilds, and health-checks).
The teammate can set up the same pattern on their own PC with `git worktree add` once they're
past initial setup. Full detail: [`DOCS/ENVIRONMENTS.md`](../DOCS/ENVIRONMENTS.md) and chapter 12
above — don't duplicate it here.

---

## 9. Windows / Docker gotchas worth knowing up front

- **`core.autocrlf=true`** makes `git status` show ~120 "modified" files that are just
  line-ending noise, not real changes. Use `git diff --ignore-cr-at-eol` to see what's actually
  different. Don't `git add -A` on reflex.
- **Never run `docker compose down -v`** — the `-v` flag deletes the named volumes, i.e. the
  database and all files. Plain `down` / `up` / `restart` never touch volume data.
- **Modern Docker uses `docker compose`** (with a space) — the old hyphenated `docker-compose`
  binary isn't shipped anymore.
- **If Docker Desktop refuses to start at all**, check whether antivirus/EDR software (e.g.
  Seqrite) is blocking the WSL2 virtual disk from attaching — this has happened before and looks
  like a generic Docker failure until you check the AV logs.
- **If the build fails with `exit code: 1`** and no visible reason:
  `docker compose build --no-cache --progress=plain` shows which package actually failed.

---

## 10. Where to go deeper

| Doc | Covers |
|---|---|
| [`README.md`](../README.md) | Product overview, architecture diagram, tech stack |
| [`pharma_ci/RUN.md`](../pharma_ci/RUN.md) | Backend-only run/verify/troubleshoot steps |
| [`DOCS/ENVIRONMENTS.md`](ENVIRONMENTS.md) | Production vs. staging isolation, promote flow |
| [`DOCS/TEAM_ACCESS.md`](TEAM_ACCESS.md) | Tailscale team exposure, per-user permissions |
| [`DOCS/PUBLIC_ACCESS.md`](PUBLIC_ACCESS.md) | Cloudflare Tunnel (quick + named), public exposure |
| [`DOCS/BACKUP_RESTORE.md`](BACKUP_RESTORE.md) | Backup/restore mechanics, disaster recovery |
| [`DOCS/SECURITY.md`](SECURITY.md) | Secret rotation, login protection, exposure notes |
| [`DOCS/Platform-Architecture/`](Platform-Architecture/README.md) | Full 14-chapter architecture handbook |
