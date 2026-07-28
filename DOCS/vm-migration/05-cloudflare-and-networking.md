# Cloudflare & Networking

**Date:** 2026-07-24
**Zone:** `CI-SCIENTISTS.COM` (already owned; see the credential-rotation warning in §0).
**Model:** the VM has **zero public inbound ingress**. Cloudflare reaches it over an outbound-initiated tunnel. This is the same model as today on the laptop — it is already correct, and it survives the migration unchanged.

---

## 0. Before anything: rotate

> **Status 2026-07-28 — partly done.** `Cloudflare.txt` has been **removed from the repo**.
> The only copy now lives in `C:\Dikshant\Platform\vps\hostinger-ci\secrets\cloudflare-account.txt`
> (outside git, outside OneDrive, ACL-locked). **The account password itself is still
> NOT rotated** — the section below still applies to the credential, just not to the file.

`Cloudflare.txt` contained, in plaintext:

- the Cloudflare account email and password,
- a live tunnel token.

That file has been in a working tree that was copied to a shared OneDrive library during the July key-exposure incident. **Treat both as compromised.** Before provisioning:

1. Change the Cloudflare account password and enable 2FA.
2. Delete the existing tunnel in Zero Trust → Networks → Tunnels (this invalidates the token).
3. Create a **new** tunnel for the VM with a fresh token.
4. Delete `Cloudflare.txt` from the working tree and add the pattern to `.gitignore`.

Full context and the other three exposed-credential files: [09-security-hardening.md](09-security-hardening.md) §1.

---

## 1. Why the tunnel model is the right one

```
   Any browser
        │  HTTPS (TLS terminated at Cloudflare's edge)
        ▼
  ┌──────────────────┐
  │ Cloudflare edge  │  DNS · TLS · WAF · Access · rate limiting · caching
  └────────┬─────────┘
           │  QUIC/HTTP2, connection INITIATED BY THE VM (outbound)
           ▼
  ┌──────────────────────────────────────────┐
  │ ci-prod-01                               │
  │   cloudflared (systemd) ──▶ 127.0.0.1:8000  ← api container
  │   ufw: only 22/tcp inbound               │
  │   every service port bound to 127.0.0.1  │
  └──────────────────────────────────────────┘
```

Four properties worth stating because they are what make this safe:

- **No inbound ports.** No port-forward, no security-group ingress rule, no public listener. A port scan of the VM finds SSH and nothing else.
- **Origin IP is not disclosed.** DNS points at Cloudflare, not at the VM.
- **TLS is free and automatic**, which matters more than it sounds: `MediaRecorder` in `src/live/capture/recorder.ts` requires a **secure context**. Without HTTPS, CI Scientists Live silently does not start. See §4.
- **One origin, no CORS.** The API serves the SPA from `STATIC_DIR=/app/web`, so the tunnel points at exactly one thing. Do not split the frontend onto a separate host — you would gain a second thing that can be down and a CORS configuration to maintain.

---

## 2. Named tunnel (do not ship on a quick tunnel)

The laptop has been running quick tunnels (`.tunnel-url` currently holds a `trycloudflare.com` URL). Quick tunnels change on every restart and Cloudflare explicitly does not support them for production. Production gets a named tunnel.

### Dashboard route (simplest)

1. Zero Trust → **Networks → Tunnels → Create a tunnel** → Cloudflared → name it `ci-prod`.
2. Copy the token from the install command it shows.
3. On the VM: `sudo cloudflared service install <TOKEN>` — this writes and enables a systemd unit.
4. **Public Hostnames** tab → Add:
   - Subdomain `app`, domain `ci-scientists.com`
   - Service: `HTTP` → `localhost:8000`
5. Cloudflare creates the DNS record automatically.

### CLI route (reproducible, preferred if you will build more than one)

```bash
cloudflared tunnel login                       # browser: pick the ci-scientists.com zone
cloudflared tunnel create ci-prod              # writes ~/.cloudflared/<UUID>.json
cloudflared tunnel route dns ci-prod app.ci-scientists.com
sudo mkdir -p /etc/cloudflared
sudo cp ~/.cloudflared/<UUID>.json /etc/cloudflared/
sudo cp /opt/ci-scientists/DOCS/vm-migration/artifacts/cloudflared/config.yml /etc/cloudflared/
sudo nano /etc/cloudflared/config.yml          # set tunnel UUID + credentials-file path
sudo cloudflared service install
sudo systemctl enable --now cloudflared
```

Config file: [artifacts/cloudflared/config.yml](artifacts/cloudflared/config.yml).

### Settings that matter

| Setting | Value | Why |
|---|---|---|
| `originRequest.connectTimeout` | `30s` | Some report/export endpoints are slow. |
| `originRequest.noTLSVerify` | `true` | Origin is plain HTTP on loopback; there is no cert to verify and nothing on the wire. |
| **`originRequest.disableChunkedEncoding`** | **`false`** | Must stay false. Live audio chunk upload and streaming responses depend on chunked transfer. |
| `protocol` | `quic` | Default; falls back to `http2`. If your host blocks UDP/7844, force `http2`. |
| Cloudflare **Proxy status** | Proxied (orange cloud) | Grey-cloud bypasses everything this design relies on. |
| **WebSockets** | Enabled (zone default) | Check if any live-pane transport uses them. |

---

## 3. Hostname plan

| Hostname | Serves | Exposure | Notes |
|---|---|---|---|
| `app.ci-scientists.com` | `localhost:8000` — the product | Public, behind Cloudflare Access | The only hostname clients need. |
| `flower.ci-scientists.com` | `localhost:5555` | **Access-restricted to admins** | Celery queue monitor. Optional — an SSH tunnel is safer and costs nothing. |
| `rss.ci-scientists.com` | `localhost:8081` | **Access-restricted to admins** | FreshRSS admin. Optional; SSH tunnel preferred. |
| `minio.ci-scientists.com` | `localhost:9001` | **Do not expose** | Object-store console. SSH tunnel only. |
| `staging.ci-scientists.com` | the laptop's `localhost:8001` | **Access-restricted, or don't** | Only if you need to show staging to someone remote. Default: leave staging local-only. |

**Recommendation: publish only `app`.** Every extra hostname is another authentication surface. For Flower, FreshRSS, and MinIO use `ssh -L 5555:localhost:5555 ci@<vm>` — no Cloudflare config, no exposure, and it works when the tunnel is the thing that is broken.

---

## 4. The HTTPS requirement is load-bearing

`src/live/capture/recorder.ts` constructs a `MediaRecorder`. Browsers gate `MediaRecorder` and `getUserMedia` behind a **secure context**: HTTPS, or `localhost`.

Consequences to design around:

- Reaching the app at `http://<vm-ip>:8000` **breaks live capture**, with a failure mode that looks like "the record button does nothing." No useful error reaches the user.
- Therefore: never publish port 8000, and never hand anyone an IP-based URL. The firewall rules in [04](04-host-provisioning-runbook.md) §3 already prevent this; this is why.
- `WEB_ORIGINS` should be set to exactly `https://app.ci-scientists.com` once the hostname is stable. It is currently permissive because the quick-tunnel URL kept changing.

---

## 5. Cloudflare Access — the second lock

The app has its own login. Access puts a lock *in front of* it, so unauthenticated traffic never reaches the origin at all.

Zero Trust → **Access → Applications → Add a self-hosted application**:

- Application domain: `app.ci-scientists.com`
- Session duration: 24 h
- Policy: **Allow** — Include → Emails, or Email domain `@ciscientists.com`

**Strongly recommended for `flower` and `rss` if you publish them at all.** For `app`, it is a judgement call:

| | Access ON for `app` | Access OFF for `app` |
|---|---|---|
| Pro | Bots and scanners never touch the origin. Two independent authentications. | Clients need no Cloudflare account or email round-trip. |
| Con | Every client hits a Cloudflare email/OTP step before the app's own login. Friction, and a support burden. | The app's login is the only gate; it is exposed to the internet. |

A reasonable middle path: Access **on** for admin hostnames, **off** for `app`, plus a WAF rate-limit rule on `/auth/login` (§7) to blunt credential stuffing.

> One caveat worth knowing before you enable Access on `app`: Access intercepts *all* requests to that hostname, including XHR. Single-page apps sometimes receive an Access redirect where they expected JSON when a session expires mid-session. Test a full expiry cycle before rolling it out to clients.

---

## 6. Put SSH behind Cloudflare too (optional, recommended)

Once the tunnel is healthy you can close port 22 entirely and reach SSH through Cloudflare:

```yaml
# /etc/cloudflared/config.yml
  - hostname: ssh.ci-scientists.com
    service: ssh://localhost:22
```

Client side:

```
Host ci-prod
  HostName ssh.ci-scientists.com
  User ci
  ProxyCommand cloudflared access ssh --hostname %h
```

Then `sudo ufw delete limit 22/tcp`. The VM now has **no** open inbound port.

> **Do not do this on the same day as the migration.** If the tunnel breaks you have no way in except your provider's console. Get the box stable first, run it for a week, then close 22 — and confirm you have working console access before you do.

---

## 7. WAF and rate limiting

Free-tier rules worth having on day one. Security → WAF → Custom rules:

| Rule | Expression | Action | Why |
|---|---|---|---|
| Block non-target geographies | `not ip.geoip.country in {"IN" "US" "GB" "DE"}` | Block | Only if your user base is genuinely bounded. Otherwise skip — over-blocking is worse than the risk. |
| Rate-limit login | `http.request.uri.path eq "/auth/login"` | Rate limit: 10 req / 1 min / IP | Credential stuffing against `ADMIN_EMAIL`. Cheap and high value. |
| Challenge known bots on the API | `http.request.uri.path contains "/api/" and cf.client.bot` | Managed Challenge | |
| Block common exploit probes | `http.request.uri.path contains "/wp-admin" or http.request.uri.path contains "/.env"` | Block | Noise reduction. The `.env` probe is not hypothetical. |

Also enable: Security Level → Medium, Bot Fight Mode → On, Always Use HTTPS → On, Minimum TLS → 1.2.

**Caching:** leave default. The SPA's hashed assets cache well automatically; API responses are `no-store` by nature. Do **not** add a blanket cache rule on `/api/*` — you will serve one user another user's feed.

---

## 8. Egress — the part that actually needs design

Ingress is solved. **Egress is where the networking work is**, because the crawler's throughput is a function of how many distinct source IPs it presents.

### Stage A
One VM, one egress IP. Same as today. The `pacing:rate:google` budget of 12 req/60 s applies to that one IP, which is correct and matches current behaviour.

### Stage C+
Each `ci-crawl-NN` shard needs its own egress identity. Three ways, in increasing cost and effectiveness:

| Approach | How | Cost | Notes |
|---|---|---|---|
| **One public IP per VM** | Default on most providers | Included, or ~$3–5/mo per extra IP | Simplest. Datacenter IP ranges are increasingly recognised as such by publishers. |
| **Existing proxy pool** | `PROXY_POOL_ENABLED=true`, `PROXY_POOL_URL`, `PROXY_USERNAME/PASSWORD` — already in `.env` | Provider-dependent | The platform already supports this. Residential proxies look far less like a datacenter crawler. |
| **Per-shard NAT gateway** | Cloud NAT with a distinct egress IP per subnet | $30–50/mo each | Cleanest in a VPC design, most expensive. |

**Whichever you choose, BC-1 must ship** ([02](02-target-topology.md)): the pacing key must become `pacing:rate:{scope}:{EGRESS_ID}`. Without it, distinct egress IPs share one Redis counter and buy you nothing.

> **Do not front the crawler with Cloudflare's egress.** Cloudflare proxies inbound traffic; outbound crawl requests leave the VM directly. WARP/Zero Trust egress would put all shards behind a *shared* Cloudflare IP pool — the exact opposite of what BC-1 is trying to achieve.

---

## 9. Private inter-VM network (Stage B+)

Once Postgres, Redis, and MinIO move off the app box, they must **not** be reachable from the internet, and the traffic between VMs must be encrypted.

| Option | When it fits |
|---|---|
| **Provider VPC / private network** | Same provider, same region. Simplest — a second NIC on `10.0.0.0/16` and firewall rules by subnet. |
| **WireGuard mesh** | Mixed providers or bare metal. `wg0` on `10.10.0.0/24`, services bind to the `wg0` address only. ~30 min to set up, encrypts everything by default. |
| **Tailscale** | Fastest to stand up, adds a dependency on a third-party coordination service for your data plane. Fine for admin access; think carefully before putting Postgres traffic on it. |

Whichever you pick, the compose bindings change from `127.0.0.1:5432` to the private address, and **BC-4 (Redis AUTH) and BC-5 (Postgres TLS) become mandatory** — a private network is a defence in depth, not a substitute for authentication.

---

## 10. Verification checklist

After the tunnel is up:

- [ ] `https://app.ci-scientists.com` loads the SPA over HTTPS with a valid certificate
- [ ] `curl -I https://app.ci-scientists.com` → `server: cloudflare`
- [ ] `nmap -Pn <vm-public-ip>` → only 22 open (or nothing, if §6 is done)
- [ ] The VM's public IP does **not** appear in any DNS record for the zone
- [ ] Login works end to end
- [ ] **A live capture session starts and records** — this is the HTTPS/secure-context proof
- [ ] `systemctl status cloudflared` → active, and it survives `sudo reboot`
- [ ] `sudo journalctl -u cloudflared --since "10 min ago"` → registered connections, no errors
- [ ] Access policy blocks a non-allowlisted email (test with a personal address)
- [ ] The login rate-limit rule triggers after 10 rapid attempts
