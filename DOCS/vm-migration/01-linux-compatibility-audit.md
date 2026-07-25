# Linux Compatibility Audit

**Date:** 2026-07-24
**Method:** Static audit of the working tree at `ce1fd8e` (branch `feat/onclive-kol-capture`). Every claim below cites a file, and where a claim is a judgement rather than a fact it says so. Nothing here was verified by actually booting an Ubuntu VM — that is Phase 1 of [12-phased-execution-plan.md](12-phased-execution-plan.md), and this document is what that phase is testing.

---

## Verdict

**The platform is Linux-native today.** It is not "portable to Linux" — it already *is* Linux software that happens to be launched from Windows.

The decisive fact: `pharma_ci/docker-compose.yml` defines eleven services, and **all eleven are Linux containers**. Nine build from `pharma_ci/Dockerfile`, whose first line is `FROM python:3.11-slim` — Debian 12 (bookworm). The other two are `timescale/timescaledb-ha:pg16`, `redis:7-alpine`, `minio/minio`, `freshrss/freshrss`, and `ollama/ollama` — all Linux images. On this laptop today, none of that runs on Windows. It runs inside the WSL2 Linux VM that Docker Desktop provisions and manages.

Migrating to Ubuntu Server therefore **subtracts** a component (Docker Desktop + WSL2 + the Windows/Linux filesystem bridge) rather than adding one. Every documented infrastructure incident in this project's memory — the WSL2 VM ceiling, the 42 GB private-commit leak, the vhdx attach block, the Docker Desktop registry key disappearing, the missing `docker.exe` — is an artifact of that removed component, not of the application.

| Layer | Verdict | Work required |
|---|---|---|
| Backend application code (`pharma_ci/app`, `workers`, `crawler`, `storage`) | ✅ **Fully compatible** | **None.** |
| Container images (`pharma_ci/Dockerfile`) | ✅ **Fully compatible** | None; builds *faster* on native Linux. |
| Database / Redis / MinIO / Ollama / FreshRSS | ✅ **Fully compatible** | None. |
| Frontend build (Vite/React → `dist/`) | ✅ Compatible | Node 22+ on the VM, or bake into image. Recommended: bake. |
| Electron desktop wrapper | ⚠️ **Not applicable on a server** | Excluded from the server image. Windows-only target; irrelevant to the VM. |
| Host orchestration (15 PowerShell scripts) | ❌ **Must be rewritten** | ~1–2 days. Replacements in [artifacts/](artifacts/). |
| Cloudflare tunnel integration | ⚠️ Re-implement | `cloudflared` Linux package + systemd. *Easier* than Windows. |
| Scheduling (Task Scheduler) | ⚠️ Re-implement | systemd timers. |
| Backup destination (OneDrive) | ❌ Must change | No OneDrive on Linux. Replace with object storage or a backup-repo VM. |
| Line endings / exec bits | ⚠️ **Latent hazard** | Real, cheap to fix. See §5. |

---

## 1. Application code — the evidence

A grep across `pharma_ci/` for every common Windows-coupling pattern (`C:\`, `C:/`, `os.name`, `platform.system`, `win32`, `\\wsl`, `host.docker.internal`, case-insensitive) returned **no live coupling**. The complete set of matches breaks down as:

| Match class | Count | Example | Is it a problem? |
|---|---|---|---|
| Browser User-Agent string literals containing `Windows NT 10.0` | 6 | `crawler/pacing.py:102-113`, `workers/regulatory_tasks.py:39`, `workers/registries/ictrp.py:43`, `workers/registries/ctis.py:35` | **No.** These are outbound HTTP headers impersonating a desktop browser. They are supposed to say Windows regardless of what the server runs on. Changing them would *reduce* crawl success. |
| The substring `window` inside `catalyst_windows`, `gemini_windows`, `live_gemini_window_s`, `_merge_windows` | ~45 | `app/catalyst_windows.py`, `workers/live_tasks.py` | **No.** Time windows, not Microsoft Windows. False positives of the grep. |
| `host.docker.internal` | 1, **in a comment** | `app/config.py:94` — *"Was host.docker.internal for a host-run Ollama; now points at the container"* | **No.** It documents a coupling that was already removed. The live value is the container DNS name `ollama`. |
| Prose in `RUN.md` telling the reader to install Docker Desktop for Windows | 1 | `pharma_ci/RUN.md:9` | Documentation only. Superseded by [04-host-provisioning-runbook.md](04-host-provisioning-runbook.md). |

**Zero** drive letters, **zero** `os.path` Windows branches, **zero** `platform.system()` checks, **zero** `\\`-separated path literals in application code.

### Paths are container-absolute, not host-relative

Every host-provided directory is read through an env-overridable container-absolute constant, which is exactly the shape that ports cleanly:

- `app/alert_templates.py:23-24` — `ALERT_TEMPLATES_DIR`, default `/app/templates`
- `app/skills_runtime.py:44` — `SKILLS_DIR`, default `/app/skills`
- `app/background_intel.py:23` — default `/app/docs`
- `app/config.py:118` — `live_media_dir`, default `/app/live_media`

The host side of those mounts (`../TEMPLATES`, `../skills`, `../DOCS/files`, `../dist`) is supplied by compose. On Linux the host directory names are **case-sensitive**, so `TEMPLATES` must be spelled exactly that way on disk. Git preserves the case, so a `git clone` gets this right automatically; a manual copy or a rename does not. Called out again in §5.

### Things that are *more* correct on Linux

- **`init: true`** on `api`, `celery_worker`, and both live workers (`docker-compose.yml:189, 230, 279, 312`) reaps orphaned Chromium subprocesses. This is a Linux PID-1 concern and behaves identically, but with one fewer virtualization layer between the reaper and the process table.
- **`shm_size: "1gb"`** exists because Docker's default 64 MB `/dev/shm` crashes the stealth browser. Native Linux honours this directly rather than through the WSL2 VM's own memory accounting.
- **`ulimits: {core: 0}`** — the documented 80 GB disk-fill guard. Native on Linux; on WSL2 it was being enforced inside a VM whose own disk accounting was the actual incident source.
- **`mem_limit`** on the two live workers becomes a real cgroup v2 limit against real host RAM, not a limit inside a VM that itself has a hard 7.75 GiB ceiling. The sibling study's central finding — that the box is RAM-negative *because of the VM ceiling*, not because of the workload — largely dissolves on a native host with adequate RAM.

---

## 2. Container images

`pharma_ci/Dockerfile` is a 188-line, carefully layer-ordered Debian build. Everything it installs is Linux-native and available on `linux/amd64`:

| Component | Line | Linux note |
|---|---|---|
| `build-essential`, `libpq-dev`, `libxml2-dev`, `libxslt1-dev`, `libssl-dev` | 10-17 | apt, Debian bookworm. Native. |
| `scrapling install` — stealth browser + OS deps + fingerprints (~1 GB layer) | 58-61 | Downloads a **Linux** Chromium. On Windows this is already being downloaded as a Linux binary into a Linux container. |
| `torch==2.4.1` CPU-only from the PyTorch CPU index | 115-116 | `linux/amd64` wheel. Native. |
| `tesseract-ocr`, `ffmpeg` | 135-138 | apt. Native. `TESSDATA_PREFIX` is already set to Debian's bookworm layout. |
| `libreoffice-writer`, `fonts-liberation` | 157-159 | apt. Native. This is the `.docx → .pdf` renderer for client alerts. |
| Node 22 binary + npm copied from `node:22-slim`, then `@anthropic-ai/claude-code@2.1.207` | 175-181 | Linux binaries copied between Linux images. Native. |
| `cryptography==49.0.0`, `psycopg2-binary`, `pgvector` | 23-30, 107-108 | manylinux cp311 wheels. Native, no Rust build. |

**Nothing in this Dockerfile has a Windows-only dependency.** The build will be materially *faster* on a native Linux VM: the ~1 GB browser layer and the ~190 MB torch wheel currently write through the WSL2 filesystem bridge.

**One caveat, flagged not resolved:** if the VM you buy is ARM (AWS Graviton, Ampere, Azure Dpsv5, Hetzner CAX), several of these layers change. `scrapling`'s browser and the PyTorch CPU wheel both need `linux/arm64` variants, and the pinned `torch==2.4.1 --index-url .../whl/cpu` line resolves differently. **This plan assumes `linux/amd64` throughout.** If you want ARM for the price, that is a separate validation exercise — budget a day to prove the image builds and the stealth fetcher works before committing.

---

## 3. Frontend

`package.json` builds a Vite/React 19 SPA. `npm run build` → `dist/`, which compose mounts read-only into the API container at `/app/web` (`docker-compose.yml:207`), and the API serves it from `STATIC_DIR`. One origin, no CORS, no separate frontend deploy. This works identically on Linux; `vite`, `esbuild`, and `tailwindcss` all ship Linux binaries.

Two adjustments:

1. **`dist/` is gitignored** (`.gitignore:3`). It does not travel with the code. Either install Node 22+ on the VM and build there, or — recommended — bake the SPA into the image with a multi-stage build so the running container is self-contained and the `WEB_DIST` bind mount disappears. This also removes the "live-mounted dist" gotcha the project has already been bitten by. See [artifacts/compose/Dockerfile.web-baked](artifacts/compose/Dockerfile.web-baked).
2. **Electron is not part of the server.** `package.json` declares `"main": "electron-main.cjs"` and a `build:windows` script targeting NSIS. That is a Windows desktop distribution channel, entirely separate from the hosted product. It does not belong on the VM and needs no Linux port. If a Linux desktop build is ever wanted, `electron-builder` supports AppImage/deb — but nothing in this plan depends on it.

**Node version note:** this laptop has Node v26.3.0; the Dockerfile pins Node 22 inside the image with `engine-strict true`. Pin the VM's Node to 22 LTS to match the image, so a locally-built `dist/` and an image-built `dist/` cannot diverge.

---

## 4. Browser-side requirements (CI Scientists Live)

`src/live/capture/recorder.ts` uses `MediaRecorder` over a tab-audio stream. `MediaRecorder` and `getUserMedia` are only available in a **secure context** — HTTPS, or `localhost`.

This is not a Linux issue, but it is a cutover issue, and it constrains the networking design:

- Today it works because the Cloudflare tunnel terminates TLS and the browser sees `https://`.
- On the VM the same holds **as long as users always reach the app through the Cloudflare hostname.** If anyone reaches it over plain `http://<vm-ip>:8000`, live capture silently fails to start — no error the user will understand.
- **Therefore: never expose port 8000 on a public interface.** Bind it to loopback or the private network only, and let Cloudflare be the sole ingress. This is already how the compose file is written (`127.0.0.1:${API_PORT:-8000}:8000`) and [05-cloudflare-and-networking.md](05-cloudflare-and-networking.md) keeps it that way.

---

## 5. The two latent hazards — line endings and exec bits

These are the only findings in this audit that will actually bite you, and both are cheap to fix.

### 5a. CRLF line endings

`git config core.autocrlf` returns **`true`** on this machine, and the repo has **no `.gitattributes`**. Git therefore stores LF in the object database and checks out CRLF in this Windows working tree. Verified:

```
$ file ci/phase0_clean_bringup.sh
ci/phase0_clean_bringup.sh: Bourne-Again shell script, ... with CRLF line terminators
```

**Consequences depend entirely on how code reaches the VM:**

| Delivery path | Outcome |
|---|---|
| `git clone` / `git pull` **on the Linux VM** | ✅ **Safe.** Git checks out LF because the objects are LF and Linux git defaults to `autocrlf=input`/`false`. |
| `rsync`, `scp`, zip, OneDrive, or a USB copy **from this Windows working tree** | ❌ **Broken.** Every `.sh` arrives with CRLF and fails as `bad interpreter: /bin/bash^M`. Python files mostly survive (Python tolerates CRLF), but any file with a shebang that gets executed will not. |

**Fix (do this regardless of delivery path):** add a `.gitattributes` at the repo root pinning LF for shell scripts and Dockerfiles. It costs nothing and permanently removes the class:

```gitattributes
* text=auto eol=lf
*.ps1 text eol=crlf
*.bat text eol=crlf
*.png binary
*.jpg binary
*.xlsx binary
*.docx binary
*.zip binary
```

Then re-normalize once: `git add --renormalize . && git commit -m "chore: normalize line endings to LF"`. The `.ps1`/`.bat` carve-out keeps the Windows staging scripts working on the laptop.

### 5b. Executable bits are not tracked

`git ls-files -s | awk '$1=="100755"'` returns **zero files**. Nothing in this repository has the executable bit recorded, because Windows filesystems do not carry one. On Linux, every `.sh` in `ci/` and `tests/_auto/live_ext/` will land as mode `644` and refuse to run as `./script.sh`.

**Two fixes, use both:**
1. Invoke via the interpreter — `bash ci/phase0_clean_bringup.sh` — which sidesteps the bit entirely. All scripts in [artifacts/scripts/](artifacts/scripts/) are written to be invoked this way.
2. Record the bit in git for scripts that should be directly executable: `git update-index --chmod=+x <path>`. Do this *from the Linux side* after the first clone, or from Git Bash here.

---

## 6. What genuinely must be rewritten

Everything below is host orchestration. None of it is product code, and none of it is hard — but none of it ports automatically.

| Windows dependency | Where | Linux replacement |
|---|---|---|
| 15 PowerShell scripts | repo root `*.ps1` | Bash + systemd. Full matrix in [08](08-powershell-to-linux-port-matrix.md). |
| Docker Desktop + WSL2 | host | Docker Engine (`docker-ce`) + `docker compose` v2 plugin, installed from Docker's apt repo. No Desktop, no VM. |
| `winget install Cloudflare.cloudflared` | `Start-Public-Server.ps1:37` | Cloudflare's apt repo → `cloudflared` package → `systemctl enable cloudflared`. |
| `cloudflared service install <token>` (Windows service) | `PUBLIC_ACCESS.md:121` | Same command works on Linux and installs a systemd unit. Or use the config-file form in [artifacts/cloudflared/config.yml](artifacts/cloudflared/config.yml). |
| Windows Task Scheduler (`Setup-AutoStart.ps1`, `Setup-Backups.ps1`, `Setup-Watchdog.ps1`) | repo root | systemd timers. Units in [artifacts/systemd/](artifacts/systemd/). |
| OneDrive as backup destination | `Backup-Production.ps1` | S3-compatible object storage (Backblaze B2 / Cloudflare R2 / a second MinIO) via `rclone` or `pgbackrest`. See [artifacts/backup/](artifacts/backup/). |
| `Invoke-WebRequest` health polling | `Start-Public-Server.ps1:111` | `curl -fsS`. |
| `Get-Process cloudflared \| Stop-Process` | several | `systemctl stop cloudflared`. |
| Desktop shortcut / one-click launcher | `Start-Production.ps1` | Not applicable. The stack is `restart: unless-stopped` under a systemd-managed Docker; it comes back on boot with no operator action. |
| Electron NSIS packaging | `package.json` | Out of scope for the server. |

---

## 7. Two behaviours that change on Linux — plan for them

Not incompatibilities, but real differences that will surprise you if unanticipated.

**Filesystem case-sensitivity.** Windows resolves `./skills` and `./Skills` to the same directory; ext4 does not. The compose bind mounts reference `../TEMPLATES` (uppercase) and `../skills` (lowercase), and both must exist with exactly that case on the VM. `git clone` gets this right. A manual copy, an unzip on a case-insensitive intermediate, or a rename does not. If `../TEMPLATES` resolves to nothing, Docker **silently creates an empty directory** rather than erroring — and alert generation then falls back to no templates. Verify with `ls -d TEMPLATES skills DOCS/files` after clone, before first `up`.

**File ownership on bind mounts.** Containers run as root by default here, so writes to `live_media` (a named volume) are unaffected. But the three read-only bind mounts (`TEMPLATES`, `skills`, `DOCS/files`) must be readable by the container UID. If you clone the repo as a non-root user and the mounts are mode `700`, the container reads nothing. Keep the repo at `0755` directories / `0644` files, which is the default for `git clone`.

---

## 8. Summary — what "compatible enough" means concretely

| Question | Answer |
|---|---|
| Will the backend run on Ubuntu without code changes? | **Yes.** Verified: no Windows coupling in `pharma_ci/`. |
| Will it run *better*? | **Yes**, materially. Removes the WSL2 VM ceiling that the sibling capacity study identifies as the platform's current #1 blocker, and removes the entire class of Docker Desktop failures this project has already hit four times. |
| Will the frontend build on Ubuntu? | Yes. Node 22 LTS. Recommend baking `dist/` into the image. |
| Will CI Scientists Live work? | Yes, provided all access is via HTTPS through Cloudflare (secure-context requirement for `MediaRecorder`). Do not expose port 8000 publicly. |
| What breaks if I just copy the folder over? | Shell scripts (CRLF + no exec bit), and possibly the bind mounts (case). Use `git clone` on the VM, not a file copy. |
| What has to be rewritten? | The 15 PowerShell scripts, Task Scheduler jobs, and the OneDrive backup target. ~1–2 days, replacements provided. |
| Recommended Ubuntu release | **24.04 LTS (Noble)** — supported to 2029, current Docker apt repo, cgroup v2 by default, and `cloudflared` publishes a noble package. 22.04 works too; 24.04 is the better 5-year bet. |
