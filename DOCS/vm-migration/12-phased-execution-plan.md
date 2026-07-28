# Phased Execution Plan

**Date:** 2026-07-24
**Goal:** production on `ci-prod-01`, laptop as staging, Cloudflare-fronted, with a fleet path to 15–20 VMs.
**Shape:** each phase has a **gate** — a condition that must hold before the next phase starts — and a **rollback**. No phase leaves the system in a worse state than it found it.

Time estimates are working days for one engineer, and they assume nothing goes wrong. Add 50%.

---

## Phase 0 — Unblock (½ day) ⛔ BLOCKING

Nothing else can start until these four are done. All are on the laptop.

| Task | Detail | Ref |
|---|---|---|
| 0.1 | **Rotate every exposed credential.** Cloudflare account password + 2FA, delete the tunnel, rotate Anthropic + DeepSeek keys. | [09](09-security-hardening.md) §2 |
| 0.2 | ✅ **DONE 2026-07-28.** Secret files deleted from the working tree; patterns are in `.gitignore`; `git log --all` confirms **0 commits** ever touched them, so no history rewrite is needed. Copies live only in the ACL-locked profile at `C:\Dikshant\Platform\vps\hostinger-ci\secrets\`. | [09](09-security-hardening.md) §2 |
| 0.3 | **Delete `Publish-ToSharedDrive.ps1`** from every machine. This is the mechanism behind the July exposure. | [08](08-powershell-to-linux-port-matrix.md) #15 |
| 0.4 | **Merge and push `main`.** `git checkout main && git merge feat/onclive-kol-capture && git push origin main`. Fast-forward — main is a strict ancestor. This is what puts the 3 security fixes into the deployed tree. | [09](09-security-hardening.md) §1 |
| 0.5 | **Commit the 4 untracked `stemline-*` skill packs.** | [11](11-risk-register.md) R6 |
| 0.6 | **Add `.gitattributes`** (`* text=auto eol=lf`, CRLF carve-out for `.ps1`/`.bat`), then `git add --renormalize .`. | [01](01-linux-compatibility-audit.md) §5a |
| 0.7 | **Measure MinIO**: `docker exec pharma_ci-minio-1 du -sh /data`. Record the number. | [11](11-risk-register.md) Q2 |

**Gate:** `git ls-remote --heads origin` shows `main`. No secret files in the tree. MinIO size recorded.
**Rollback:** n/a — nothing has changed on any server.

---

## Phase 1 — Procure & provision (1 day)

| Task | Detail | Ref |
|---|---|---|
| 1.1 | Order the VM: **8 vCPU / 32 GB / 500 GB NVMe / Ubuntu 24.04 LTS / x86-64**. Adjust disk if 0.7 says MinIO is large. | [03](03-vm-sizing-and-cost.md) |
| 1.2 | Baseline OS, `ci` user, SSH hardening, `ufw` default-deny + 22 only. | [04](04-host-provisioning-runbook.md) §1–3 |
| 1.3 | Docker Engine + `daemon.json` (log caps, builder GC, live-restore). | [04](04-host-provisioning-runbook.md) §4 |
| 1.4 | Filesystem layout; data disk at `/var/lib/docker` if separate. | [04](04-host-provisioning-runbook.md) §5 |
| 1.5 | `git clone` the repo. **Verify `ls -d TEMPLATES skills DOCS/files`.** | [04](04-host-provisioning-runbook.md) §6 |
| 1.6 | Create `.env` from the template on the VM. Never copy from Windows. Verify no CRLF. | [04](04-host-provisioning-runbook.md) §7 |
| 1.7 | `docker compose build` (~30–40 min). | [04](04-host-provisioning-runbook.md) §8 |
| 1.8 | Bring the stack up empty — init explicitly, then `--no-deps`. | [04](04-host-provisioning-runbook.md) §9 |

**Gate:** `curl localhost:8000/health` → 200 on an empty database. `docker compose ps` → all Up. **Reboot the VM and confirm everything returns unattended.**
**Rollback:** destroy the VM. Nothing depends on it.

---

## Phase 2 — Cloudflare & operations (½ day)

| Task | Detail | Ref |
|---|---|---|
| 2.1 | Create the named tunnel `ci-prod`, install as a systemd service. **Do not point DNS at it yet** — use a temporary hostname like `vm-test.ci-scientists.com`. | [05](05-cloudflare-and-networking.md) §2 |
| 2.2 | Cloudflare Access policy on the test hostname. | [05](05-cloudflare-and-networking.md) §5 |
| 2.3 | WAF rules: login rate limit, exploit-probe block, Always-HTTPS, min TLS 1.2. | [05](05-cloudflare-and-networking.md) §7 |
| 2.4 | Install systemd units + timers (`ci-scientists`, `ci-backup`, `ci-watchdog`, `ci-docker-prune`, `ci-alert@`). | [04](04-host-provisioning-runbook.md) §11 |
| 2.5 | Configure the backup destination — encrypted bucket, **write-only credentials**. | [09](09-security-hardening.md) §6 |
| 2.6 | **Prove the alert path**: stop a unit, confirm the alert actually arrives. | [10](10-observability-and-runbooks.md) §2 |

**Gate:** the test hostname loads over HTTPS. `nmap` shows only 22. A deliberately failed timer produces a real alert in your inbox.
**Rollback:** delete the tunnel and the DNS record.

---

## Phase 3 — Rehearsal (1 day) ⚠️ Do not skip

**The rehearsal is the plan.** The real cutover should be boring because you have already done it.

| Task | Detail | Ref |
|---|---|---|
| 3.1 | `pg_dump -Fc` from the laptop. Time it. | [06](06-data-migration-and-cutover.md) §3a |
| 3.2 | Transfer + checksum both ends. Time it. | |
| 3.3 | Restore with `timescaledb_pre_restore()` → `pg_restore` → `timescaledb_post_restore()` → `ANALYZE`. Time it. **Read the restore log.** | [06](06-data-migration-and-cutover.md) §3b |
| 3.4 | Verify: row counts match, `timescaledb_information.chunks` is populated, **a stored provider key decrypts**. | [06](06-data-migration-and-cutover.md) §3c |
| 3.5 | Bulk `mc mirror` of MinIO. Time it. | [06](06-data-migration-and-cutover.md) §4 |
| 3.6 | FreshRSS volume restore (or plan the 10-minute re-setup instead). | [06](06-data-migration-and-cutover.md) §5 |
| 3.7 | **Click through the whole product** on restored data via the test hostname. | |
| 3.8 | **Generate one client alert end to end** (`.docx` + `.pdf`) — exercises templates, skills, LibreOffice, Liberation fonts, MinIO in one shot. | |
| 3.9 | **Run one live capture session to finalize** — exercises HTTPS secure context, `live_media`, both live workers, ffmpeg, Gemini. | [05](05-cloudflare-and-networking.md) §4 |
| 3.10 | Run `backup.sh` by hand; then `restore.sh` its output into a scratch DB. | [08](08-powershell-to-linux-port-matrix.md) |
| 3.11 | **Write down every timing.** These are the cutover window. | |

**Gate:** every step above succeeded, and you have a written timing for each. Alert generation and live capture both worked on the VM.
**Rollback:** none needed — production is still the laptop, untouched.

> If 3.8 or 3.9 fails, **stop and fix it before scheduling cutover.** Those two exercise the parts of the stack most likely to have a host-environment dependency (fonts, codecs, secure context), and they are the two the client actually sees.

---

## Phase 4 — Cutover (½ day, ~60–90 min window)

Run the sequence in [06](06-data-migration-and-cutover.md) §6. Summarised:

| Step | Action | Est. |
|---|---|---|
| 4.1 | Announce. Confirm **no live session is running**. | — |
| 4.2 | Laptop: stop `celery_beat`, drain queues via Flower, stop workers. | 5–15 min |
| 4.3 | Final `pg_dump`, transfer, checksum. | 7 min |
| 4.4 | VM: pre_restore → restore → post_restore → ANALYZE → verify. | 10–20 min |
| 4.5 | VM: incremental `mc mirror` (delta only). | 5–15 min |
| 4.6 | VM: full stack up via `deploy.sh`. | 5 min |
| 4.7 | Verification checklist. | 10 min |
| 4.8 | **Repoint `app.ci-scientists.com` to the VM tunnel.** | 3 min |
| 4.9 | Smoke test through the public hostname: login, feed, alert, live. | 10 min |
| 4.10 | Laptop: stop the tunnel. **Leave the stack and data intact.** | — |
| 4.11 | Announce done. State the rollback expiry date explicitly. | — |

**Gate:** clients can log in at `app.ci-scientists.com`, the feed renders, an alert generates, a live session records.
**Rollback:** repoint DNS to the laptop tunnel, restart laptop workers. Valid for ~24–48 h ([11](11-risk-register.md) R16).

---

## Phase 5 — Soak (7 days)

| Day | Check |
|---|---|
| T+1 h | Watch logs for an hour. Confirm beat is firing and **new articles are arriving** — a stack that is up but not ingesting is the failure to look for. |
| T+1 | Nightly backup fired and produced a verified file. |
| T+2 | **Restore the VM's own backup into staging.** Proves the whole loop. |
| T+3 | Ingestion volume matches the laptop's historical daily rate. Compare, do not eyeball. |
| T+5 | Resource baselines recorded ([10](10-observability-and-runbooks.md) §6). |
| T+7 | Watchdog has run ~2,000 times with no false positives. |

**Gate:** 7 days, no unresolved incidents, backups verified, ingestion at historical rate.
**Rollback:** expired. Forward-fix only.

---

## Phase 6 — Convert the laptop (½ day)

Only after Phase 5's gate. Full detail in [07](07-laptop-as-staging.md).

| Task | Detail |
|---|---|
| 6.1 | Final archival backup, stored **off** the laptop. |
| 6.2 | Remove the 3 scheduled tasks; kill and delete the laptop's tunnel. |
| 6.3 | `COMPOSE_PROJECT_NAME=pharmaci_dev`, offset ports. **Keep the old `pharma_ci_*` volumes** as the cold copy. |
| 6.4 | Update `Which-Env.ps1`; gut `Promote-StagingToProduction.ps1`. |
| 6.5 | Test `clone-prod-to-local.sh` end to end, **including the scrub**. |
| 6.6 | Apply `.wslconfig` (`memory=10GB`, `autoMemoryReclaim=gradual`) + `wsl --shutdown`. |
| 6.7 | Update `../ENVIRONMENTS.md`. |

**Gate:** laptop has no public exposure and no scheduled prod tasks. A clone-down + scrub cycle works.
**Rollback:** the archival volumes are still there.

---

## Phase 7 — Debt paydown (2–3 days, within the first month)

Cheap changes that remove the failure modes this migration exposed. Not urgent, not optional.

| Task | Ref | Effort |
|---|---|---|
| 7.1 | **BC-9** — `mem_limit` on every uncapped service, starting with `celery_worker`. | [02](02-target-topology.md) | 30 min |
| 7.2 | **`source_crawl_runs` retention policy** — one SQL statement; it is 33% of the DB. | [10](10-observability-and-runbooks.md) §3.3 | 15 min |
| 7.3 | **BC-7** — split the init chain out of `depends_on` so deploys stop being risky. | [02](02-target-topology.md) | 3 h |
| 7.4 | **BC-3** — bake `TEMPLATES`/`skills`/`docs`/`dist` into the image; keep bind mounts on the staging laptop only. | [02](02-target-topology.md) | 2 h |
| 7.5 | **BC-1** — egress-aware pacing scope, defaulting to current behaviour. Do it now while it is cheap; it is a Stage C prerequisite. | [02](02-target-topology.md) | 2 h |
| 7.6 | **pgBackRest + WAL archiving** — takes RPO from 24 h to minutes. Highest-value reliability change after the migration itself. | [06](06-data-migration-and-cutover.md) §8 | 1 d |
| 7.7 | **Monthly restore rehearsal**, automated + alerting. | [10](10-observability-and-runbooks.md) §3.12 | 3 h |
| 7.8 | **Ingestion freshness alert** — the check that catches the silent failures. | [10](10-observability-and-runbooks.md) §1 | 2 h |
| 7.9 | **Wire `record_llm_usage`** at every call site + a monthly cap. | [09](09-security-hardening.md) §5 | 1 d |
| 7.10 | **Missing GIN index** on `article_ai_analysis.content_indications`. | sibling study | 15 min |

**Recommended order:** 7.1, 7.2, 7.10 (minutes each, immediate value) → 7.8, 7.3 → 7.6, 7.7 → 7.4, 7.5 → 7.9.

---

## Phase 8+ — Fleet growth (triggered, not scheduled)

Do not do these on a calendar. Do them when the trigger fires.

| Phase | Trigger | Work | Prereq |
|---|---|---|---|
| **8 — Stage B** | DB > 10 GB, or app/worker contention | Split Postgres+Redis and MinIO onto their own VMs | **BC-4** (Redis AUTH), **BC-5** (Postgres TLS), **BC-6** (beat singleton), **BC-8** (secrets) |
| **9 — Stage C** | Indication #6–8, or crawl dispatch overruns its tick | Sharded crawler pool with per-shard egress; dedicated live pool | **BC-1** (mandatory), **BC-2** if splitting live |
| **10 — Stage D** | Multi-client, or 15+ indications | Postgres replica, observability VM, backup VM, staging VM, second tunnel | An HA design that does not exist yet |

---

## Summary timeline

```
Day 0     Phase 0  Unblock (rotate, merge main, commit skills, measure MinIO)   ⛔
Day 1     Phase 1  Provision the VM
Day 1.5   Phase 2  Cloudflare + systemd + backups + alerts
Day 2-3   Phase 3  REHEARSAL  ← the phase that decides whether cutover is boring
Day 4     Phase 4  CUTOVER (60-90 min window)
Day 4-11  Phase 5  Soak
Day 12    Phase 6  Convert the laptop to staging
Weeks 3-6 Phase 7  Debt paydown
Later     Phase 8+ Fleet growth, on triggers
```

**~5 working days to a production VM**, plus a week of soak. The single most important line is Phase 3: skip the rehearsal and Phase 4 becomes an outage instead of a maintenance window.
