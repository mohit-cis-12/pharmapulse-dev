# CI Scientists — Team Access (free, runs on your PC)

Give your teammates browser access to CI Scientists while the backend keeps
running on **your** PC. No cloud bills, no public exposure, no port-forwarding.

## How it works

```
Teammate's browser ──(private Tailscale network, HTTPS)──▶  YOUR PC (always on)
                                                            ├─ Docker: API + workers + Postgres…
                                                            └─ The API also serves the web app
```

- **Tailscale** (free Personal plan: up to **3 users / 100 devices**) creates a
  private encrypted network between your PCs. Only people you invite can reach
  the app — it is never on the public internet.
- The **backend serves the web app** from one URL, so there's nothing to deploy
  separately and no CORS issues.
- **Accounts + permissions** are built in: you (admin) decide per person what
  they can change. Members can read feeds, run summaries/skills, and view
  dashboards, but cannot change the AI model, sources, filters, etc.

---

## One-time setup (you / the admin)

### 1. Install the tools
- **Docker Desktop** — https://www.docker.com/products/docker-desktop/
  (Settings → General → *Start Docker Desktop when you log in*).
- **Tailscale** — https://tailscale.com/download → install, sign in, and enable
  **MagicDNS** (admin console → DNS → Enable MagicDNS) so your PC gets a stable
  name like `your-pc.tailNNNN.ts.net`.

### 2. Configure the backend
Edit `pharma_ci/.env` (the launcher creates it from `.env.example` on first run):

| Setting | What to put |
|---|---|
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | **Your** first admin login. Change the password after first sign-in. |
| `AUTH_SECRET_KEY` | Leave blank — the launcher generates a strong one. (Or set your own; keep it stable.) |
| `OPENAI_API_KEY` | Your LLM key — powers the AI summaries/skills server-side (you can also set it later in-app under **AI model settings**). |
| `WEB_ORIGINS` | Optional. Once you know your URL, set it to `https://your-pc.tailNNNN.ts.net` to lock CORS. Same-origin works either way. |
| `STATIC_DIR` | Leave as `/app/web` (where the built app is mounted). |

### 3. Launch
From the project root, in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\Start-Team-Server.ps1
```

This builds the web app, starts the Docker stack, and runs `tailscale serve`.
It prints your team URL (e.g. `https://your-pc.tailNNNN.ts.net`). Open it and
sign in with your `ADMIN_EMAIL` / `ADMIN_PASSWORD`.

> Manual equivalent: `npm run build` → `cd pharma_ci && docker compose up -d --build` → `tailscale serve --bg 8000`.

---

## Add a teammate

1. **Invite them to your tailnet** — Tailscale admin console → *Users* → invite
   their email (free for up to 3 users total). They install Tailscale and accept.
2. **Create their app account** — in CI Scientists, click your avatar (top-right)
   → **Team & Access** → **New user**. Set:
   - role **Member** (not Admin),
   - a temporary password (they can be told to keep it or you reset it later),
   - the **permission checkboxes** for anything they're allowed to change
     (leave all unchecked for view-only).
3. Send them the **URL** + their **email/password**. They open the URL in any
   browser (while signed in to Tailscale) and log in.

### What the permissions mean
Each toggle unlocks one *configuration* surface; unchecked = hidden in the UI
**and** rejected by the server (so it's real, not cosmetic):

`Change AI model/keys`, `Sources`, `Keywords`, `Alert criteria`, `Filters`,
`Trusted-source allowlist`, `Alert recipients`, `Templates`, `Drug backgrounds`.

Everyone (any signed-in user) can always: browse feeds & articles, run
summaries/skills, refresh a feed, use the agent chat, and view dashboards.

---

## Keep it running 24/7
- **Docker**: services use `restart: unless-stopped` and Docker Desktop is set to
  start at login — the stack comes back after a reboot.
- **Tailscale** runs as a Windows service and `tailscale serve` persists.
- Keep the PC powered on (disable sleep: *Settings → Power → Screen and sleep →
  When plugged in, put my device to sleep → Never*).
- Optional: add `Start-Team-Server.ps1` to **Task Scheduler** (trigger: *At log
  on*) so a rebuild/serve runs automatically.

---

## Security notes
- All service ports (8000, 5432, 6379, 9000/9001, 5555, 8081) are bound to
  **127.0.0.1** — reachable only from your PC and the Tailscale proxy, never the
  LAN or internet.
- LLM API keys live **only** on the server (`pharma_ci/.env` / DB). They are
  never sent to the browser — the web bundle contains no keys (all AI calls go
  through the backend `/generate`).
- Login tokens are signed with `AUTH_SECRET_KEY`. Changing it signs everyone out.

---

## Updating the app
After you pull new code or change the frontend:

```powershell
.\Start-Team-Server.ps1     # rebuilds dist, recreates containers, re-serves
```

(The API mounts `./dist` read-only, so a rebuild + container recreate picks it up.)

---

## Troubleshooting
- **Teammate can't open the URL** → confirm they're signed in to Tailscale and on
  your tailnet (`tailscale status`), and that `tailscale serve status` on your PC
  shows the mapping to `localhost:8000`.
- **API won't start** → `cd pharma_ci && docker compose logs api`. The most common
  cause is a blank `AUTH_SECRET_KEY` (the launcher sets one) — restart with
  `docker compose up -d`.
- **"Incorrect email or password"** on first login → the admin seed only runs when
  `ADMIN_EMAIL`/`ADMIN_PASSWORD` are set in `pharma_ci/.env`. Set them, then
  `cd pharma_ci && docker compose run --rm init python scripts/setup_auth.py`.
- **Forgot the admin password** → set a new `ADMIN_PASSWORD`? No — the seed won't
  overwrite an existing admin. Instead create/reset from another admin, or reset
  directly: `docker compose exec api python -c "from app.database import SessionLocal; from app.models.user import User; from app.security import hash_password; db=SessionLocal(); u=db.query(User).filter(User.email=='you@example.com').first(); u.password_hash=hash_password('new-pass'); db.commit()"`.
- **Team grew past 3 people** → Tailscale's free tier covers 3 users. Either move
  to a paid Tailscale plan, or switch transport to a Cloudflare Tunnel + Access
  (see the original plan).
