# Contributing

Two developers, one production system with real client data. This document is the
contract between us. Read §3 before you touch the database — it is the thing most
likely to cost you a day.

---

## 0. The 60-second version

**Step-by-step commands live in [`DOCS/SOP-BUILD-AND-SHIP.md`](DOCS/SOP-BUILD-AND-SHIP.md).**
This document is the *why*; that one is the *what to type*.

| You want to… | Branch from | Test on | Who merges |
|---|---|---|---|
| build a feature | `staging` | frontend+logic locally, **stack tests on VPS staging** | either of us, 1 review |
| fix something broken in prod | `main` | staging, fast | either of us |
| change the DB schema | `staging` | **VPS staging** (fresh volume there), never locally | either — **read §3 first** |

**The three things that will bite you:**

1. **Alembic is frozen.** Real schema changes are idempotent scripts in the `init`
   chain, not migrations. §3.
2. **`dist/` is a bind mount**, not baked into the image. A backend rebuild does not
   update the UI, and vice versa. §5.
3. **`.env` is never committed** and never copied between environments. §6.

---

## 1. Environments

| | your machine | staging | production |
|---|---|---|---|
| host | your laptop | VPS `200.141.4.3` | VPS `200.141.4.3` |
| path | wherever you cloned | `/opt/ci-scientists-staging` | `/opt/ci-scientists` |
| `COMPOSE_PROJECT_NAME` | `pharmaci_dev` | `pharmaci_staging` | `pharma_ci` |
| branch | `feat/*` | `staging` | `main` |
| API | `localhost:8000` | `localhost:8001` (SSH tunnel) | `https://app.ci-scientists.com` |
| email / Slack | **blank** | **blank** | live |
| `celery_beat` | your choice | **off by default** | running |
| who deploys | you | either of us | either of us (both full production access as of 2026-07-29) |

Ports — staging offsets everything by design so both stacks coexist on one host:

| | prod | staging |
|---|---|---|
| API | 8000 | 8001 |
| Redis | 6379 | 6380 |
| MinIO | 9000 / 9001 | 9010 / 9011 |
| Flower | 5555 | 5556 |
| FreshRSS | 8081 | 8082 |
| Postgres | *no host port, either environment* | |

Everything binds to `127.0.0.1`. Staging is **not** on the public tunnel; reach it with:

```bash
ssh -L 8001:localhost:8001 dikshant@200.141.4.3
# then open http://localhost:8001
```

> **Isolation is by `COMPOSE_PROJECT_NAME`**, because that string names the Docker
> volumes. Changing it points the stack at *empty* volumes — which is how you get a
> clean environment, and also how you'd accidentally abandon a database.

**Staging's `celery_beat` is deliberately stopped.** If it ran, staging would fire
production's crawl schedule and hit the same publisher sites twice as often from one
IP — risking bot-blocks on production's sources. Start it only for a specific test:

```bash
cd /opt/ci-scientists-staging/pharma_ci
docker compose up -d celery_beat     # ... test ...
docker compose stop celery_beat      # when done
```

---

## 2. Branching and pull requests

```
feat/<you>-<slug>   short-lived, one per unit of work
      │  PR ────────►  staging      squash merge, 1 approval
staging             integration; always deployable to :8001
      │  PR ────────►  main         MERGE COMMIT (not squash), 1 approval
main                production
hotfix/<slug>       branched FROM main → PR to main → then back-merge to staging
```

**`feat/* → staging` squashes. `staging → main` uses a merge commit.** This is not
style preference. Squashing at *both* hops mints a new SHA for content already on
`staging`, so the branches can no longer be compared — which is exactly how `main`
and `staging` previously drifted 23-vs-2 commits apart and had to be reconciled by
hand. With a merge commit, `git merge-base --is-ancestor main staging` stays true and
drift is measurable.

Name branches `feat/<yourname>-<slug>`. With two people sharing one staging
environment, whose branch is currently deployed there needs to be obvious.

**Hotfixes must be back-merged.** After `hotfix/* → main` lands and is deployed, open
a second PR `main → staging` immediately, in the same sitting. Skipping this is the
single most common way the two branches fork.

### None of this is enforced by GitHub — it is enforced by us

Be aware of what the platform is and isn't doing for you. Protected branches require
a paid plan on a private repository, and we are deliberately not paying for it yet.
So, concretely:

- **Nothing stops a direct `git push` to `main`.** No prompt, no rejection. If you do
  it by accident, say so rather than quietly hoping.
- **CI cannot block a merge.** It runs on every PR and push and goes red when
  something is wrong, but the merge button still works. A red check means *stop*,
  even though GitHub won't stop you.
- **Approvals are not required**, only requested (see `.github/CODEOWNERS`).

This works fine at two people who talk to each other. It stops working the moment it
is treated as a formality — so treat a red check exactly as you would if it were a
hard gate. If the team grows, buy the plan and turn on the real rules.

---

## 3. Database changes — read this before writing any DDL

### Alembic is frozen. Do not add revisions.

There are three revisions (`0001`–`0003`) and they have been bypassed since June. If
you add a fourth, **it will not run** the way you expect, and you will lose a day
finding out.

The schema is actually created by the `init` service in
`pharma_ci/docker-compose.yml`: `alembic upgrade head` followed by ~112 idempotent
`python scripts/*.py` invocations. **That chain is the schema.**

### Adding a column or table — the actual procedure

1. Write `pharma_ci/scripts/add_<thing>_column.py`. Copy
   `pharma_ci/scripts/add_source_health_column.py` as your template — module
   docstring explaining *why*, `sys.path` insert, `from app.database import engine`,
   the DDL in a module-level constant, an `apply()` function, `__main__` guard.
2. **It must be idempotent.** `ADD COLUMN IF NOT EXISTS`, `CREATE TABLE IF NOT
   EXISTS`, `INSERT ... ON CONFLICT DO NOTHING`. The whole chain re-runs on *every*
   deploy — roughly every 10 minutes of deploy time is this chain.
3. Append it to the `init` command in `pharma_ci/docker-compose.yml`, **at the end**,
   as `python scripts/<name>.py &&`. Order matters; it runs after everything above it.
4. Update the SQLAlchemy model in `pharma_ci/app/models/`.
5. Test on a **fresh volume**, not just your existing one:
   ```bash
   bash ci/phase0_clean_bringup.sh
   ```
   This uses an isolated scratch project and does a `down -v`, which is why it is
   hard-pinned away from staging and production.

If you write a one-off operator script that should *not* join the chain, put
`# INIT-CHAIN: no` as the first comment line.

### Destructive DDL

`DROP`, `ALTER ... DROP COLUMN`, `TRUNCATE` run against real client data. `deploy.sh`
surfaces any diff touching `alembic/versions/` or `scripts/` and refuses to continue
without `--yes`. Explain the reason in the PR body. Never in a hotfix.

---

## 4. Tests

There is **no pytest** (one file excepted) and no `conftest.py`. Every test in
`pharma_ci/tests/` is a standalone script with `main() -> int` and a hand-rolled
`check()`. Write new ones in that style.

| Tier | Command | Runs where | When |
|---|---|---|---|
| logic | `cd pharma_ci && PYTHONPATH=. python tests/run_ci_suite.py` | **laptop** (pip only, Python 3.11) | every PR |
| web | `npm run lint && npm run build` | **laptop** (node) | every PR |
| in-stack | `CI_ENV=staging /opt/ci/bin/deploy.sh --yes --gate` | **VPS staging** | before promoting to `main` |
| live gates | `cd tests/_auto/live_ext && SKIP_UI=1 bash run_all.sh` | **VPS staging** | Live Events changes |
| fresh schema | `bash ci/phase0_clean_bringup.sh` | **VPS staging** (~15 min) | any init-chain change |

> **Anything needing the running stack happens on VPS staging, not your laptop** — unless
> your machine runs Docker properly. On Dikshant's laptop it does not: the fallback Docker
> engine cannot create the `api`/`celery_worker` containers at all (Windows bind-mount
> paths aren't translated), `docker compose up` hangs on exec-based healthchecks, container
> stdout is swallowed, and **`docker exec` into postgres returns exit 0 for anything** — so
> `docker exec … pg_dump > backup.sql` writes an empty file and reports success. Never take
> a backup from that laptop. Full detail and the claim protocol for sharing one staging box:
> [`DOCS/SOP-BUILD-AND-SHIP.md`](DOCS/SOP-BUILD-AND-SHIP.md) §0 and §4.

A single test: `docker compose run --rm --no-deps api python tests/test_<x>.py`

`npm run lint` is `tsc --noEmit` — a typecheck, not a linter. There is no ESLint, and
`strict` is off. Don't turn either on inside a feature PR.

The 118 `tests/*.mjs` files are Playwright-*driven* standalone scripts, not
`playwright test` specs. Several hardcode a Windows `docker.exe` path. Treat as
legacy; don't add more.

---

## 5. Deploying

```bash
# staging — either of us
CI_ENV=staging /opt/ci/bin/deploy.sh --yes --gate
CI_ENV=staging /opt/ci/bin/health.sh

# production — either of us (both have full production access as of 2026-07-29)
CI_ENV=prod /opt/ci/bin/deploy.sh --yes
CI_ENV=prod /opt/ci/bin/health.sh

# rollback production to a previous deploy
BRANCH=prod-20260727T1400Z CI_ENV=prod /opt/ci/bin/deploy.sh --yes
```

`CI_ENV` selects `/etc/ci/<env>.conf`. The script prints exactly what it is about to
touch and **refuses to run if the target `.env`'s `COMPOSE_PROJECT_NAME` doesn't
match the environment you asked for** — that guard still matters even with two full-access
operators: it's what stops either of us from deploying the wrong branch to the wrong
environment by a typo, not just a role boundary.

**What a deploy rebuilds:**

- Backend code is `COPY`'d into the image → needs `docker compose build` (the default).
- `TEMPLATES/`, `skills/`, `DOCS/files/` are bind-mounted → changes take effect at once.
- `dist/` is bind-mounted → the deploy runs `vite build` for you. Use `--no-web` to
  skip it for a backend-only change.

**When a PR touches `DOCS/vm-migration/artifacts/scripts/`, whoever deploys must
re-install them**, or the old script silently runs:

```bash
sudo install -m 0755 -o dikshant -g dikshant \
  /opt/ci-scientists/DOCS/vm-migration/artifacts/scripts/*.sh /opt/ci/bin/
```

**Never run `docker compose down -v`.** The `-v` deletes the named volumes — that is
the database. There is no undo.

---

## 6. Secrets

Real values live only in `pharma_ci/.env`, which is gitignored in every environment.
Start from `pharma_ci/.env.dev.example`.

| Bucket | Variables | Rule |
|---|---|---|
| generate your own | `AUTH_SECRET_KEY`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` | never reuse another environment's — a session token minted on your laptop would otherwise be valid in production |
| shared, from the password manager | `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `VOYAGE_API_KEY`, `BRAVE_SEARCH_API_KEY` | ask before first use; spend caps are set per provider |
| **must match** the env you clone data from | `ENCRYPTION_KEY` | a different key makes every encrypted column undecryptable, and it fails **late** — at the first LLM call, far from the cause |
| never copied — leave blank | `SMTP_*`, `SLACK_WEBHOOK_URL`, `CLOUDFLARE_TUNNEL_TOKEN` | your dev stack can run `celery_beat` on production's schedule; filled-in SMTP means real clients get duplicate alerts |

Never commit a `.env`, a `.dump`, or anything under `DOCS/BI/` — that folder is client
deliverables and licensed third-party research, and it is ignored wholesale.

---

## 7. Code style

Match the file you're editing. Python modules here open with a docstring explaining
*why* the module exists, not what it does — keep that. No formatter is enforced;
don't reformat files you aren't otherwise changing.

Line endings are handled by `.gitattributes` (LF everywhere, CRLF for `*.ps1`/`*.bat`).
If you ever see a diff where every line changed, that's a line-ending artifact, not a
real conflict — compare with `git diff --ignore-cr-at-eol`.

---

## 8. Getting unstuck

| Question | Where |
|---|---|
| what's running, what broke | `CI_ENV=<env> /opt/ci/bin/health.sh` |
| environment layout | this doc §1, `DOCS/ENVIRONMENTS.md` |
| backup / restore | `DOCS/vm-migration/artifacts/scripts/{backup,restore}.sh` headers |
| runbooks | `DOCS/vm-migration/10-observability-and-runbooks.md` |
| backend specifics | `pharma_ci/RUN.md` |
