# VM Migration — Ubuntu Linux Production Fleet

**Date:** 2026-07-24
**Status:** Plan. No code has changed as a result of this study.
**Question asked:** *"We want to ship this platform. 10–15 indications, parallel monitoring, probably 15–20 VMs. Turn this laptop into staging and put production on a Linux Ubuntu VM behind Cloudflare. Is the platform compatible enough with a Linux server?"*

---

## The one-line answer

**Yes. The platform is already Linux software.** Every runtime service in `pharma_ci/docker-compose.yml` is a Linux container built on `python:3.11-slim` (Debian 12 bookworm). On Windows today it does not run on Windows at all — it runs inside a WSL2 Linux VM that Docker Desktop manages for you. Moving to an Ubuntu server **removes** a translation layer rather than adding one.

**Zero application-code changes are required to run the backend on Ubuntu.** A code-verified audit of `pharma_ci/` found no Windows path literals, no `os.name`/`platform.system()` branches, no drive letters, and no `host.docker.internal` in live code paths. The only `Windows` string matches in the Python tree are browser User-Agent literals in `crawler/pacing.py` (deliberate, cosmetic) and prose in comments. Full evidence: [01-linux-compatibility-audit.md](01-linux-compatibility-audit.md).

**What is Windows-bound is the operator layer, not the product:** 15 PowerShell scripts, Docker Desktop/WSL2, `winget`-installed `cloudflared` running as a Windows service, Windows Task Scheduler for autostart/backup/watchdog, and OneDrive as the backup destination. All 15 have a direct Linux equivalent; the port matrix with a runnable replacement for each is [08-powershell-to-linux-port-matrix.md](08-powershell-to-linux-port-matrix.md), and the replacements themselves are in [artifacts/](artifacts/).

---

> ## ⚠️ Superseded in part — read [13-single-vm-15-20-indications.md](13-single-vm-15-20-indications.md) first
>
> After this set was written, the decision was made to run **15–20 indications on a single VM**, with no fleet. A seven-dimension, code-verified investigation (42 load-bearing claims adversarially tested, **30 refuted or narrowed**) concluded that **this works** — all seven dimensions returned `FITS_WITH_CODE_CHANGES`, and no hard single-box ceiling was found.
>
> Four findings below were **corrected** by that work and should not be relied on as written:
> - **The binding constraint is not pacing — it is one Celery prefork pool of 4 slots with `time.sleep()` inside it** (`docker-compose.yml:226`). A 32-core box would run exactly 4 slots. Every purchased core idles until that is split.
> - The Google News pacing "physical ceiling" is narrower than the prior study claims. The cap *leaks* (the delete-after-cooldown is a permissive bug), the ~6.3-indication figure assumes every indication is hot, and 20 tiered indications need ~480 google req/h against ~800 available. **The scope that binds first is `publisher`, not `google`** — `dispatch_rss_sources` is missing a due-check its sibling has.
> - The listing/scrapy lane — which drives 75–90% of compute demand — produces **0.06% of article yield**; only 63 of 912 scrapy sources have ever produced a processed article. Discovery actually runs on FreshRSS and Google News.
> - **MinIO is ~7× smaller than [03](03-vm-sizing-and-cost.md) estimates** — `upload_raw_html`/`upload_pdf`/`upload_screenshot` have zero callers, so the fetched corpus is Postgres-resident and rides inside every `pg_dump`.
>
> **[13](13-single-vm-15-20-indications.md) supersedes §"The honest answer on 15–20 VMs" below, [02](02-target-topology.md)'s Stage B/C/D fleet, and [03](03-vm-sizing-and-cost.md)'s Stage A sizing.** Docs 01 and 04–12 are unaffected and still apply.

## The honest answer on "15–20 VMs" *(superseded — see the box above)*

You do not need 15–20 VMs to run 10–15 indications, and **the platform as built today cannot use them.** Both halves of that sentence matter.

**Why you don't need them.** The sibling capacity study ([../scaling-10-indications/06-capacity-and-cost-plan.md](../scaling-10-indications/06-capacity-and-cost-plan.md)) models 10 indications at tiered depth as a ~5.5 GB database, ~265k articles/year, and a peak simultaneous RAM working set in the ~19 GB range. That is **one well-specified VM**, or three or four modest ones for blast-radius isolation. Fifteen to twenty VMs is a *reliability, isolation, and egress-diversity* decision — not a capacity one.

**Why it can't use them today.** Four specific single-box couplings, each verified in code, mean that adding worker VMs buys nothing until they are fixed:

| # | Coupling | Where | Consequence if you add VMs anyway |
|---|---|---|---|
| 1 | Crawl pacing budget is a **global Redis counter keyed by a scope string** — `pacing:rate:google`, capped at 12 requests / 60 s | `pharma_ci/crawler/pacing.py:82-87` | 10 crawler VMs with 10 different egress IPs still share **one** 12-req/60s budget. You pay for 10 machines and get the throughput of one. This is the single most important finding in this study. |
| 2 | `live_media` is a **local Docker volume** shared by filesystem between `api`, `live_worker_interim`, and `live_worker_final` | `docker-compose.yml:204-210, 282-286, 316-320` | Those three services cannot be split across VMs. Live capture breaks silently — the API writes chunks the worker cannot see. |
| 3 | Host **bind mounts** for `../TEMPLATES`, `../skills`, `../DOCS/files`, `${WEB_DIST:-../dist}` | `docker-compose.yml:203-207, 233-235, 282-284, 316-318` | Every VM needs a synchronized copy of 16 MB of skill packs and the built SPA, or alerts render wrong on some workers and not others. |
| 4 | `celery_beat` is a **singleton scheduler** with no leader election | `docker-compose.yml:332-344` | Two beat instances = every periodic task fires twice = doubled crawl load and duplicate alerts. |

All four are fixable, all four are scoped with effort estimates in [02-target-topology.md](02-target-topology.md) §"Blocking changes", and none of them block the **first** migration — which is one VM.

**The recommendation this plan makes:** ship to **one production VM first**, turn this laptop into staging, and grow the fleet in four defined stages as indication count actually forces it. Stage D reaches 15–20 VMs. You get a working, Cloudflare-fronted production system in days, not after a re-architecture.

---

## The four stages

| Stage | Trigger | VMs | What changes | Doc |
|---|---|---|---|---|
| **A — Single prod VM** | Now. Ship it. | **1 prod + this laptop as staging** | Nothing in the app. Host layer ported to systemd. Cloudflare named tunnel. | [04](04-host-provisioning-runbook.md), [06](06-data-migration-and-cutover.md), [07](07-laptop-as-staging.md) |
| **B — Tier split** | DB > 10 GB, or app and workers start contending | **3–5** | Postgres+Redis onto their own VM (needs TLS + auth — neither exists today). MinIO separated. | [02](02-target-topology.md) §Stage B |
| **C — Parallel monitoring** | Indication #6–8, crawl dispatch overruns its tick | **8–12** | **Egress-aware pacing (blocking change #1).** Sharded crawler pool, one egress IP each. Dedicated live pool. | [02](02-target-topology.md) §Stage C |
| **D — Full fleet** | Multi-client isolation, or 15+ indications | **15–20** | Per-client or per-indication-group worker pools, observability VM, backup repo VM, HA Postgres. | [02](02-target-topology.md) §Stage D |

---

## Reading order

Read 01 → 03 to decide *whether and what*. Read 04 → 07 to actually *do it*. Read 08 → 12 to *run it*.

| Doc | Title | One line |
|---|---|---|
| [01-linux-compatibility-audit.md](01-linux-compatibility-audit.md) | Linux Compatibility Audit | Component-by-component verdict with file:line evidence. The "is it compatible" answer in full. |
| [02-target-topology.md](02-target-topology.md) | Target VM Topology | The 4-stage fleet design, VM role catalogue, and the blocking changes each stage requires. |
| [03-vm-sizing-and-cost.md](03-vm-sizing-and-cost.md) | VM Sizing & Cost | Per-role vCPU/RAM/disk, provider-neutral cost bands, and what actually drives each number. |
| [04-host-provisioning-runbook.md](04-host-provisioning-runbook.md) | Ubuntu Host Provisioning | Bare Ubuntu 24.04 LTS → running stack. Every command, in order. |
| [05-cloudflare-and-networking.md](05-cloudflare-and-networking.md) | Cloudflare & Networking | Named tunnel, DNS, Access policies, WAF, egress IPs, and the private inter-VM network. |
| [06-data-migration-and-cutover.md](06-data-migration-and-cutover.md) | Data Migration & Cutover | Moving 428 MB of Postgres + MinIO objects off the laptop, dry run, cutover window, rollback. |
| [07-laptop-as-staging.md](07-laptop-as-staging.md) | Laptop as Staging | Reconfiguring this box after prod leaves, and the prod→staging clone that replaces `Clone-ProdToStaging.ps1`. |
| [08-powershell-to-linux-port-matrix.md](08-powershell-to-linux-port-matrix.md) | PowerShell → Linux Port Matrix | All 15 `.ps1` scripts mapped to their systemd/bash replacement, with what changes semantically. |
| [09-security-hardening.md](09-security-hardening.md) | Security Hardening | The baseline for an internet-exposed box, plus the four **open** security items that must close before cutover. |
| [10-observability-and-runbooks.md](10-observability-and-runbooks.md) | Observability & Runbooks | What to monitor, what alerts fire, and the on-call runbook for each. |
| [11-risk-register.md](11-risk-register.md) | Risk Register & Open Questions | Ranked risks with mitigation and owner, plus what this plan does *not* answer. |
| [12-phased-execution-plan.md](12-phased-execution-plan.md) | Phased Execution Plan | The sequenced task list with go/no-go gates and rollback per phase. |
| **[13-single-vm-15-20-indications.md](13-single-vm-15-20-indications.md)** | **One VM for 15–20 Indications** | **The chosen design.** Verdict, the real binding constraint, the 32 vCPU / 96 GB / 2×1 TB spec, the 10-blocker change register, and the human ceiling. Supersedes the fleet plan. |
| [13a-full-analysis.md](13a-full-analysis.md) | Appendix — Full Analysis | The complete multi-agent output behind doc 13: per-dimension arithmetic, all 42 verification verdicts, the four candidate specs, and the judge panel. |
| **[VM-PROCUREMENT-SPEC.md](VM-PROCUREMENT-SPEC.md)** | **Procurement Spec** | **Hand this to whoever provisions the machine.** Tier A (16/64/512, ships now, 4–8 indications) vs Tier B (32/96/2×1TB, 15–20). Includes the IOPS floor, the host-vs-container software split, and the provisioning checklist. |
| [artifacts/](artifacts/) | Runnable artifacts | Bootstrap script, compose overrides, systemd units, cloudflared config, backup + deploy scripts. |

---

## What must be true before cutover (the short list)

These are the hard gates. Full detail in [12-phased-execution-plan.md](12-phased-execution-plan.md).

1. **Secrets are not in the repo.** ✅ **Done 2026-07-28** — `Cloudflare.txt`, `DOCS/anthropic api key.txt` and `DOCS/Deepseek api.txt` have been removed from the working tree (none was ever committed: `git log --all` shows 0 commits touching them). The only copies live in `C:\Dikshant\Platform\vps\hostinger-ci\secrets\`, outside git and OneDrive, ACL-locked. **Still outstanding: the Cloudflare account password is not rotated** — it grants console access to move DNS for `ci-scientists.com`. The Anthropic key in that file was already revoked (verified 401); production runs a different, live key. See [09-security-hardening.md](09-security-hardening.md) §1.
2. **A code path to the VM exists.** `git ls-remote origin` today returns exactly one ref — `backup/stash-2026-07-13`. There is **no `main` on the remote.** Either push `main`, or use the signed-bundle path in [06-data-migration-and-cutover.md](06-data-migration-and-cutover.md) §2.
3. **`dist/` is gitignored**, so the SPA must be built on the VM (Node 22+) or baked into the image. This plan recommends baking it in — see [artifacts/compose/Dockerfile.web-baked](artifacts/compose/Dockerfile.web-baked).
4. **A restore has been rehearsed**, not just a backup taken. RPO/RTO targets are still an open question in the sibling study; [06](06-data-migration-and-cutover.md) §6 proposes concrete ones.
5. **The init-chain hang is neutralized.** `docker compose up` blocks on a ~10-minute, 112-script init container that other services `depends_on: service_completed_successfully`. This has already caused one production blip. The deploy script in [artifacts/scripts/deploy.sh](artifacts/scripts/deploy.sh) works around it.

---

## Relationship to the other doc sets

- **[../scaling-10-indications/](../scaling-10-indications/)** (July 2026) — answers *"can the software reach 10 indications?"* This set answers *"where does it run?"* They are complements. Where this plan needs a capacity number, it cites that study rather than re-deriving it. Its central hardware finding — the current 16 GB laptop is already RAM-negative at today's load — is the direct justification for migrating at all.
- **[../Platform-Architecture/](../Platform-Architecture/)** (June 2026) — chapter 12 documents the worktree-based deploy/promote flow this plan replaces on the server side. The worktree model survives, on the staging laptop.
- **[../ENVIRONMENTS.md](../ENVIRONMENTS.md)**, **[../PUBLIC_ACCESS.md](../PUBLIC_ACCESS.md)**, **[../BACKUP_RESTORE.md](../BACKUP_RESTORE.md)** — the current Windows-era operator docs. [07](07-laptop-as-staging.md) and [08](08-powershell-to-linux-port-matrix.md) supersede the production half of each; the staging half of `ENVIRONMENTS.md` stays accurate.
