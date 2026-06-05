# CI Scientists — Public Access (free, via Cloudflare Tunnel)

Put CI Scientists on a public URL that **anyone** can open in a browser — no
install, no Tailscale invite, no port-forwarding — while the backend keeps
running on **your** PC. Free.

This is the recommended free production path. Use it instead of splitting the
frontend onto Vercel: your backend already serves the frontend from one URL, so
there is nothing to deploy separately and no CORS to configure. Adding Vercel in
front would only add a second service that can go down.

## How it works

```
Anyone's browser ──(public HTTPS)──▶ Cloudflare edge ──(outbound tunnel)──▶ YOUR PC
                                                                            ├─ Docker: API + workers + Postgres + Redis + MinIO + FreshRSS
                                                                            └─ The API also serves the web app (frontend + API = ONE origin)
```

- **Cloudflare Tunnel** makes an *outbound* connection from your PC to
  Cloudflare. There are **no inbound ports opened** on your router — nothing to
  forward, nothing exposed on your home network. Your PC's IP stays hidden.
- The **backend serves the web app**, so the tunnel only points at one thing
  (`http://localhost:8000`). Frontend and API share an origin ⇒ zero CORS.
- **Accounts + permissions** are built in: anyone with the URL still has to log
  in. You (admin) decide per person what they can change.

> ⚠️ The URL is **public**. Anyone who has the link reaches your login page (not
> your data). Keep `ADMIN_PASSWORD` strong, create real per-person accounts, and
> hand out the URL only to people who should have it. Optionally add Cloudflare
> Access (below) to gate the URL behind email login *before* CI Scientists even
> loads.

---

## Two modes

| | Quick tunnel (default) | Named tunnel (permanent) |
|---|---|---|
| Cost | **$0** | **$0** for Cloudflare; needs a domain you own (~$10/yr) |
| URL | random `https://<words>.trycloudflare.com`, **changes every restart** | your own `https://app.yourdomain.com`, **stable** |
| Setup | nothing — just run the launcher | one-time, ~10 min (below) |
| Good for | sharing now, demos, testing | real production / a team that needs a fixed link |
| Reliability | fine, but Cloudflare may rate-limit and it's "not for production" per CF | production-grade; can run as a 24/7 Windows service |

Start with the quick tunnel today; move to a named tunnel when you want a URL
that doesn't change.

---

## One-time setup (you / the admin)

### 1. Install the tools
- **Docker Desktop** — https://www.docker.com/products/docker-desktop/
  (Settings → General → *Start Docker Desktop when you log in*).
- **cloudflared** — the launcher installs it automatically via `winget`. To do it
  by hand: `winget install --id Cloudflare.cloudflared -e` or download from
  https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/

### 2. Configure the backend
Edit `pharma_ci/.env` (the launcher creates it from `.env.example` on first run):

| Setting | What to put |
|---|---|
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | **Your** first admin login. Use a strong password — this URL is public. |
| `AUTH_SECRET_KEY` | Leave blank — the launcher generates a strong one. |
| `OPENAI_API_KEY` | Your LLM key (powers AI summaries/skills server-side; or set it later in-app). |
| `WEB_ORIGINS` | Quick tunnel: leave blank (the URL changes; same-origin makes CORS moot anyway). Named tunnel: set it to `https://app.yourdomain.com` to lock CORS. |
| `CLOUDFLARE_TUNNEL_TOKEN` | Leave blank for a quick tunnel. Set it to switch to your named tunnel (see below). |
| `STATIC_DIR` | Leave as `/app/web`. |

### 3. Launch
From the project root, in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\Start-Public-Server.ps1
```

This builds the web app, starts the Docker stack, and opens the tunnel. With no
`CLOUDFLARE_TUNNEL_TOKEN` set it prints a **quick-tunnel URL** like
`https://random-words.trycloudflare.com`. Open it, sign in with your
`ADMIN_EMAIL` / `ADMIN_PASSWORD`, and share the link.

> Manual equivalent: `npm run build` → `cd pharma_ci && docker compose up -d --build` → `cloudflared tunnel --url http://localhost:8000`.

---

## Permanent URL (named tunnel) — one-time, free Cloudflare account + a domain

Do this when you want a fixed link (`https://app.yourdomain.com`) that survives
restarts and reboots.

1. **Get a domain on Cloudflare.** Buy one (or move an existing one) so it's
   managed in the Cloudflare dashboard (DNS → your zone).
2. **Authenticate cloudflared** (opens a browser to pick your zone):
   ```powershell
   cloudflared tunnel login
   ```
3. **Create a tunnel and route a hostname to it:**
   ```powershell
   cloudflared tunnel create ci-scientists
   cloudflared tunnel route dns ci-scientists app.yourdomain.com
   ```
4. **Get the tunnel token** (Cloudflare Zero Trust dashboard → Networks →
   Tunnels → *ci-scientists* → Configure → copy the token from the install
   command), and put it in `pharma_ci/.env`:
   ```
   CLOUDFLARE_TUNNEL_TOKEN=eyJh...your-long-token...
   ```
   In the same dashboard, set the tunnel's **Public Hostname** → Service to
   `http://localhost:8000`.
5. **Lock CORS** (optional hardening) — set in `pharma_ci/.env`:
   ```
   WEB_ORIGINS=https://app.yourdomain.com
   ```
   then `cd pharma_ci && docker compose up -d` to apply.
6. **Run it.** `.\Start-Public-Server.ps1` now starts your named tunnel instead
   of a quick one. For 24/7 that survives reboots, install it as a service once
   from an **admin** PowerShell:
   ```powershell
   cloudflared service install eyJh...your-long-token...
   ```

---

## Keep it running 24/7
- **Docker**: services use `restart: unless-stopped` and Docker Desktop is set to
  start at login — the stack comes back after a reboot.
- **Tunnel**:
  - *Named tunnel as a service* (above) restarts automatically after reboot.
  - *Quick tunnel* runs as a plain background process — it stops if you reboot or
    end it. Re-run `.\Start-Public-Server.ps1` to get a new one (new URL).
- Keep the PC powered on (*Settings → Power → Screen and sleep → When plugged in,
  put my device to sleep → Never*).
- Optional: add `Start-Public-Server.ps1` to **Task Scheduler** (trigger: *At log
  on*) so it rebuilds + re-serves automatically.

> Reality check on reliability: a home PC is not a datacenter. It must stay on,
> awake, and online. Cloudflare's edge is highly reliable; your PC and home
> internet are the weak link. If you outgrow that, a ~$5/mo cloud VPS running the
> same Docker stack + the same named tunnel is the next step — same setup, just a
> machine that never sleeps.

---

## Security notes
- All service ports (8000, 5432, 6379, 9000/9001, 5555, 8081) are bound to
  **127.0.0.1**. The tunnel reaches only `localhost:8000`; the DB, Redis, MinIO,
  Flower and FreshRSS are **never** exposed.
- The tunnel is **outbound-only** — no inbound firewall/router changes, your home
  IP is not revealed.
- LLM API keys live **only** on the server (`pharma_ci/.env` / DB), never in the
  browser bundle (all AI calls go through the backend `/generate`).
- Login tokens are signed with `AUTH_SECRET_KEY`. Changing it signs everyone out.
- **Extra gate (recommended for public URLs):** in Cloudflare Zero Trust → Access
  → Applications, put the hostname behind an Access policy (e.g. allow only
  specific emails). Visitors must pass Cloudflare's email login *before* the app
  loads — a second lock in front of CI Scientists' own login.

---

## Updating the app
After you pull new code or change the frontend:

```powershell
.\Start-Public-Server.ps1     # rebuilds dist, recreates containers, re-serves
```

(The API mounts `./dist` read-only, so a rebuild + container recreate picks it up.)

---

## Troubleshooting
- **No URL printed** → check `cloudflared-quick.err.log` in the project root for
  the `https://...trycloudflare.com` line, or `docker compose logs api` if the API
  never came up.
- **URL opens but shows an error / can't reach backend** → confirm the API is
  healthy: `Invoke-WebRequest http://localhost:8000/health`. If down,
  `cd pharma_ci && docker compose logs api` (most common cause: blank
  `AUTH_SECRET_KEY` — the launcher sets one).
- **"Incorrect email or password" on first login** → the admin seed only runs when
  `ADMIN_EMAIL`/`ADMIN_PASSWORD` are set in `pharma_ci/.env`. Set them, then
  `cd pharma_ci && docker compose run --rm init python scripts/setup_auth.py`.
- **Quick-tunnel URL keeps changing** → that's expected; switch to a named tunnel
  for a permanent URL (above).
- **Tunnel won't start / 'token' errors** → re-copy `CLOUDFLARE_TUNNEL_TOKEN` from
  the Zero Trust dashboard (no quotes, no trailing spaces), then re-run.
- **Stop the public tunnel** (backend stays up): `Get-Process cloudflared | Stop-Process`.
