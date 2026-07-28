# Security Hardening

**Date:** 2026-07-24
**Context:** moving from a laptop behind a quick tunnel to a permanently internet-reachable production server. The exposure profile changes: the box is now always on, always addressable, and holds the only copy of client data.

Four items in §1 and §2 **must close before cutover.** Everything else is the standing baseline.

---

## 1. ⛔ BLOCKER — `main` does not contain the security fixes

This is the most important finding in this document, and it is a deployment-sequencing problem, not a code problem.

```
$ git log --oneline main..HEAD | wc -l
28
$ git log --oneline main..HEAD | head -3
ce1fd8e fix(security): require auth on feed-config, filter, view and trial-change reads
a40ef42 fix(security): block path traversal in SPA catch-all + stop baking env backups
0a308ac fix(security): require auth on public read endpoints + encrypt source-config secrets
```

`main` is **28 commits behind** `feat/onclive-kol-capture`, and those 28 include all three security commits plus the entire live-transcript fix series. The fixes are written, tested, and sitting on a feature branch.

**If the VM is provisioned from `main` as it stands today, you will deploy an internet-facing production system that:**

| Missing fix | Consequence on a public hostname |
|---|---|
| `0a308ac` — auth on public read endpoints | `GET /sources`, `/ai-settings`, `/article_alerts`, `/config_templates`, `/source_allowlist`, `/transcription_settings` answer **200 with no authentication**. Anyone with the URL reads your source roster and AI configuration. This was confirmed live on the current tunnel. |
| `0a308ac` — encrypt source-config secrets | Source-config credentials stored in plaintext in the DB. |
| `a40ef42` — SPA catch-all path traversal | A traversal in the static-file handler. On a public origin this is remotely reachable. |
| `a40ef42` — `.dockerignore` for env backups | `.env` backups baked into the image. An image layer is not a secret store. |
| `ce1fd8e` — auth on feed-config/filter/view/trial-change reads | Four more unauthenticated read surfaces. |

**Required action, before provisioning:**

```powershell
cd "C:\Dikshant\Platform\pharmapulse-ci v5"
git checkout main
git merge feat/onclive-kol-capture      # fast-forward: main is a strict ancestor
git push origin main
```

The merge is a fast-forward — `git merge-base --is-ancestor main HEAD` succeeds, so there is nothing to reconcile. Then verify on the VM after deploy:

```bash
# every one of these must be 401/403, never 200
for p in /sources /ai-settings /article_alerts /config_templates /filter_config /feed_views; do
  printf "%-22s %s\n" "$p" "$(curl -s -o /dev/null -w '%{http_code}' https://app.ci-scientists.com/api$p)"
done
```

> Adjust the path prefixes to the real router mounts before running. The principle stands regardless: **no unauthenticated 200s on a public origin.**

---

## 2. ⛔ BLOCKER — plaintext credentials in the working tree

Four files carry live secrets in cleartext in a directory that has already been copied into a shared OneDrive library once, causing a real API-key exposure incident in July.

| File | Contains | Action |
|---|---|---|
| `Cloudflare.txt` | Cloudflare account email, **account password**, live tunnel token | File **deleted 2026-07-28** (copy in the ACL-locked profile). ⚠️ **Password still NOT rotated — this is the top outstanding risk.** Rotate it, enable 2FA, roll the tunnel token. |
| `DOCS/anthropic api key.txt` | Anthropic API key | ✅ **Resolved 2026-07-28.** File deleted. The key in it was **KEY-A, already revoked** — verified live against `/v1/models`, returns `401 authentication_error`. Production runs a **different** key (KEY-B, HTTP 200), which is the one preserved in the profile. The open question in this row is now answered: it was the stale key, not a live one. |
| `DOCS/Deepseek api.txt` | DeepSeek API key | File **deleted 2026-07-28**. Still worth rotating — the key itself is unchanged. |
| `pharma_ci/.env` | Every runtime secret | Correctly gitignored. Never copy it to the VM — recreate it there ([04](04-host-provisioning-runbook.md) §7). |

**Check git history before pushing `main`** — pushing publishes whatever is committed:

```bash
git log --all --oneline -- "Cloudflare.txt" "DOCS/anthropic api key.txt" "DOCS/Deepseek api.txt"
```

If any commit is returned, the secrets are already in history. Rotation is then mandatory regardless of what you do to the files, and if the GitHub repo is or ever becomes public, treat the history as burned.

Add to `.gitignore` now:

```gitignore
Cloudflare.txt
*api key*.txt
*api*.txt
*.pem
*.key
secrets/
```

**And delete `Publish-ToSharedDrive.ps1`.** That script is the mechanism by which the July exposure happened — a folder copy carried a key file into a shared library. It should not exist on any machine.

Memory also records **unrotated Cloudflare credentials sitting in a Teams chat.** Rotating the account password (above) invalidates that copy; do it and confirm.

---

## 3. Secrets management on the VM

### Stage A — file-based, done properly

```bash
chmod 600 /opt/ci-scientists/pharma_ci/.env
chown ci:ci /opt/ci-scientists/pharma_ci/.env
```

`docker compose` reads it as the `ci` user; containers receive values as environment variables. Adequate for one host, provided the file is 600 and the box has no other users.

**Verify secrets are not in the image.** `a40ef42` added a `.dockerignore` — confirm it is doing its job, because `Dockerfile:183` is a bare `COPY . .`:

```bash
docker run --rm --entrypoint sh pharma_ci-api -c 'ls -la /app/.env* /app/*.txt 2>&1'   # expect: no such file
docker history pharma_ci-api --no-trunc | grep -i -m5 'env\|secret\|key'
```

### Stage B+ — SOPS + age (BC-8)

One `.env` per host does not survive twenty hosts, and it has no rotation story at all. **SOPS with `age`** is the lowest-ceremony option that actually works: secrets are encrypted *in git*, decrypted at deploy time, and rotation is one edit plus one commit.

```bash
age-keygen -o /etc/ci/age.key && chmod 600 /etc/ci/age.key
sops --encrypt --age $(grep public /etc/ci/age.key | cut -d: -f2 | tr -d ' ') \
     --input-type dotenv --output-type dotenv .env > secrets/prod.env.enc   # commit this
# deploy time:
sops --decrypt secrets/prod.env.enc > pharma_ci/.env
```

The private key is the only thing that must be distributed out of band, once per host. No server, no Vault cluster, no new failure mode in the deploy path.

### Rotation policy

| Secret | Cadence | Notes |
|---|---|---|
| `AUTH_SECRET_KEY` | Rotate at cutover, then annually | Signs out all sessions. |
| `ADMIN_PASSWORD` | At cutover, then per policy | |
| LLM provider keys | At cutover, then quarterly | The July incident is the argument. |
| `CLOUDFLARE_TUNNEL_TOKEN` | New for the VM; old one deleted | |
| `POSTGRES_PASSWORD` | At cutover **only if** you also restore with it | Changing it independently breaks the restore. |
| **`ENCRYPTION_KEY`** | ⚠️ **Never rotate casually** | It Fernet-encrypts stored provider keys. Rotating without re-encrypting every affected row makes them permanently undecryptable. A rotation needs a migration script; there isn't one. |

---

## 4. Host baseline

Covered operationally in [04](04-host-provisioning-runbook.md); the security rationale:

| Control | Setting | Why |
|---|---|---|
| SSH | Keys only, no root, `AllowUsers ci`, `MaxAuthTries 3` | Password SSH on a public IP is scanned within minutes. |
| Firewall | `ufw` default-deny inbound, only 22 | The tunnel is outbound. Nothing else should ever be open. |
| Service binds | Every port on `127.0.0.1` | Already true in the compose file. Do not "temporarily" change one. |
| fail2ban | `sshd` jail | Cheap. |
| Unattended upgrades | Security only, **no auto-reboot** | Patches without surprise restarts. |
| Docker socket | Never mounted into a container | Container access to `/var/run/docker.sock` is host root. Nothing in this stack needs it. |
| Container users | Root inside containers today | Acceptable given no host-socket access and non-privileged containers. Running as non-root is a real hardening step but touches volume permissions across eight volumes — schedule it, don't rush it. |
| `no-new-privileges` | Add to compose | One line, blocks setuid escalation inside containers. |

Also: **close port 22 entirely** once the tunnel is proven, by putting SSH behind Cloudflare Access ([05](05-cloudflare-and-networking.md) §6). Not on migration day.

---

## 5. Application-layer items

### Auth and RBAC
The platform has bcrypt password hashing, PyJWT sessions, and an RBAC layer. On a public hostname:

- Enforce a real password policy at user creation. `ADMIN_PASSWORD` on a public URL is a single guessable string away from full access.
- `AUTH_TOKEN_TTL_HOURS` — set it deliberately. Long-lived tokens on a public origin are a poor trade for convenience.
- Add the login rate-limit WAF rule ([05](05-cloudflare-and-networking.md) §7). Ten attempts per minute per IP costs nothing and blunts credential stuffing.

### Tenancy is built but never run hot
`scope_gateway.py` / `tenant_indication_grant` are built and unit-proven, with **zero rows in prod**. If the VM will serve more than one client, that plane must be activated and *tested*, not assumed. Multi-client data isolation that has never executed against real data is not isolation.

### LLM cost governance
Not confidentiality, but it belongs on a risk list: the capacity study identifies the Opus `.docx` lane as ~82% of projected LLM spend, ungoverned, and `llm_usage` has **0 rows in 30 days** — the designed cost chokepoint records nothing. Memory records a real incident where the `document` profile was flipped to `anthropic/claude-opus-4-8` and billed unattended with no audit row.

On a server that runs continuously and unattended, an ungoverned spend lane is a real exposure. Wire `record_llm_usage` at every call site and add a hard monthly cap before the VM runs unsupervised.

### PII and compliance
`create_pii_tables.py` and `create_compliance_erasure_log_table.py` exist in the init chain. If any client data is personal data, the erasure path must work on the VM and be tested — a table that exists is not a working erasure process.

---

## 6. Backup security

The current design copies backups to OneDrive — a synced, shared-by-default location. That is the same property that caused the July exposure. The replacement must not inherit it.

| Requirement | Implementation |
|---|---|
| Encrypted at rest | S3 SSE, or `age`-encrypt the dump before upload |
| Encrypted in transit | HTTPS to the object store |
| **Not** in a shared/synced folder | Dedicated bucket, dedicated credentials, no desktop sync client |
| Write-only credentials for the VM | The VM can create objects, not delete them — ransomware/compromise cannot erase your backups |
| Object-lock / versioning | Immutable retention where the provider supports it |
| Restore tested | **Monthly**, automated, alerting on failure |

The write-only-credential point is the one most often skipped and the one that matters most: if the production box is compromised, an attacker with delete rights on the backup bucket removes your only recovery path.

---

## 7. Pre-cutover security checklist

**Blockers:**
- [ ] `main` merged from `feat/onclive-kol-capture` and pushed — **all 3 security commits present in the deployed tree**
- [ ] Cloudflare password rotated, 2FA on, old tunnel deleted, `Cloudflare.txt` gone
- [ ] Anthropic + DeepSeek keys rotated, key files deleted, git history checked
- [ ] `Publish-ToSharedDrive.ps1` deleted from every machine
- [ ] Every unauthenticated-read endpoint verified 401/403 on the public hostname

**Baseline:**
- [ ] SSH keys only, root login off, fail2ban running
- [ ] `ufw` default-deny, only 22 open
- [ ] All service ports confirmed `127.0.0.1`-bound (`ss -tlnp`)
- [ ] `.env` mode 600, owned by `ci`
- [ ] No secrets in the image (`docker run --rm --entrypoint sh <img> -c 'ls /app/.env*'`)
- [ ] `AUTH_SECRET_KEY` and `ADMIN_PASSWORD` rotated; password policy decided
- [ ] `WEB_ORIGINS` locked to `https://app.ci-scientists.com`
- [ ] Cloudflare: Always-HTTPS on, min TLS 1.2, Bot Fight Mode on, login rate-limit rule live
- [ ] Cloudflare Access on every admin hostname you publish
- [ ] Backups encrypted, in a non-shared bucket, with write-only credentials
- [ ] **One restore rehearsed end to end**
- [ ] `no-new-privileges: true` added to compose services
- [ ] Docker socket confirmed not mounted anywhere
