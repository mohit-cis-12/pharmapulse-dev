# The Laptop as Staging

**Date:** 2026-07-24
**After cutover:** `C:\Dikshant\Platform\pharmapulse-ci v5` stops being production and becomes the staging/dev environment.
**Supersedes:** the production half of [../ENVIRONMENTS.md](../ENVIRONMENTS.md). The staging half of that document stays accurate and this builds on it.

---

## 1. What changes, and what does not

Today there are already three worktrees of one repository on this laptop:

```
C:/Dikshant/Platform/pharmapulse-ci v5        [feat/onclive-kol-capture]  ← prod worktree
C:/Dikshant/Platform/pharmapulse-ci-staging   [staging]
C:/Dikshant/Platform/pharmapulse-ci-live      [feat/live-events-complete]
```

Two Docker Compose projects share the machine: `pharma_ci` (prod) and `pharmaci_staging`.

**After cutover the model inverts.** `pharma_ci` on this laptop is no longer authoritative. What was "production on my PC, staging beside it" becomes "everything here is pre-production; the VM is authoritative."

| | Before | After |
|---|---|---|
| Authoritative production | `pharma_ci` project on this laptop | `ci-prod-01` VM |
| This laptop's role | prod + staging + dev, all competing for 16 GB | staging + dev only |
| Public exposure | Cloudflare quick tunnel from here | **None.** Local only. |
| Outbound email / Slack | live | **disabled** |
| RAM pressure | prod + staging on a 7.75 GiB WSL2 ceiling | one stack at a time — the constraint largely goes away |
| Deploy target | rebuild in place | push → VM pulls |

**The single biggest practical win:** the sibling capacity study's #1 blocker — the WSL2 ceiling with prod and staging stacked on it — stops mattering, because production is no longer on this box.

---

## 2. Reconfiguring the laptop (after the 7-day soak)

Do this **only after** the VM has run clean for a week and you have accepted that rollback ([06](06-data-migration-and-cutover.md) §7) has expired.

### 2a. Retire the production role

```powershell
cd "C:\Dikshant\Platform\pharmapulse-ci v5"

# 1. Take a final archival backup and put it somewhere that is not this laptop.
powershell -ExecutionPolicy Bypass -File .\Backup-Production.ps1 -RetentionDays 3650

# 2. Kill the public exposure. This is the important one.
Get-Process cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force
powershell -ExecutionPolicy Bypass -File .\Setup-AutoStart.ps1 -Remove
powershell -ExecutionPolicy Bypass -File .\Setup-Watchdog.ps1 -Remove
powershell -ExecutionPolicy Bypass -File .\Setup-Backups.ps1  -Remove

# 3. Delete the laptop's tunnel in the Cloudflare dashboard so its token is dead.
```

Then remove `CLOUDFLARE_TUNNEL_TOKEN` from `pharma_ci/.env` here, so nobody can accidentally re-expose this box by running an old launcher.

> **Do not delete the volumes.** `pharma_ci_postgres_data` on this laptop is your last cold copy of the pre-migration state. Keep it until at least one *rehearsed restore from the VM's own backups* has succeeded ([06](06-data-migration-and-cutover.md) §6, T+day-2).

### 2b. Rename the role in place

The cleanest arrangement keeps this worktree but stops calling it production:

```powershell
# pharma_ci/.env in this folder
COMPOSE_PROJECT_NAME=pharmaci_dev
API_PORT=8002
REDIS_PORT=6381
MINIO_PORT=9020
MINIO_CONSOLE_PORT=9021
FLOWER_PORT=5557
FRESHRSS_PORT=8083
```

Changing `COMPOSE_PROJECT_NAME` means this stack now uses **new, empty volumes** (`pharmaci_dev_*`). The old `pharma_ci_*` volumes remain on disk, untouched, as the archival copy. That is exactly what you want: a clean dev environment and an intact cold copy.

The existing `pharmapulse-ci-staging` worktree (project `pharmaci_staging`, ports 8001/6380/9010/5556/8082) continues to be the staging environment, unchanged. `Start-Staging.ps1` still works and still refuses to run unless `COMPOSE_PROJECT_NAME=pharmaci_staging` — that guard is now protecting you from a different mistake, but it still protects you.

### 2c. Update the guardrails

`Which-Env.ps1` detects prod/staging from `COMPOSE_PROJECT_NAME`, the git branch, and the folder name. After the rename it will report this folder as neither. **Update it** to know about `pharmaci_dev`, and to print a loud banner reading something like *"PRODUCTION IS ON ci-prod-01 — nothing you do here reaches clients."* The point of that script has always been to stop you acting on the wrong environment; its definition of "wrong" just changed.

---

## 3. The new promotion flow

The old flow was `merge staging → main`, then rebuild in place with `Start-Team-Server.ps1`. Production is no longer in place.

```
  dev worktree (feat/*)         staging worktree (staging)        ci-prod-01 (main)
  ─────────────────────         ──────────────────────────        ──────────────────
  write code                    merge feat/* → staging
  run unit tests          ──▶   Clone prod data down       ──▶    git pull origin main
  local stack :8002             full stack :8001                  deploy.sh
                                run E2E gates                     health.sh
                                sign off                          smoke test
                                     │
                                     └── merge staging → main, push origin main
```

Concretely:

```powershell
# 1. Feature work lands on staging
cd "C:\Dikshant\Platform\pharmapulse-ci-staging"
git merge feat/my-change
powershell -ExecutionPolicy Bypass -File .\Start-Staging.ps1
# ... test ...

# 2. Promote to main and publish
git checkout main
git merge staging
git push origin main
```
```bash
# 3. On the VM
ssh ci@ci-prod-01
bash /opt/ci-scientists/DOCS/vm-migration/artifacts/scripts/deploy.sh
```

`deploy.sh` pulls, backs up, builds, runs the init chain explicitly, restarts, and health-checks — refusing to proceed if the backup step fails. It is the Linux replacement for `Promote-StagingToProduction.ps1`; the mapping is in [08](08-powershell-to-linux-port-matrix.md).

**`Promote-StagingToProduction.ps1` itself is now dangerous** — it merges *and rebuilds locally*, which after cutover means rebuilding a stack nobody uses while giving the impression production was updated. Either delete it or gut it down to the merge-and-push half. Do not leave it working-but-wrong.

---

## 4. Pulling production data down to staging

`Clone-ProdToStaging.ps1` reads from the local prod stack and writes to the local staging stack. Production is now remote, so the source changes.

Replacement: [artifacts/scripts/clone-prod-to-local.sh](artifacts/scripts/clone-prod-to-local.sh), run from Git Bash on the laptop. It:

1. SSHes to the VM and runs `pg_dump -Fc` **read-only** against production,
2. streams the dump down,
3. restores it into the local staging stack with the TimescaleDB pre/post-restore sequence,
4. **scrubs delivery-capable data** — this step did not exist before and it now matters, because a mistake in staging can no longer be contained by "it's the same laptop."

The scrub is the important part. After every clone, staging must not be able to contact a client:

```sql
-- run against STAGING after restore
UPDATE users SET email = 'staging+' || id || '@invalid.local' WHERE email NOT LIKE '%@ciscientists.com';
DELETE FROM email_suppression;
UPDATE ai_model_configs SET api_key = NULL;         -- force staging to use its own keys
```

And in the staging `.env`: blank `SMTP_*`, blank any Slack webhook, and keep `ENCRYPTION_KEY` **identical to production's** — otherwise every encrypted column in the restored dump is undecryptable and you will spend an afternoon on it.

> Nulling `ai_model_configs.api_key` rather than carrying prod's keys is deliberate: it stops staging silently burning production LLM budget, which is exactly what the July `document`-profile billing incident looked like.

---

## 5. What the laptop is genuinely good for now

Being explicit, because "staging" undersells it:

- **Fast edit loops.** Keep the bind mounts here (`TEMPLATES`, `skills`, `dist`) so template and skill edits take effect without a rebuild. The VM bakes them into the image (BC-3); the laptop should not. This is the one place the two environments should deliberately differ, and it is worth the divergence.
- **The E2E suite.** `tests/_auto/*.mjs` are standalone node scripts, not Playwright-runner specs. They run here against `:8001` with no VM cost.
- **Migration rehearsal.** Restoring the VM's nightly backup here monthly is the cheapest possible way to keep the RTO number honest.
- **Indication onboarding drafts.** The onboarding playbook's draft → shadow work is exactly what a staging environment is for, and it needs real data — which §4 provides.
- **Live-events development.** The `pharmapulse-ci-live` worktree keeps working. Note that live capture needs a secure context: `localhost` counts, so local development is fine, but reaching the laptop's stack from another machine on the LAN over `http://192.168.x.x:8001` will **not** start a recording.

---

## 6. Resource notes now that prod has left

The `.wslconfig` written at 8 GB but never applied (it needs `wsl --shutdown`) is now much less critical — but apply it anyway, along with `autoMemoryReclaim=gradual`, which was the actual fix for the ~3 GB of WSL page-cache hoarding behind the Claude-desktop RAM-starvation incident.

With only one stack running at a time on this box:

- `celery_worker` at 2.9 GB peak is comfortable.
- One live call's 4.5 GB reservation is comfortable.
- Both at once, plus Ollama, is still ~8.9 GB and still tight against a WSL2 ceiling. **Do not run staging and dev stacks simultaneously** unless you have raised the VM cap and confirmed it applied.

A reasonable configuration now:

```ini
# C:\Users\Admin\.wslconfig
[wsl2]
memory=10GB
processors=8
autoMemoryReclaim=gradual
swap=4GB
```

Then `wsl --shutdown` and restart Docker. 10 GB is more than the current 7.75 and leaves the host enough for VS Code, a browser, and Claude Desktop — the combination that starved the renderer last time.

---

## 7. Checklist — laptop conversion complete

- [ ] Final archival backup taken and stored **off** this laptop
- [ ] Cloudflare tunnel for the laptop deleted in the dashboard; token removed from `.env`
- [ ] `Setup-AutoStart` / `Setup-Watchdog` / `Setup-Backups` scheduled tasks removed
- [ ] `COMPOSE_PROJECT_NAME` changed to `pharmaci_dev`; ports offset; old `pharma_ci_*` volumes retained
- [ ] `Which-Env.ps1` updated to say where production actually is
- [ ] `Promote-StagingToProduction.ps1` gutted or deleted
- [ ] `clone-prod-to-local.sh` tested end to end, including the scrub
- [ ] Staging `.env` has SMTP/Slack disabled and `ai_model_configs.api_key` nulled after clone
- [ ] `.wslconfig` applied (`wsl --shutdown`) and verified with `free -g` inside WSL
- [ ] `../ENVIRONMENTS.md` updated, or a banner added pointing at this document
- [ ] The four untracked `stemline-*` skill packs committed to git — the DR gap closes here or nowhere
