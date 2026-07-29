# SOP — Build and Ship

The step-by-step runbook: pick up work → test → commit → staging → production → rollback.
Follow it top to bottom. `CONTRIBUTING.md` explains *why* the rules are what they are;
this document is *what to type*.

**Tags:** `[DEV]` = your laptop · `[STG]` = staging on the VPS · `[PRD]` = production on the VPS.

---

## 0. The two facts that shape everything

**1. Your laptop cannot run the application stack.** Not "slowly" — it structurally
cannot. Docker Desktop is broken and the no-admin fallback engine does not translate
Windows bind-mount paths, so `api`, `celery_worker` and both live workers **cannot even be
created**:

```
invalid volume specification: 'C:\...\TEMPLATES:/app/templates:ro'
```

Three further consequences, all verified on this machine:

- `docker compose up` **hangs forever** — every app service waits on `depends_on:
  service_healthy` for postgres/redis, whose healthchecks are exec-based and have failed
  ~1,990 times consecutively. (`pharma_ci-init-1` is sitting at `Status=created,
  StartedAt=0001-01-01` — on-disk proof this already happened.)
- **`docker exec` into postgres returns exit 0 for literally anything**, including a
  binary that does not exist. So **`docker exec ... pg_dump > backup.sql` writes an empty
  file and reports success.** Never take a backup from this laptop.
- **Attached stdout is lost.** A test runs and its exit code is correct, but you see no
  output — no failing assertion, no traceback. Only `docker logs` retrieves it.

So: **all stack-dependent testing happens on the VPS staging box.** Web and pure-logic
tests still run locally and are genuinely useful.

**2. Production is on the VPS, not here.** Anything you do on this laptop is safe. The
editor colours now say so (see §1).

---

## 1. Which window am I in?

| Window | Points at | Colour | Open when |
|---|---|---|---|
| **DEV** | `C:\Dikshant\Platform\pharmapulse-ci v5` | 🔵 blue | always — you live here |
| **DEV scratch** | the other local worktrees | 🟩 teal | only for a second parallel branch |
| **STAGING** | `ssh ci-staging` (or Remote-SSH) | 🟠 amber | testing / deploying staging |
| **PRODUCTION** | `ssh ci-prod` terminal | 🔴 red | deploys and incidents only |

> **Cool colours = laptop, nothing can hurt a client. Warm = the VPS, real data.**
> Red used to be this laptop. It isn't any more — red now means the live client system.

The production window is also **editor-read-only** (`files.readonlyInclude`), and staging
does *not* auto-approve Claude Code tool calls. Neither is a security control — both are
there so a reflex keystroke in the wrong window does nothing.

**On the VPS**, the shell prompt tags itself from the working directory, because the two
trees differ by a single word (`/opt/ci-scientists` vs `/opt/ci-scientists-staging`) and a
plain prompt gives no warning at all about which stack a `docker compose down` will hit:

```
 PROD  dikshant@srv1854052:/opt/ci-scientists$          # red background
 STG   dikshant@srv1854052:/opt/ci-scientists-staging$  # amber background
```

Lost? `powershell -File .\Which-Env.ps1` on the laptop. To set or repair a local window's
colour: `powershell -File .\Set-EnvColors.ps1 -Env dev` (or `dev-scratch`). The templates
are tracked in `.vscode/env-themes/`; the applied `.vscode/settings.json` is gitignored, so
each worktree and each machine keeps its own.

---

## 2. Pick up work — `[DEV]`

```powershell
git fetch --prune origin
git switch staging
git pull --ff-only origin staging

git switch -c feat/<yourname>-<slug>     # feat/dikshant-…  or  feat/mohit-…
```

Branch names carry the owner because **one staging box is shared between two people**.
Production hotfix instead? Jump to §8.

---

## 3. Develop and check locally — `[DEV]`

```powershell
# 3a. Frontend — fully works locally
npm run lint          # = tsc --noEmit (there is no ESLint here)
npm run build

# 3b. Python syntax over all ~112 init-chain scripts — needs no dependencies,
#     and catches the error class that otherwise stalls a prod deploy 10 min in
cd pharma_ci
python -m compileall -q app workers crawler scripts tests alembic

# 3c. Logic suite (no database needed). One-time venv on Python 3.11 — the host
#     3.14 cannot install psycopg2-binary==2.9.9 (no wheel for cp314).
py -3.11 -m venv C:\Dikshant\Platform\.venv-ci
C:\Dikshant\Platform\.venv-ci\Scripts\pip install -r requirements-ci.txt
$env:PYTHONPATH="."; $env:SKILLS_DIR="..\skills"
C:\Dikshant\Platform\.venv-ci\Scripts\python tests\run_ci_suite.py
```

Local node is 26; CI and `deploy.sh` pin 22. Local green is advisory — **CI is
authoritative**. For exact parity:

```powershell
docker run --rm -v "${PWD}:/build" -w /build node:22-slim sh -c "npm ci && npx vite build"
```

**Do not attempt on this laptop:** `docker compose up`, `docker compose run … api`,
`ci/phase0_clean_bringup.sh`, or any `pg_dump`. See §0.

**Schema change?** Follow `CONTRIBUTING.md` §3 exactly — alembic is frozen; you write an
idempotent `pharma_ci/scripts/add_*.py` and append it to the **end** of the `init` command
in `pharma_ci/docker-compose.yml`. CI's `policy` job fails a new script that isn't wired
in, and fails any new alembic revision.

---

## 4. Prove it on staging — `[STG]`

Do this **before** the PR if the change touches `pharma_ci/scripts/`, the init chain, or
`DOCS/vm-migration/artifacts/scripts/`. Otherwise do it after merging (§6).

```bash
# from [DEV] first:  git push -u origin feat/<you>-<slug>

ssh ci-staging
/opt/ci/bin/claim.sh status                       # is anyone else using it?
/opt/ci/bin/claim.sh take "feat/<you>-<slug>"     # claim it

# deploy YOUR branch with the in-stack regression gate
BRANCH=feat/<you>-<slug> CI_ENV=staging /opt/ci/bin/deploy.sh --yes --gate

# only if you touched the init chain (~15 min, isolated scratch project)
cd /opt/ci-scientists-staging && bash ci/phase0_clean_bringup.sh

# only if you touched Live Events
cd /opt/ci-scientists-staging/tests/_auto/live_ext && SKIP_UI=1 bash run_all.sh

CI_ENV=staging /opt/ci/bin/health.sh
```

> **`health.sh` exits non-zero on staging by design.** `celery_beat` is deliberately off
> there, so `celery_beat silent for 30m`, `0 celery_beat instances` and usually
> `NO articles in 24h` all report FAIL. **On staging read the PASS/FAIL lines and ignore
> the exit code.** On production the exit code is authoritative and must be 0.

Look at it with your own eyes — `ci-staging` already forwards the port:

```
http://localhost:8001     # log in, load the BC feed, open an article
```

Put staging back and release it:

```bash
BRANCH=staging CI_ENV=staging /opt/ci/bin/deploy.sh --yes
/opt/ci/bin/claim.sh release
```

### Sharing one staging box

There is exactly **one** staging stack and **two** of us. A second one would cost ~1.7 GB
RAM plus another 4.2 GB Ollama model on the box already running production, so we share.

```bash
/opt/ci/bin/claim.sh                       # who has it?
/opt/ci/bin/claim.sh mine "OncLive RSS"    # take it, with a reason
/opt/ci/bin/claim.sh release               # give it back
/opt/ci/bin/claim.sh steal "prod hotfix"   # override an abandoned claim
```

1. **Claim before you deploy or run any in-stack suite.** `deploy.sh` takes a lock, but
   that lock only covers the four minutes of the deploy. The collision that actually costs
   you an afternoon is longer and completely silent: you deploy your branch, spend forty
   minutes clicking through the UI, and midway the other developer deploys *theirs* onto
   the same box. Nothing errors. Your test simply starts describing someone else's code.
2. **Claims expire after 4 hours** (`CI_CLAIM_TTL_HOURS`). An expired claim can be taken
   without argument. A live one needs `steal`, which is deliberately loud.
3. **It is advisory, not a permission.** `claim.sh` cannot stop a deploy and does not try
   to. Its whole job is to make the collision visible *before* it wastes someone's time.
4. **Before releasing:** stop any `celery_beat` you started (it fires production's crawl
   schedule at production's sources from this IP), put staging back on the `staging`
   branch, and leave no scratch project running (`docker compose ls`).

**The deploy lock itself** (separate from the claim, and automatic) is deliberately
*coarse* — one deploy at a time across **both** prod and staging, because they share one
Docker daemon and 8 vCPU and two concurrent builds starve each other. If it is held, your
deploy **waits** up to 15 min (`DEPLOY_LOCK_WAIT`) and then refuses, naming who holds it —
it will not stomp a running deploy. If the holder's process is gone (killed, dropped SSH,
reboot) the next deploy reclaims the lock automatically. The lock lives in
`/var/lib/ci/locks`, **not** `/tmp`: `/tmp` is sticky, so a lock left behind by one of us
could not be cleared by the other, and deploys would wedge for everybody until root
stepped in.

---

## 5. Commit and open the PR — `[DEV]`

```powershell
git add -A
git commit -m "feat(feeds): <what changed and why>"
git push -u origin feat/<you>-<slug>

gh pr create --base staging --fill      # --base staging is MANDATORY
```

`--base staging` matters: the repo's default branch is `main`, so without it `gh` opens
your feature PR **straight against production**.

```powershell
gh pr checks --watch      # web | python | shell | secrets | policy
gh pr merge --squash --delete-branch
```

**A red check means stop.** Branch protection is off (a paid feature we deliberately have
not bought), so GitHub will happily let you merge red. Treat it as a hard gate anyway.

`feat/* → staging` **squashes**. The next hop does not — see §7.

---

## 6. Deploy and verify staging — `[STG]`

```bash
ssh ci-staging
/opt/ci/bin/claim.sh take "staging deploy"
CI_ENV=staging /opt/ci/bin/deploy.sh --yes --gate
CI_ENV=staging /opt/ci/bin/health.sh          # read the lines, not the exit code
/opt/ci/bin/claim.sh release
```

Useful flags: `--no-web` (backend-only, skips the vite build), `--no-build` (config-only),
`--no-pull` (deploy the working tree as-is).

---

## 7. Promote to production

### 7a. Run the pre-flight in §9. Do not skip it.

### 7b. Open the promote PR — `[DEV]`

```powershell
gh pr create --base main --head staging --title "promote: <summary>" \
  --body "<what ships, and what was tested on staging>"
gh pr checks --watch
gh pr merge --merge          # MERGE COMMIT — never --squash at this hop
```

Squashing here mints a new SHA for content already on `staging`. That is exactly how
`main` and `staging` previously forked 23-vs-2 and needed a manual reconcile.

### 7c. Re-align `staging` to `main` — `[DEV]`, every time

```powershell
git fetch --prune origin
git switch staging
git merge --ff-only origin/main
git push origin staging
```

Zero-conflict fast-forward that leaves the two branches byte-identical, so drift becomes a
one-line check.

### 7d. Deploy production — `[PRD]`

Either of us — both have full production access (as of 2026-07-29). Still confirm with
each other before running it; "who can" isn't the same as "deploy without a heads-up."

```bash
ssh ci-prod
CI_ENV=prod /opt/ci/bin/deploy.sh --yes
CI_ENV=prod /opt/ci/bin/health.sh       # must print ALL CHECKS PASSED and exit 0
```

No `--gate` on production: the suite already ran on staging, and running test code against
live client data is not something to do casually.

The deploy takes a pre-deploy backup (**and refuses to proceed if it fails**), pulls
`main`, prints any schema-affecting diff, builds the frontend, runs the ~112-script init
chain (~10 min), starts the app tier, health-polls, and tags `prod-<UTC>`. **Note that
tag — it is your rollback handle.**

Then check in a browser: **https://app.ci-scientists.com** — log in, BC feed loads, open an
article, one alert renders.

---

## 8. Hotfix — production is broken right now

```powershell
# [DEV]
git fetch --prune origin
git switch main && git pull --ff-only origin main
git switch -c hotfix/<slug>
#   smallest possible change. NEVER a schema change in a hotfix.
git push -u origin hotfix/<slug>
gh pr create --base main --fill
gh pr checks --watch
gh pr merge --merge --delete-branch
```

```bash
# [PRD]
CI_ENV=prod /opt/ci/bin/deploy.sh --yes
CI_ENV=prod /opt/ci/bin/health.sh
```

**Then, in the same sitting — not optional:**

```powershell
# [DEV] back-merge so staging doesn't fall behind production
git switch staging && git pull --ff-only origin staging
git merge origin/main
git push origin staging
```

Skipping the back-merge is the single most common way these branches fork.

---

## 9. Pre-flight — "am I about to break production?"

Eight checks. All `[DEV]` unless noted.

**1. `main` and `staging` agree.**
```powershell
git fetch --prune origin
git diff --stat origin/staging origin/main      # MUST be empty
git log origin/staging..origin/main --oneline   # only merge commits you recognise
```
Anything unexpected on `main` means someone pushed directly. Nothing prevents that.

**2. The exact code shipping passed the gate on staging.** `[STG]`
```bash
cat /var/log/ci-staging/deployed.sha
```
Must match `origin/staging`'s tip — **and that deploy must have used `--gate`**. A staging
deploy without it proves the stack starts, not that it works.

**3. CI is green on `main`.**
```powershell
gh run list --branch main --limit 1
```

**4. You have personally read the schema diff.**
```powershell
git diff <deployed-prod-sha>..origin/main -- pharma_ci/scripts/ pharma_ci/alembic/versions/ |
  Select-String -Pattern "DROP|TRUNCATE|DELETE FROM"
```
`--yes` **suppresses** the interactive schema prompt, so this manual read is the only
remaining gate on destructive DDL.

**5. If `DOCS/vm-migration/artifacts/scripts/` changed, install it BEFORE deploying.** `[PRD]`
```bash
cd /opt/ci-scientists && git fetch --prune origin && git checkout main && git pull --ff-only
sudo install -m 0755 -o dikshant -g dikshant \
  /opt/ci-scientists/DOCS/vm-migration/artifacts/scripts/*.sh /opt/ci/bin/
```
Order matters — the deploy uses the *installed* copy. Install afterwards and the old
script silently ran this time.

**6. Backups are real.** `--skip-backup` is not on your command line, and the last
production `health.sh` showed a fresh backup in `/var/backups/ci` (**not**
`/var/backups/ci-staging`).

**7. Nobody is mid-deploy.** `claim.sh status`, and the deploy lock is free.

**8. It is not 6pm on a Friday**, and you have 30 uninterrupted minutes — the init chain
alone is ~10.

---

## 10. Rollback — the deploy was wrong

```bash
# [PRD]
git -C /opt/ci-scientists tag -l 'prod-*' | tail -5     # pick the last good one
BRANCH=prod-20260727T1400Z CI_ENV=prod /opt/ci/bin/deploy.sh --yes
CI_ENV=prod /opt/ci/bin/health.sh
```

Three things people get wrong:

1. **This rolls back CODE, not DATA.** If the bad deploy's init chain ran destructive DDL,
   redeploying the old tag will not un-drop a column. That case needs `restore.sh` from the
   pre-deploy backup instead.
2. **Also revert on GitHub**, or the next deploy silently re-ships the bad commit:
   ```powershell
   git switch main && git pull --ff-only origin main
   git revert -m 1 <the-promote-merge-sha>
   git push origin main
   git switch staging && git merge origin/main && git push origin staging
   ```
3. **If the deploy lock is stuck**, confirm nothing is actually running first:
   ```bash
   pgrep -af deploy.sh || rm -rf /var/lib/ci/locks/deploy.lock.d
   ```

---

## Quick reference

| I want to… | Where | Command |
|---|---|---|
| check frontend | `[DEV]` | `npm run lint && npm run build` |
| check python syntax | `[DEV]` | `cd pharma_ci && python -m compileall -q app workers crawler scripts tests alembic` |
| run logic tests | `[DEV]` | `PYTHONPATH=. python tests/run_ci_suite.py` (3.11 venv) |
| run in-stack tests | `[STG]` | `CI_ENV=staging /opt/ci/bin/deploy.sh --yes --gate` |
| one test in-stack | `[STG]` | `cd /opt/ci-scientists-staging/pharma_ci && docker compose run --rm --no-deps api python tests/test_<x>.py` |
| see staging UI | `[DEV]` | `ssh ci-staging` then `http://localhost:8001` |
| deploy staging | `[STG]` | `CI_ENV=staging /opt/ci/bin/deploy.sh --yes --gate` |
| deploy production | `[PRD]` | `CI_ENV=prod /opt/ci/bin/deploy.sh --yes` |
| check health | either | `CI_ENV=<env> /opt/ci/bin/health.sh` |
| roll back | `[PRD]` | `BRANCH=<prod-tag> CI_ENV=prod /opt/ci/bin/deploy.sh --yes` |
| who has staging | `[STG]` | `/opt/ci/bin/claim.sh status` |
| **investigate a problem** | either | `CI_ENV=<env> /opt/ci/bin/diag.sh` — read-only, changes nothing |
| investigate, deeper logs | either | `CI_ENV=<env> /opt/ci/bin/diag.sh --logs 500 --service api` |
| capture a report to share | either | `CI_ENV=<env> /opt/ci/bin/diag.sh --save` (writes `600` to `/tmp`) |
