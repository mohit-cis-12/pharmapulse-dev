# Environments: Production & Staging

CI Scientists runs as two **isolated** copies on the same PC:

- **Production** — the stable system your team/client uses. Exposed via Tailscale/Cloudflare.
- **Staging** — your private sandbox to build, test, and break things. Local-only, never reaches the client.

They share nothing at runtime: different folders, different git branches, different Docker
*projects*, different ports, and **separate database/object-storage volumes**. Starting or breaking
staging cannot affect production.

---

## Layout

| | Production | Staging |
|---|---|---|
| Folder | `pharmapulse-ci v5\` | `pharmapulse-ci-staging\` |
| Git branch | `main` | `staging` |
| Docker Compose project | `pharma_ci` | `pharmaci_staging` |
| Containers | `pharma_ci-*` | `pharmaci_staging-*` |
| Volumes (data) | `pharma_ci_*` | `pharmaci_staging_*` |
| Exposure | Tailscale / Cloudflare | **localhost only** |
| Outbound email / Slack | live | **disabled** |
| Launcher | `Start-Team-Server.ps1` / `Start-Public-Server.ps1` | `Start-Staging.ps1` |

The two folders are **git worktrees** of one repository (they share the same `.git`). Confirm with
`git worktree list` from either folder.

### Port map

| Service | Production | Staging |
|---|---|---|
| API / app | http://localhost:8000 | http://localhost:8001 |
| Redis | 6379 | 6380 |
| MinIO API / console | 9000 / 9001 | 9010 / 9011 |
| Flower (Celery monitor) | 5555 | 5556 |
| FreshRSS | 8081 | 8082 |
| Postgres | (no host port) | (no host port) |

All ports are bound to `127.0.0.1` only. Staging's offsets live in `pharma_ci/.env` (the `*_PORT`
vars); production uses the compose defaults.

---

## Daily use

**Start staging** (from the `pharmapulse-ci-staging\` folder):

```powershell
powershell -ExecutionPolicy Bypass -File .\Start-Staging.ps1
```

This builds the web app, brings up the `pharmaci_staging` stack, and prints the local URLs. It
**refuses to run** unless `pharma_ci/.env` sets `COMPOSE_PROJECT_NAME=pharmaci_staging` (a guard so
it can never act on production).

**Stop staging when idle** (frees CPU/RAM and pauses LLM spend; data volumes persist):

```powershell
cd pharma_ci
docker compose down
```

**See both stacks at once:**

```powershell
docker compose ls          # shows projects pharma_ci and pharmaci_staging
docker ps                  # containers prefixed pharma_ci-* and pharmaci_staging-*
```

### Staging FreshRSS first-run (one time)

Staging has its own fresh FreshRSS at http://localhost:8082. To enable feed ingestion:

1. Open http://localhost:8082, complete the install wizard, create a user.
2. Profile -> API: generate an API password.
3. Set `FRESHRSS_API_USER` / `FRESHRSS_API_PASSWORD` in the staging `pharma_ci/.env` to match.
4. `cd pharma_ci ; docker compose restart celery_worker celery_beat`
5. Subscriptions -> Import -> `config/publisher_feeds.opml`.

Until this is done, staging feed fetch is a harmless no-op.

### Load real data into staging (optional)

Staging starts empty. To reproduce something against real data, run (both stacks up):

```powershell
powershell -ExecutionPolicy Bypass -File .\Clone-ProdToStaging.ps1
# add -IncludeObjects to also copy MinIO files (article HTML/PDFs/screenshots/alerts)
```

This is **read-only on production** and overwrites only the staging database.

---

## Promotion: staging -> production

When a change is tested and good on staging:

1. In the staging folder, commit your work on `staging`:
   ```powershell
   git add -A ; git commit -m "..."
   ```
2. Bring the change into `main`:
   ```powershell
   # from the production folder (pharmapulse-ci v5\)
   git merge staging        # or open a PR and merge
   ```
3. **Review any new database migration** under `pharma_ci/alembic/versions/` and the init scripts
   for destructive operations (`DROP`, `ALTER ... DROP COLUMN`) before rebuilding — these would run
   against real client data.
4. Rebuild production at a quiet moment (see safety rules):
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\Start-Team-Server.ps1
   ```

---

## Production safety rules

- **Never run `docker compose down -v` or `docker volume rm` in the production folder.** The `-v`
  flag deletes the named volumes — i.e. the database. Plain `down` / `up` / `restart` never touch
  volume data.
- **Take a backup before any production rebuild:**
  ```powershell
  docker exec pharma_ci-postgres-1 sh -c "pg_dump -U postgres -Fc pharma_ci > /tmp/b.dump"
  docker cp pharma_ci-postgres-1:/tmp/b.dump "..\prod-backup.dump"
  ```
- The production Compose project name is pinned to `pharma_ci` (via `COMPOSE_PROJECT_NAME` in the
  prod `.env`) so the data volumes are always reused, even if the folder is renamed.
- Editing files (compose, `.env`) does **not** affect running containers — production only changes on
  an explicit `docker compose up/build` in the production folder.

---

## Why it's isolated (how it works)

Docker namespaces every container, network, and **named volume** by the Compose *project name*.
Production is project `pharma_ci`; staging is `pharmaci_staging`. Because the volume
`pharmaci_staging_postgres_data` is a different volume from `pharma_ci_postgres_data`, the two
databases are physically separate. The shared `docker-compose.yml` is parameterized so host ports
come from env vars (defaults = production's values); staging overrides them in its own `.env`.
