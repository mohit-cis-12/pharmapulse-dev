# CI Scientists platform - working agreement

## Servers: point at a profile folder

Every server has a profile folder holding everything needed to reach and operate it.
**When the user names a server or points at a folder, that is the whole instruction** -
read the profile and act. Do not ask for the host, user, key, or password again.

Profiles live in `C:\Dikshant\Platform\vps\<name>\` (deliberately outside this repo -
`git add -A` must never reach a credential). Each contains `vps.conf`, `keys\`, `secrets\`.
Format and fields: [DOCS/vps-profiles/vps.conf.template](DOCS/vps-profiles/vps.conf.template).

All of these mean the same thing:

> "check hostinger-ci" - "deploy staging on hostinger-ci"
> "connect to the VPS in C:\Dikshant\Platform\vps\newbox"

```powershell
.\Connect-Vps.ps1 -List                          # every server
.\Connect-Vps.ps1 -Name <n> -Info                # settings + that box's known traps
.\Connect-Vps.ps1 -Name <n> -Test                # tcp, ssh, each env health, public URL
.\Connect-Vps.ps1 -Name <n> -Env staging -Run '<cmd>'   # CI_ENV + COMPOSE_DIR pre-set
.\Connect-Vps.ps1 -Name <n> -Secret SUDO_PASSWORD       # for `sudo -S`
.\Connect-Vps.ps1 -Path <folder> ...             # any folder, not just the registry
```

**Read `-Info` before operating an unfamiliar box.** The `NOTES` field holds the traps that
already cost hours on that machine. `hostinger-ci` carries ten.

`-Run` against a **production** env refuses without `-Yes`. Keep it that way: get the
user's confirmation, then pass `-Yes`. Never add `-Yes` on your own initiative.

Secrets are DPAPI-encrypted, bound to this Windows account. Never print one, never write
one into the repo, never paste one into a commit message or PR body.

**Need root? Use `-Sudo`. Never hand-roll `echo $PW | sudo -S`.** At least one stored
password contains a literal `$` followed by letters. In any double-quoted shell context the
shell expands that to nothing, so `sudo` receives a truncated string and rejects it - which
reads exactly like a stale credential when the stored value is perfectly correct. `-Sudo`
base64-encodes the password so nothing can re-parse it. Same reason `-Run` base64s its
payload: an unquoted `>` reaching bash is redirection, and `> .env` would truncate the file.

## Where things run

| | |
|---|---|
| Edit code | **this laptop**, `C:\Dikshant\Platform\pharmapulse-ci v5` (blue DEV window) |
| Run the stack | **VPS only** - staging first, then production |
| Production | `https://app.ci-scientists.com`, `/opt/ci-scientists` on the VPS |

**The Docker stack does not run on this laptop.** Not "slow" - structurally broken:
`api`/`celery` containers cannot be created (Windows bind-mount paths), compose hangs on
exec healthchecks, and **`docker exec` into postgres returns exit 0 for anything**, so
`pg_dump > backup.sql` writes an empty file and reports success. **Never take a backup
from this laptop.** Locally: `npm run lint && npm run build`, and
`cd pharma_ci && PYTHONPATH=. python tests/run_ci_suite.py`. Everything else goes to staging.

## Shipping

Full runbook: [DOCS/SOP-BUILD-AND-SHIP.md](DOCS/SOP-BUILD-AND-SHIP.md). Rules: [CONTRIBUTING.md](CONTRIBUTING.md).

- Feature work branches off `staging`, PRs into `staging`. Promote `staging` -> `main`.
  After every promote, fast-forward `staging` back to `main` so they never diverge.
- **Confirm with the user before any production deploy.** Staging is free to redeploy.
- `claim.sh` before using staging - two developers share one box, and the deploy lock only
  covers the deploy itself, not the testing afterwards.
- `health.sh` exits non-zero on staging **by design** (`celery_beat` is off there). Read
  the PASS/FAIL lines; on production the exit code is authoritative.
- Deploy with `deploy.sh`, never `docker compose up` - compose blocks on the ~10 min init
  container and can leave the app tier `Created`, which is an outage.

## Adding a new indication

Full runbook: [DOCS/SOP-ADD-A-NEW-INDICATION.md](DOCS/SOP-ADD-A-NEW-INDICATION.md). Today's four
live indications are `BC_HRP`, `MASH`, `AUD`, `ALD`. The registry-driven wizard makes a bare
indication live in under a day with no code change; production-grade (curated vocab/sources,
optional sub-scope precision, optional client branding) is real curation cost measured in weeks,
not minutes - read the SOP before promising a timeline.

## Two standing constraints

- **Never delete anything from this laptop** without asking.
- **Both developers now have full production access** (as of 2026-07-29 — Mohit was
  staging-only before this). `mohit` is in `sudo`, `docker`, `staging-ops`, and `prod-ops`
  on the VPS, and can read `/opt/ci-scientists/pharma_ci/.env` and deploy production
  himself. This does not change the confirm-before-deploying rule above — still get the
  user's explicit go-ahead before running a production deploy, regardless of who
  technically could run it.
