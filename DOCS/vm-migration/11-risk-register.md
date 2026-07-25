# Risk Register & Open Questions

**Date:** 2026-07-24
**Scope:** risks introduced or exposed by the VM migration. Risks inherent to scaling the *software* to 10 indications live in [../scaling-10-indications/03-scaling-bottlenecks.md](../scaling-10-indications/03-scaling-bottlenecks.md) and are not repeated here.

Likelihood and impact are engineering judgement. Where a risk is under-evidenced it says so rather than being dressed up with a number.

---

## Ranked risks

| # | Risk | L | I | Mitigation | Owner |
|---|---|---|---|---|---|
| **R1** | **`main` ships without the 3 security fixes** — 28 commits behind, including auth-on-read-endpoints, path-traversal, and secret-encryption. Deploying `main` as-is puts unauthenticated read endpoints on a public hostname. | **High** | **Critical** | Fast-forward merge + push before provisioning. Verify 401/403 on the public origin after deploy. [09](09-security-hardening.md) §1. | Pre-cutover, blocking |
| **R2** | **Exposed credentials carried to the VM** — `Cloudflare.txt` (account password + tunnel token), two API-key files, all plaintext in the tree, in a directory already implicated in a real exposure. | **High** | **Critical** | Rotate all, delete files, check git history, delete `Publish-ToSharedDrive.ps1`. [09](09-security-hardening.md) §2. | Pre-cutover, blocking |
| **R3** | **Restore fails when it matters** — the current `Restore-Production.ps1` omits the TimescaleDB pre/post-restore sequence, so a restore can *appear* to succeed with inconsistent hypertable metadata. No restore has been rehearsed on Linux. | Med | **Critical** | Rehearse before cutover. Use `restore.sh` with the pre/post hooks and the chunk-count verification. Monthly automated rehearsal. [06](06-data-migration-and-cutover.md) §3b. | Pre-cutover |
| **R4** | **`ENCRYPTION_KEY` mismatch** — restores cleanly, then every stored provider key is undecryptable. Fails late, at the first LLM call, far from the cause. | Med | High | Carry the key verbatim. Decrypt a stored key as an explicit post-restore verification step. [06](06-data-migration-and-cutover.md) §3c. | Cutover |
| **R5** | **No code path to the VM** — `git ls-remote origin` returns one ref, `backup/stash-2026-07-13`. No `main` on the remote. | **High** | High | Push `main` (also fixes R1), or use the git-bundle path. [06](06-data-migration-and-cutover.md) §2. | Pre-cutover, blocking |
| **R6** | **Untracked config is lost in the move** — 4 of 7 `stemline-*` skill packs are untracked. `git clone` will not bring them. Client alert generation degrades silently. | **High** | High | Commit them. Verify `skills/` contents on the VM against the laptop before cutover. | Pre-cutover |
| **R7** | **Init-chain hang causes a deploy outage** — 112 scripts, ~10 min, with `depends_on: service_completed_successfully` on five services. Has already caused a production blip. | Med | High | `deploy.sh` runs init explicitly then starts with `--no-deps`. Real fix is BC-7. [04](04-host-provisioning-runbook.md) §9. | Cutover, then BC-7 |
| **R8** | **CRLF/exec-bit breakage** — `core.autocrlf=true`, no `.gitattributes`, zero tracked exec bits. Any non-git file transfer produces `bad interpreter: ^M`. | Med | Med | Add `.gitattributes`, renormalize, deliver code via git only. [01](01-linux-compatibility-audit.md) §5. | Pre-cutover |
| **R9** | **Adding crawl VMs buys nothing** — pacing is a global Redis counter keyed by scope string. N VMs share one 12-req/60 s budget. | **High** at Stage C | High | BC-1: `pacing:rate:{scope}:{EGRESS_ID}`. ~2 h. Do it before buying crawl VMs. [02](02-target-topology.md). | Before Stage C |
| **R10** | **Live capture breaks after a topology split** — `api` and both live workers share `live_media` **by filesystem**. Splitting them across VMs breaks capture with no clear error. | Med at Stage B+ | High | Keep co-located until BC-2 ships. [02](02-target-topology.md). | Before splitting |
| **R11** | **MinIO growth is unmeasured** — object-store size is recorded nowhere. The 150 GB disk allocation in [03](03-vm-sizing-and-cost.md) is an estimate, and 83% of articles are retained `filtered_out` rejects with full raw bodies. | Med | Med | **Measure now**: `docker exec pharma_ci-minio-1 du -sh /data`. Then set a lifecycle policy. | Pre-sizing |
| **R12** | **Disk-fill outage** — three separate incidents on record (scanner temp, build cache, WSL crash dumps). | Med | High | `daemon.json` log + builder caps, weekly prune timer, disk alert at 85%, 180 GB headroom. | Provisioning |
| **R13** | **Single VM is a single point of failure** — no HA, no replica, no failover. RTO is "provision + restore." | Med | Med–High | Accepted at Stage A; it is still a large improvement over a laptop. Proposed RTO 4 h with rehearsed restores. Stage D adds a replica. | Accepted |
| **R14** | **Ungoverned LLM spend on an unattended box** — `llm_usage` has 0 rows in 30 days; the Opus `.docx` lane is ~82% of projected spend; a prior incident billed Opus unattended with no audit row. | Med | Med–High | Wire `record_llm_usage` everywhere; hard monthly cap; provider-side budget alerts. | Before unsupervised running |
| **R15** | **Tunnel is a single dependency** — if `cloudflared` or the Cloudflare edge is down, the product is unreachable even though it is running. | Low | High | Two `cloudflared` replicas at Stage C. Keep an SSH-tunnel access path documented for admins. | Stage C |
| **R16** | **Rollback window expires quietly** — the laptop stays authoritative-capable for ~24–48 h; after that reverting loses real work, but nothing marks the transition. | Med | Med | Put an explicit expiry date in the cutover comms. After it, forward-fix only. [06](06-data-migration-and-cutover.md) §7. | Cutover |
| **R17** | **ARM VM breaks the image build** — `scrapling`'s browser and the pinned CPU torch wheel are validated on `linux/amd64` only. | Low (if you follow the plan) | High | Specify x86-64. If ARM is wanted for price, budget a day to validate first. [01](01-linux-compatibility-audit.md) §2. | Procurement |
| **R18** | **Silent ingestion failure** — `/health` returns 200 through every historical ingestion outage. A liveness monitor reports green while nothing is being ingested. | **High** | Med | Daily freshness query on `articles` and `article_feeds`. [10](10-observability-and-runbooks.md) §1. | Provisioning |
| **R19** | **Two `celery_beat` instances** — trivially easy to cause during a topology change; doubles every periodic task, doubling crawl load and duplicating alerts. | Med at Stage B+ | High | BC-6: a deploy-time assertion that exactly one beat runs fleet-wide. | Before Stage B |
| **R20** | **Tenancy plane activated untested** — `tenants` has 0 rows; `scope_gateway.py` is unit-proven but never run hot. Multi-client isolation that has never executed is not isolation. | Low now, High if multi-client | **Critical** if it fails | Activate behind a flag, on staging, with real data, before any second client. | Before client #2 |
| **R21** | **Redis is unauthenticated** — no password, currently safe only because it is `127.0.0.1`-bound. It is broker + pacing store + live lock manager. | Low at Stage A, **High** at Stage B | **Critical** | BC-4 before any network exposure. Never bind Redis to a routable address without AUTH. | Before Stage B |
| **R22** | **Backup destination inherits the exposure pattern** — OneDrive was a synced shared-by-default location, which is how the July incident happened. | Med | High | Dedicated encrypted bucket, write-only credentials, object lock. Never a sync client. [09](09-security-hardening.md) §6. | Provisioning |

---

## Open questions

Questions this plan cannot answer from the code and the sibling studies. Each changes a decision.

### Q1 — What uptime do you actually owe?
**Why it matters:** it is the difference between Stage A (single VM, ~4 h RTO, accepted SPOF) and a genuine HA design with a Postgres replica, a second tunnel, and automated failover. Those are different projects with different budgets.
**Default if unanswered:** best-effort, 4 h RTO, single VM. Materially better than a laptop, honestly short of a contractual SLA.

### Q2 — How big is MinIO today?
**Why it matters:** the largest single unknown in the disk budget and the migration window. If it is 30 GB the mirror takes an hour; if it is 300 GB it is an overnight job and 500 GB of VM disk is wrong.
**How to answer:** `docker exec pharma_ci-minio-1 du -sh /data`. Two minutes. **Do this before ordering hardware.**

### Q3 — 10–15 indications at what depth?
**Why it matters:** the capacity study's ceiling is 5–6 *BC-density* indications. Reaching 10–15 requires most to onboard thin. Ten hot indications is a different machine — and a different Google-News pacing problem — from three hot plus twelve thin.
**Default if unanswered:** the study's tiered baseline (≈3 hot + 7 thin), which is what [03](03-vm-sizing-and-cost.md) sizes against.

### Q4 — One client or many?
**Why it matters:** multi-client turns the dormant tenancy plane (R20) from a nice-to-have into a correctness requirement, and it is the main honest justification for reaching 15–20 VMs.
**Default if unanswered:** single client (Stemline), tenancy stays dormant.

### Q5 — Cloud or bare metal?
**Why it matters:** ~2× the RAM per dollar on bare metal for a workload that is RAM- and disk-hungry with low traffic; cloud wins on elasticity at Stage C/D. Both run the same compose stack, so it is reversible — but the backup design differs (no hypervisor snapshots on bare metal).
**Default if unanswered:** cloud VM at Stage A for the operational safety net; revisit at Stage B.

### Q6 — Who operates this?
**Why it matters:** an unattended production server needs someone who receives the alerts and knows the runbooks. The plan assumes one part-time operator. If that is not true, [10](10-observability-and-runbooks.md)'s alert catalogue needs pruning to what will actually be actioned — an alert nobody reads is worse than no alert.
**Default if unanswered:** one operator, email alerts, business-hours response, 🔴 alerts to a phone.

### Q7 — Retention policy for `filtered_out` articles?
**Why it matters:** 83% of articles are rejects retained in full, with no policy. It is the difference between ~5.5 GB and ~30–35 GB of database at 10 indications, and it drives MinIO growth too. It is also a product decision — those rejects are the training data for any future precision work.
**Default if unanswered:** keep them; size disk for the naive case; add a `source_crawl_runs` retention policy regardless, since that one has no product value.

---

## What this plan deliberately does not cover

Stated so their absence is a decision rather than a gap:

- **HA Postgres failover.** Stage D adds a streaming replica; it does not design automated failover, split-brain protection, or a promotion runbook. That is its own project.
- **Multi-region.** Cloudflare terminates globally; the origin does not need to.
- **Kubernetes.** See [02](02-target-topology.md) — compose + systemd matches the team size.
- **Autoscaling.** Crawl load is scheduler-driven and predictable. LLM cost is the variable, and machines do not help it.
- **A CI/CD pipeline.** `deploy.sh` is a deploy script, not a pipeline. GitHub Actions building and pushing images to a registry would be a real improvement at Stage B+ and is not designed here.
- **Load testing.** No numbers exist for what one `ci-app` VM sustains in concurrent users. Nobody has measured it, so nobody should quote it.
- **The software-scaling work itself.** Indication packs, the shadow lifecycle, the generalized scope-rule engine — all in [../scaling-10-indications/04-target-architecture.md](../scaling-10-indications/04-target-architecture.md). **This migration does not depend on any of it, and none of it depends on this migration.** They can proceed in parallel, which is the main reason to do the migration first: it removes the hardware constraint that is currently the #1 blocker on that work.
