# VM Procurement Specification — CI Scientists Platform

**Date:** 2026-07-24
**Purpose:** hand this to whoever provisions the machine.
**Basis:** code-verified capacity analysis, [13-single-vm-15-20-indications.md](13-single-vm-15-20-indications.md).

---

## 1. Choose the tier before ordering

Two supported configurations. They differ by what the platform is expected to carry, **not** by preference.

| | **TIER A — Ship now** | **TIER B — Target state** |
|---|---|---|
| Supports | 4–8 indications | 15–20 indications (tiered depth) |
| **vCPU** | **16** | **32** |
| **RAM** | **64 GB** | **96 GB** |
| **Disk** | **512 GB** NVMe | **2 × 1 TB** NVMe, mirrored |
| Public IPv4 | 1 | 5 (1 primary + 4 secondary, same NIC) |
| When | Immediately | Before onboarding indication #9 |

**Recommendation: order Tier A now, but on hardware that can resize to Tier B without replacement.** The platform currently runs a fixed 4-slot worker pool, so a 32-core machine would perform identically to a 16-core one until that ships (~2–3 weeks of engineering). Buying Tier B today means paying for cores that cannot be used yet.

> **Procurement constraint — this one matters:** specify a chassis/instance family where **16 → 32 vCPU and 64 → 96/128 GB is a stop-resize-start**, not a new machine. Free DIMM slots to 256 GB. A fleet has been explicitly ruled out, so growth must be a resize path.

---

## 2. Hardware

### 2.1 CPU — 16 vCPU (Tier A) / 32 vCPU (Tier B), server-class

Server or desktop-class silicon (EPYC, Xeon, Ryzen). **Not a mobile/laptop CPU.**

Measured sustained demand at 20 tiered indications is **16.6 vCPU**, dominated by the crawl lane's headless-Chromium rendering (8.1 vCPU). Tier A's 16 vCPU is sized for today's 4–8 indications; it is deliberately at the floor for the 15–20 target and is expected to be resized.

The current mobile CPU (Intel i5-1235U, 2 performance + 8 efficiency cores) reached **695% CPU saturation** under local model inference — the direct evidence that efficiency-core mobile silicon does not serve this workload.

### 2.2 RAM — 64 GB (Tier A) / 96 GB (Tier B)

| Consumer at 15–20 indications | Cap |
|---|---|
| Crawl workers (headless Chromium) | 14 GB |
| PostgreSQL (`shared_buffers` 8 GB) | 12 GB |
| API (4 uvicorn workers + document rendering) | 4–6 GB |
| Pipeline / enrich / CT.gov workers | 8 GB |
| Live audio processing (2 workers, 4–5 concurrent calls) | 6 GB |
| Ollama embeddings (bge-m3, ~1.5 GB resident) | 4 GB |
| Redis, MinIO, FreshRSS, scheduler, monitoring | 10 GB |
| **Sum of enforced caps** | **~59–75 GB** |
| **Realistic simultaneous peak** | **~27.5 GB** |

Sizing rule: **`sum(memory caps) + host overhead < physical RAM`.** Memory limits then act as *admission control*, so the Linux OOM killer never has to arbitrate and can never select PostgreSQL. Tier A meets this rule with reduced crawl concurrency (~10 slots instead of 16); Tier B meets it at full concurrency with ~19% unallocated.

> The often-quoted "~8.9 GB peak" figure describes the **current laptop at roughly one indication's load**. It is the evidence that the laptop is undersized — not the target-state requirement.

### 2.3 Disk — 512 GB (Tier A) / 2 × 1 TB mirrored (Tier B)

**⚠️ Performance floor is a hard requirement, not a preference:**

| Metric | Minimum |
|---|---|
| Sustained random **read** IOPS | **≥ 20,000** |
| Sustained random **write** IOPS | ≥ 5,000 |
| Sequential throughput | ≥ 500 MB/s |
| Attachment | **Direct-attached / local NVMe** |

**Default cloud "SSD" volumes do not qualify.** AWS gp3 ships at 3,000 IOPS / 125 MB/s — 6× below the read floor. Use a local-NVMe instance family, or explicitly provision IOPS. The floor is set by two current query patterns (an unwindowed vector-similarity scan and 7-day time-partition fan-out); both are scheduled to be fixed, but **buy for the unfixed case**.

24-month storage projection: **~219 GB** — PostgreSQL ~40 GB, Docker images and build cache 30 GB, logs and metrics 30 GB, object storage 20 GB, live media 20 GB, OS and swap 24 GB, models 6 GB, WAL 5 GB, backup staging 44 GB.

**Tier B mirroring (ZFS mirror or mdadm RAID1)** removes single-device failure — the most probable hardware fault, and otherwise the one this design answers with a 1.5–3 hour restore. This is redundancy *within* one machine, not a second machine.

**Partition with LVM**, do not use a single root filesystem:

```
/var/lib/docker  150G     PGDATA  300G     pg_wal   50G
minio             50G     live_media 150G  backup  150G
prometheus        40G     root/logs  60G   unallocated ~50G
```

*(Tier A: scale proportionally within 512 GB.)* Three disk-full outages are on record, one reaching 25 MB free and crashing PostgreSQL. Separate volumes turn a full filesystem into one degraded service instead of a total outage.

### 2.4 Network

- **1 Gbps NIC.** Sustained traffic is ~4 Mbps, peaks ~60 Mbps. **Do not purchase 10 GbE** — bandwidth is not a constraint at any modelled load.
- **Tier B: 5 public IPv4 addresses on the single NIC** (1 primary + 4 secondary, ~$1–2/month each). These are additional IP addresses, **not additional machines.** They exist because crawl throughput against third-party sources is limited per source-IP, and that limit cannot be raised with CPU.
- Static public IPv4 for the primary. Outbound 443 permitted from all addresses. **No inbound ports required** — ingress arrives through an outbound-initiated Cloudflare tunnel.

### 2.5 GPU — none, but confirm one policy question first

**No GPU required for the platform as configured**, verified in code:

- No whisper / faster-whisper / CUDA / nvidia packages exist in the application image. Local speech-to-text is not merely disabled — it is **not installed**.
- PyTorch is pinned to the **CPU-only** wheel index (`Dockerfile:116`), and powers only an optional forecast model that degrades to numpy.
- `docker-compose.yml` declares **no GPU device reservations**. Ollama would not use a GPU even if the host had one.
- Speech-to-text runs on a cloud API (`live_gemini_only = True`); embeddings are a small CPU model with graceful degradation.

**⚠️ Two conditions would change this answer. Confirm both before ordering.**

**(a) Does any client require that call audio never leave your infrastructure?**
`app/config.py:176-180` records that Gemini-only mode removed the previous *"forced-local for congress/embargo"* behaviour. If embargoed or contractually-restricted audio must be transcribed on-premises, local Whisper returns — and that is genuinely GPU-shaped work. **This is a legal/commercial question, not a technical one**, and it is the single reason this section might be wrong.

**(b) Do you intend to run the high-volume enrichment lane locally?**
The code default is local inference — `collation_provider = "ollama"`, `collation_model = "gemma3:4b"` (`app/config.py:99-100`), commented *"News collation is high-volume → defaults to the free local model."* Production only avoids this because a database row overrides it to a cloud API. Running it locally on CPU costs ~3.3 vCPU continuously, 24/7, and is the documented cause of a 695%-CPU saturation incident.

**Recommendation: no GPU, and actively prevent the GPU-dependent paths from activating** — keep `live_gemini_only = True`, and explicitly seed the `collation` profile to a cloud provider so the local default can never silently take over on a fresh install or disaster-recovery restore.

**Economics, for the record:** LLM API spend at 15–20 indications is ~$164/month. A cloud GPU instance adds ~$200–400/month and never pays back. On owned hardware a used professional card is a one-time ~$500–1,000 that could amortise over ~2 years — but it buys driver management, nvidia-container-toolkit, and a new class of upgrade breakage to save $164/month. Revisit only if condition (a) applies.

---

## 3. Software

**Architecture note:** the entire application runs in Docker containers with pinned images. **Do not install application software on the host** — host-level PostgreSQL, Redis, Ollama, Nginx, or Python will at best be unused and at worst conflict (the database deliberately publishes no host port specifically to avoid clashing with a native PostgreSQL on 5432).

### 3.1 Host — install exactly these

| Package | Version | Purpose |
|---|---|---|
| **Ubuntu Server** | **24.04 LTS**, x86-64 | Supported to 2029; cgroup v2 default |
| **Docker Engine** (`docker-ce`) | current stable, from Docker's apt repo | ⚠️ **Docker Engine, not Docker Desktop** |
| **Docker Compose plugin** | v2 | |
| **Git** | distro | Code delivery and deploys |
| **cloudflared** | current, Cloudflare apt repo | Public ingress — the only route in |

Supporting utilities: `curl`, `ufw`, `fail2ban`, `unattended-upgrades`, `postgresql-client-16` (client only), `rsync`, `jq`, `age`, `htop`, `ncdu`.

**Architecture must be x86-64.** ARM is not validated — the stealth-browser package and the pinned CPU ML runtime both resolve differently.

### 3.2 Containers — provided by the application, do not install

| Component | Image / source | Note |
|---|---|---|
| **PostgreSQL** | **`timescale/timescaledb-ha:pg16`** | ⚠️ **Not plain PostgreSQL.** Requires **both** TimescaleDB (time-series hypertables) **and** pgvector (embeddings). A stock PostgreSQL install has neither and the schema will not build. |
| Redis | `redis:7-alpine` | Message broker, rate limiting, locks |
| Object storage | `minio/minio` | Generated documents, live audio |
| Feed aggregator | `freshrss/freshrss` | Primary discovery lane |
| Local embeddings | `ollama/ollama` (bge-m3) | Runs as a container |
| **Application** | built from the repo, **Python 3.11** | ⚠️ **3.11, not 3.12** |
| LibreOffice (headless) | inside the application image | `libreoffice-writer` + **`fonts-liberation`** — the font package is **required**, not optional; without it the branded document layout reflows |
| Tesseract OCR, ffmpeg | inside the application image | Scanned regulatory PDFs; audio windowing |
| Node.js 22 | inside the application image | Frontend build |

**Not used:** Nginx. The API serves the web application from the same origin, and the Cloudflare tunnel connects directly to it. Adding a reverse proxy introduces a component that can fail without providing anything.

---

## 4. Provisioning checklist

- [ ] x86-64, server-class CPU (not mobile)
- [ ] RAM per tier; resize path to 128 GB+ confirmed
- [ ] **Disk IOPS floor confirmed in writing** — ≥20,000 random read, local NVMe
- [ ] Tier B: disks mirrored
- [ ] LVM partitioning as specified, ~50 GB unallocated in the volume group
- [ ] Static public IPv4; Tier B: 4 secondary addresses on the same NIC
- [ ] Outbound 443 permitted; **no inbound ports required except SSH**
- [ ] Ubuntu 24.04 LTS, SSH public-key authentication only
- [ ] Docker Engine + Compose v2 from Docker's official repository
- [ ] Snapshot/backup capability at the hypervisor or storage layer
- [ ] **Recovery-time expectation agreed** — cloud with provider snapshots ≈ 15–30 min; owned hardware on-premises ≈ days

---

## 5. What this machine does not do

Stated so it is a decision rather than a discovery:

- **It is a single point of failure.** One kernel, one database, one failure domain. Off-site backups, filesystem snapshots, and the disk mirror bound the damage; none of them survive loss of the machine itself. **Agree the recovery-time expectation before ordering** — this is the single most consequential line in this document after the IOPS floor.
- **More CPU cannot raise crawl throughput against rate-limited third-party sources.** That is bought with additional IP addresses (§2.4) and with software changes, not with hardware.
- **Tier A does not serve 15–20 indications.** It serves 4–8. Reaching 15–20 requires the Tier B resize *and* roughly 13–18 developer-weeks of platform work, which is tracked separately in [13-single-vm-15-20-indications.md](13-single-vm-15-20-indications.md).
