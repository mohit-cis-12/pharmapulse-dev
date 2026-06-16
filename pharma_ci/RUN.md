# Running the CI Scientists backend

The backend is a multi-service system (PostgreSQL + pgvector + TimescaleDB,
Redis, MinIO, FastAPI, Celery). It runs entirely in Docker — you do **not**
install Python, Postgres or anything else on the host for the backend.

## Prerequisites

1. Install **Docker Desktop for Windows** and start it (it enables the WSL2
   backend during install; a reboot is usually required).
2. Verify both commands work:
   ```
   docker --version
   docker compose version
   ```
   Modern Docker uses `docker compose` (with a space). The old hyphenated
   `docker-compose` binary is no longer shipped.

## One-time setup

From the `pharma_ci/` directory:
```
copy .env.example .env
```
The `.env` file uses Docker service names (`postgres`, `redis`, `minio`) as
hostnames — that is correct, because the services talk to each other over the
Compose network. Do not change them to `localhost`.

## Start everything

```
cd pharma_ci
docker compose up -d --build
```
This builds the application image, starts all services, and runs a one-shot
`init` service that applies the database migration and seeds 1000 sources +
18 priority-rule weights. The seed scripts are idempotent, so it is safe for
`init` to run again on every `up`.

> The first build downloads images and installs Python packages — it can take
> several minutes. If a flaky connection interrupts it, just run the command
> again; Docker resumes from where it left off.

> **If the build fails with `exit code: 1`** and no visible error message, run
> this to see which package failed:
> ```
> docker compose build --no-cache --progress=plain 2>&1 | more
> ```

Check status:
```
docker compose ps          # init should show "Exited (0)"; everything else "running"
docker compose logs init   # shows the migration + seed output
```

## Verify

```
curl http://localhost:8000/health              # db / redis / s3 all "connected"
curl http://localhost:8000/sources/stats/summary
curl http://localhost:8000/dashboard/stats
```
Open the API docs at <http://localhost:8000/docs>.
MinIO console: <http://localhost:9001> · Flower (Celery): <http://localhost:5555>

## Use the unified app

Start the frontend from the repo root:
```
npm run dev
```
or run **`Launch CI Scientists.bat`** (or **`Start-Staging.ps1`**), which brings up
the Docker stack and opens the web app. In the app sidebar, click **CI Pipeline**
to reach the dashboard.

## Common commands

```
docker compose logs -f api          # tail the API logs
docker compose logs -f celery_worker
docker compose restart api
docker compose down                 # stop everything (keeps data)
docker compose down -v              # stop and DELETE all data (fresh start)
```

## Trigger a crawl (optional)

The dashboard shows empty articles/alerts until the pipeline actually runs.
Celery Beat dispatches crawls automatically every 30 minutes; to trigger one
immediately:
```
docker compose exec celery_worker celery -A workers.celery_app call workers.crawl_tasks.dispatch_crawl_batch
```
Note: the filter / enrichment stages currently use heuristic stand-ins, not
real LLM calls — see the project notes for what is still mocked.
