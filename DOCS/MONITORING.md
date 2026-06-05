# Monitoring & Alerts

## Local watchdog (built-in)
**"CI Scientists - Health Watchdog"** runs every 5 minutes. Each run:
1. checks `http://localhost:8000/health`,
2. if it's down, tries **one** gentle self-heal (`docker compose up -d` — the safe reconcile that
   recovered the real outage),
3. if still down, **emails an alert** (and a "recovered" email when it comes back), using the Gmail
   SMTP creds in `pharma_ci/.env`. Alerts go to `HEALTH_ALERT_RECIPIENTS` → `ADMIN_EMAIL` → `SMTP_FROM`.

```powershell
.\Setup-Watchdog.ps1                 # register (run once)
.\Watch-Production.ps1 -TestEmail    # send a test alert now (verify email works)
.\Watch-Production.ps1               # run one check by hand
.\Setup-Watchdog.ps1 -Remove         # unregister
```

**Limitation (be honest about it):** the watchdog runs *on this PC*. It catches app/container/DB
failures while the machine is on, and auto-restarts them — but it **cannot alert if the whole PC,
Docker, or your internet is down** (it's not running then). For that you need an *external* monitor.

## External uptime monitor (recommended — needs a stable URL)
A quick-tunnel URL changes on every restart, so external monitoring only makes sense once you have a
**permanent named-tunnel URL** (see DOCS — named tunnel / `app.ciscientists.com`). Once you do:

1. Create a free account at **uptimerobot.com** (or BetterStack / Cloudflare Health Checks).
2. Add an HTTP(s) monitor on `https://<your-permanent-url>/health`, interval 5 min.
3. Add your email/phone/Slack as the alert contact.

That covers the case the local watchdog can't: the machine or its connection being down.
