# Security

## Secrets / key rotation
Secrets live in `pharma_ci/.env` (gitignored — never committed). To rotate one (e.g. the OpenAI key
that was exposed): generate a new key in the provider's dashboard, **revoke the old one**, then:

```powershell
.\Rotate-Secret.ps1 -Key OPENAI_API_KEY      # prompts for the new value (hidden input)
```
This updates **both** the production and staging `.env` and recreates the services that use it
(brief API blip). Other keys you may rotate the same way: `ANTHROPIC_API_KEY`, `AUTH_SECRET_KEY`
(forces re-login of everyone), `SMTP_PASSWORD`, `FRESHRSS_API_PASSWORD`.

> **Do now:** rotate `OPENAI_API_KEY` — it appeared in a support transcript. Revoke the old key in the
> OpenAI dashboard after rotating.

## Login protection
- **Brute-force:** `/auth/login` is rate-limited (added via the staging→promote flow) — repeated
  failures from the same email/IP get throttled (HTTP 429).
- **2FA:** not enabled yet. Two options:
  - **Cloudflare Access** (email one-time-code in front of the login) — needs the named tunnel +
    domain; zero app code. Fastest once the domain is set up.
  - **App TOTP** (authenticator app) — a code change to the auth system; no domain needed.
- **Account hygiene:** give each teammate their own login (never share admin); use a strong, unique
  `ADMIN_PASSWORD`.

## Exposure
- The public Cloudflare tunnel puts the login page on the internet. Anyone with the URL reaches the
  login (not the data) — so strong passwords + (soon) 2FA matter.
- LLM/API keys live only on the server (`.env` + DB); they are never in the browser bundle.
- `WEB_ORIGINS` (CORS) is currently open; once you have a stable public URL, set it to that origin in
  `pharma_ci/.env` to lock cross-origin calls.

## Dependencies
- Frontend: `npm audit` (one advisory noted at setup — review periodically).
- Backend: pinned in `pharma_ci/Dockerfile`; rebuild to pick up patched versions.
