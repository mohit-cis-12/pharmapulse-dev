# CI Scientists Platform — how we work now

**Purpose of this file:** you (Dikshant) can read this to re-explain the setup to Mohit, or
to answer his questions without having to remember every detail. It covers what moved to
the VPS, how GitHub is used, how each of you contributes, what the limits are, what could
go wrong, and the traps that already cost real time so nobody repeats them.

This is a **reference and teaching document**, not a step-by-step you follow top to bottom
every time. The day-to-day runbook is [SOP-BUILD-AND-SHIP.md](SOP-BUILD-AND-SHIP.md) — the
exact commands, in order. The ground rules are [CONTRIBUTING.md](CONTRIBUTING.md) — short,
on purpose. Read this file for the *why* and the *what could go wrong*; use those two for
the *what to type*.

**How to use this file when Mohit asks something:** jump straight to §19, the FAQ, or §21,
the troubleshooting table — both are organised by the kind of question, so you can find an
answer fast mid-conversation instead of reading this whole document live. Everything before
§19 is the background that makes those answers make sense, worth reading once, properly.

---

## 0. What this platform actually does, in one paragraph

Before any of the mechanics below make sense, it helps to know what the thing you're both
working on actually is. This is a **pharmaceutical intelligence platform** — it continuously
watches a large number of external sources (news sites, clinical trial registries, regulator
filings, conference feeds, expert call recordings) for anything relevant to specific disease
areas the client cares about (breast cancer and related indications, among others), pulls
that content in, filters it for genuine relevance, organises it into feeds, and surfaces it
through a web app so the client's team can track developments — trial results, regulatory
milestones, competitor moves — without manually monitoring dozens of sources themselves.
There's also a "Live Events" feature that captures and transcribes live calls (earnings
calls, expert interviews) into structured notes. None of that changes *how* you work with
git and the VPS — but it's worth knowing what's actually running when you look at "the
BC feed" or "a source" in conversation, rather than those being abstract technical nouns.

---

## 1. Why we moved to a VPS — the full story, not just the headline

The platform used to run entirely on this laptop, inside Docker Desktop. Three separate
problems made that untenable the moment a second person needed to be involved:

1. **One machine was production.** The live app was whatever containers happened to be
   running on this laptop at the time. If the laptop slept, restarted, lost power, or
   simply had its network drop, the *product* went down — not because of a bug, but
   because a laptop is not a server.
2. **Docker Desktop itself was broken here** by a conflict with the antivirus software
   (Seqrite), which blocked the normal Docker engine from starting. Everything was running
   through an unofficial, manually-assembled fallback engine as a workaround. It worked,
   but it was fragile and specific to this one machine's exact state.
3. **A second developer had no way to contribute.** Code lived in a local git repo with no
   remote anyone else could reach, credentials were scattered across local files, and the
   only way to see the running app was to be sitting at this laptop.

We rented a Hostinger VPS (a rented Linux server, always-on, in a real data centre), moved
the **entire** Docker stack there — twice, once for production and once for staging — and
restructured the whole workflow around GitHub so that:

- the app runs on real, dedicated server hardware, not a laptop
- both of you can reach it and contribute, from your own machines, independently
- there's a real audit trail (git history) of every change, by whom, and why
- production and "a safe place to test" are two different, physically separate copies

**The laptop's job changed from "runs the app" to "writes the code."** That's the single
biggest mental shift, and most confusion traces back to forgetting it.

---

## 2. The three places code can be — and what each one actually contains

| Place | What it is | Who can act on it | Can it reach a customer? | Has real data? |
|---|---|---|---|---|
| **Your laptop** | Where code is written and edited | You, Mohit (his own machine) | No — cannot even run the Docker stack | No |
| **Staging** (on the VPS) | A full second copy of the app, for testing | You and Mohit both | No — private URL, not the public one | A separate database — see §2a |
| **Production** (on the VPS) | The live app | **Both of you** (as of 2026-07-29 — see §6) | Yes — `https://app.ci-scientists.com` | Yes, the real thing |

Mohit's laptop is his own **development** environment — same rules apply to him as to you:
he writes code there, he cannot run the full stack there, he pushes to GitHub to get
anything onto a server.

Neither of you **edits code directly on the VPS.** This is worth over-explaining because
it's the single most common instinct to break: if you SSH into staging and it looks like a
normal Linux folder full of Python and JavaScript files, the temptation is to just open one
and fix a typo right there. Don't. Any change made that way:
- is invisible to git, so it isn't reviewed, isn't in the history, and isn't on GitHub
- **gets silently overwritten the next time either of you deploys**, because deploying
  means "pull whatever is on the branch from GitHub" — your on-server edit isn't on the
  branch, so it vanishes with no warning
- can't be replicated to production even if it worked, because production doesn't know it
  exists

The only path for a code change to reach either server is: **edit locally → commit → push
to GitHub → merge via PR → deploy pulls it down.** Every time, no shortcuts.

### 2a. Does staging see real customer data?

Staging has **its own separate database** — it is not a live mirror of production and does
not update in real time from it. It gets its data from an actual run of the same scraping
and ingestion pipeline as production (so the *shape* of the data is realistic), refreshed
periodically, not continuously. If you need genuinely current production data to debug
something, say so explicitly — that's a deliberate, occasional action (a database
clone/restore), not something that happens automatically, and it's worth confirming with
Dikshant before doing it, since it involves handling a copy of real data.

### 2b. Why the stack can't run on this laptop — the full technical reason, not just "trust me"

This isn't vague slowness — it's three independent, structural failures, each one enough on
its own to block real use:

1. **Path translation.** Docker on Windows needs to translate a Windows-style path like
   `C:\Dikshant\Platform\...` into something the Linux containers understand. The version
   of Docker running here (the fallback engine, see §1) doesn't do this translation
   correctly for certain volume mounts, so containers that need to mount a folder
   (`api`, `celery_worker`, and both live-transcription workers) fail to even be **created**
   — not "fail to start," fail to exist. The exact error is:
   ```
   invalid volume specification: 'C:\...\TEMPLATES:/app/templates:ro'
   ```
2. **Startup hangs forever, waiting on a health check that will never pass.**
   `docker compose up` waits for each container to report itself healthy before starting
   the next one that depends on it. On this laptop, the database and cache containers'
   health checks are the kind that run a command *inside* the container to test it — and
   because of problem #3 below, those checks fail every single time (thousands of
   consecutive failures observed), so nothing that depends on them ever starts. It looks
   frozen; it's actually correctly waiting for something that structurally cannot happen.
3. **Commands run *inside* a container silently do nothing and report success.** This is
   the most dangerous of the three, because it doesn't look broken. On this laptop, telling
   Docker to run a command inside a container — even a command that doesn't exist — returns
   "success, exit code 0" without actually running anything or producing an error. This was
   directly confirmed: a database backup command taken this way returned success and
   produced a real file of the expected size, but the file was empty of usable content.
   **Never trust a backup, test result, or any in-container command run from this laptop.**

None of these three things happen on the VPS — it's a normal Linux machine running a
normal, correctly-installed Docker, where `docker exec` behaves the way it's supposed to.
This is **100% specific to this one Windows laptop's Docker setup**, not a property of
Docker in general, and not something Mohit needs to worry about differently on his own
machine (though if he's also on Windows, it's worth him running `.\Which-Env.ps1` once, out
of curiosity, to see what it reports).

---

## 3. Version control — how it's controlled, in depth

We use **git** for every code change, hosted on **GitHub**, in a private repository.

### 3a. The three kinds of branches, and exactly what each one is for

| Branch | What it represents | Who pushes to it directly | Deploys to | Lifetime |
|---|---|---|---|---|
| `main` | The exact code currently running in **production** | Nobody — only via a reviewed PR from `staging` | Production (manually, by either of you) | Permanent |
| `staging` | The exact code currently running on the **staging** copy | Nobody — only via a reviewed PR from a feature branch | Staging (manually, by either of you) | Permanent |
| `feat/<name>-<what>` | One person's work in progress on one specific change | Whoever created it | Nowhere directly | Temporary — deleted after merging |
| `hotfix/<slug>` | An urgent production fix, branched off `main` directly | Whoever created it | Production, after merging to `main` | Temporary — deleted after merging, and back-merged into `staging` the same sitting |

Think of it as three concentric circles of trust: a feature branch is one person's rough
draft, `staging` is "the team believes this is ready to look at," and `main` is "this is
what customers are using right now." Code moves outward through that sequence one PR at a
time, never sideways, never backward without a deliberate rollback.

Branch names always carry the owner's name — `feat/dikshant-fix-source-scraping`,
`feat/mohit-onclive-feed` — specifically because **one staging box is shared between two
people** (§6c), and it needs to be obvious at a glance whose work is currently deployed
there.

### 3b. Why we don't just both edit `staging` directly

If you and Mohit both worked straight on `staging`:
- your changes could be overwritten by each other's with **no record that it happened** —
  git would just show the last person's version, silently
- there'd be no point where either of you could look at the *diff* before it became real —
  review happens on a PR, and a PR needs two different branches to compare
- if something broke, there'd be no clean way to tell which of ten intermixed changes
  caused it

A feature branch fixes all three: it isolates your work until you say it's ready, it gives
a reviewable diff, and it gives a clean unit to blame or revert if something goes wrong.

### 3c. Squash merge vs. merge commit — a real rule, with a real story behind it

This is one detail that looks like arbitrary style preference but genuinely isn't, and it's
worth explaining properly because getting it backward is exactly what caused a real problem
before this system was formalised.

- **`feat/* → staging` always uses a squash merge.** All of a feature branch's individual
  commits get collapsed into one clean commit on `staging`. This keeps `staging`'s history
  readable — one entry per feature, not fifteen "wip" and "fix typo" commits.
- **`staging → main` always uses a merge commit — never a squash.** This one is not a style
  choice. If you squashed here too, git would mint a brand-new commit ID for content that
  already exists, byte-for-byte, on `staging`. That means git can no longer see that `main`
  is "staging, but earlier" — the two histories look unrelated even though the code is
  identical. **This exact thing happened once already**, before this rule was written down:
  `main` and `staging` drifted apart by 23 commits on one side and 2 on the other, with no
  clean way to tell what was actually different between them, and it had to be untangled by
  hand. Using a merge commit for this one specific hop keeps that relationship provably
  intact — a single command can always confirm `main` is a clean ancestor of `staging`.

**The practical version to remember:** when merging a feature into `staging`, use the
default (squash). When promoting `staging` into `main`, deliberately choose "merge" as the
method, not squash, even though it produces a slightly messier-looking history — that mess
is the point, because it's provably accurate.

### 3d. The repository itself

- **Host:** GitHub, account `dikshantb-ciscientists`
- **Repo name:** `pharmapulse-ci-platform` — **private** (not visible to the public internet
  at all; only people explicitly added can see it)
- **Default branch:** `main`
- **Branch protection: not enabled.** GitHub can be configured to technically *refuse* a
  direct push to `main`/`staging` and *require* a passing CI run and an approval before a
  PR can be merged — but that's a paid feature on private repositories, and we decided not
  to pay for it yet. This is an honest, deliberate trade-off, not an oversight:
  - **What this means in practice:** the "always use a feature branch and a PR" rule above
    is a **team agreement enforced by both of you following it**, not something GitHub will
    stop you from breaking. You *can* technically `git push origin main` directly right
    now, and GitHub will accept it with no warning, no prompt, no rejection.
  - **What still happens regardless:** every push still triggers CI, still shows up in the
    commit history with your name on it, and can still be reverted. The *safety net* just
    isn't automatic — it's "we agreed not to," not "the system won't let us."
  - `CODEOWNERS` is configured so every PR **auto-requests** a review from Dikshant. It's a
    reminder and a paper trail, not an enforcement — the merge button works with zero
    approvals.

---

## 4. How GitHub actually works — from first principles

If Mohit hasn't used GitHub much day-to-day (as opposed to knowing roughly what it is),
this is the mental model to build from scratch:

1. **The repository ("repo")** is the single source of truth for every file in the project
   — code, docs, configuration. Think of it like a shared folder, except every single
   change to it is a permanent, timestamped, attributed entry in a timeline that can never
   be silently altered.
2. **A commit** is one saved snapshot: "here is exactly what changed, and here's a short
   message explaining why." Commits are cheap — make many small ones, not one giant one.
3. **A branch** is a named, independent line of commits, starting from some point in the
   history and diverging from there. Two branches can have completely different content in
   the same file, and that's fine — they don't collide until someone deliberately merges
   one into the other.
4. **`git clone`** downloads the entire repo — every file, every branch, the whole history
   — onto your own machine, once. After that, you work locally and periodically sync.
5. **`git pull`** brings down changes other people have pushed since you last checked.
   **`git push`** sends your committed changes up to GitHub.
6. **A Pull Request (PR)** is a formal request: "please merge my branch into that other
   branch." It's not a technical git concept — it's a GitHub feature layered on top — but
   it's where the real value is: it shows the complete diff, automatically runs every CI
   check, lets someone comment on specific lines, and only becomes a merge when someone
   (usually the author, here) actively clicks merge.
7. **CI (Continuous Integration)** — automated checks that run on GitHub's own servers,
   completely independent of anyone's laptop, every single time a PR is opened or updated.
   Because it runs somewhere neutral, "it works on my machine" stops being a valid excuse —
   if CI is green, it's genuinely green for everyone.
8. **Merging** takes the finished PR and actually applies those commits onto the target
   branch. After merging, the feature branch has done its job and gets deleted — its
   commits live on forever inside `staging`'s history, the branch name itself just isn't
   needed anymore.

### 4a. Some further git vocabulary worth knowing, even if rarely used here

- **`fetch` vs. `pull`.** `git fetch` downloads what's changed on GitHub *without* touching
  your current files — it just updates git's knowledge of what's out there. `git pull` does
  a fetch *and then* immediately merges those changes into whatever branch you're currently
  on. When in doubt, `fetch` first and look, then decide.
- **`stash`.** If you have uncommitted changes and need to switch branches or pull without
  committing yet, `git stash` temporarily puts your changes aside (like a clipboard), lets
  you do the other thing, and `git stash pop` brings them back. Handy for "wait, I need to
  quickly check something on another branch."
- **`rebase` and `cherry-pick`** exist in git generally but are **deliberately not part of
  our workflow** — we always merge, never rebase, to keep history honest and avoid rewriting
  commits that might already be shared with the other person. If either of these terms comes
  up, the answer here is simply "we don't use that one."
- **A tag** is a fixed, named pointer to one specific commit, used here for marking exactly
  what was deployed to production at a given time (see §16 on rollback) — for example
  `prod-20260728T1400Z`. Unlike a branch, a tag doesn't move forward as new commits land.

### 4b. What our CI actually checks, in detail

Every PR triggers five independent jobs, run in parallel on GitHub's servers:

| Job | What it does | Roughly how long |
|---|---|---|
| `web` | Lints the frontend code for style/error issues (a TypeScript type-check, not a traditional linter — see §8c), then does a full production build to confirm it compiles | ~40–50s |
| `python` | Syntax-checks every script involved in starting the backend (the roughly 112-script initialisation chain — see §8b), then runs the fast logic test suite (no database needed) | ~30–35s |
| `shell` | Runs `shellcheck` (a linter for shell scripts) over every `.sh` file, catching quoting bugs and other classic shell mistakes | ~10s |
| `secrets` | Runs `gitleaks`, which scans the entire diff for anything that looks like a leaked password, API key, or private key, and fails the build if it finds one | ~8s |
| `policy` | Project-specific rule checks — meaningfully active mainly on a `staging → main` promote PR, checking things like "does a new schema script actually get wired into the init chain" | ~10s |

All five must show a green checkmark before you should merge. **GitHub does not force this
(§3d)** — merging with a red check is technically possible, but it means you are
consciously choosing to skip a safety check, and it should be rare and deliberate, never
a habit. Treat a red check as a hard stop even though the platform itself won't enforce it.

If one fails: click into that specific check on GitHub, read the log — it names the exact
line and the exact error. Fix it locally, commit, push to the same branch (no need to open
a new PR), and CI reruns automatically within a minute or two.

---

## 5. How you (Dikshant) contribute — the full loop

```powershell
# 1. Start a branch, off the CURRENT staging (not an old copy you had lying around)
git fetch --prune origin
git switch staging
git pull --ff-only origin staging
git switch -c feat/dikshant-<what-you're-doing>

# 2. Edit code in this laptop's VS Code window (the blue "DEV" one)

# 3. Check it locally before pushing — catch problems before CI does
cd pharma_ci
npm run lint && npm run build                        # frontend
python -m compileall -q app workers crawler scripts tests alembic    # syntax
PYTHONPATH=. python tests/run_ci_suite.py            # logic suite (3.11 venv)

# 4. Commit and push
git add -A
git commit -m "feat(feeds): explain WHY, not just what"
git push -u origin feat/dikshant-<what-you're-doing>

# 5. Open a PR into staging — --base staging is MANDATORY,
#    because the repo's default branch is main, not staging
gh pr create --base staging --fill

# 6. Wait for the 5 CI checks to go green, then squash-merge
gh pr checks --watch
gh pr merge --squash --delete-branch

# 7. Deploy YOUR change to staging and look at it with your own eyes
#    (full commands in SOP-BUILD-AND-SHIP.md §4 and §6)

# 8. When it's proven on staging, open a SECOND pr: staging -> main
#    This is the "promote to production" step — see §7 below.
#    It uses a MERGE commit, not squash (§3c), and needs your
#    explicit confirmation every time, no exceptions.
```

**As of 2026-07-29, both of you have full production access** (§6) — so "step 8" above is no
longer gated by who has the credentials. It's still gated by judgement: **always tell the
other person before an actual production deploy**, the same way you'd want to know if they
were about to do one. Nothing technical enforces that courtesy any more than `claim.sh`
technically enforces itself for staging (§6c) — it works because you both actually do it.

---

## 6. How Mohit contributes — the full loop, now including production

**Until 2026-07-29, Mohit's account was deliberately staging-only** — no production
credentials, no filesystem access to production's secrets, and `deploy.sh` refused if he
ever pointed it at production. That boundary has been lifted: **Mohit now has the exact
same production access as Dikshant does.** Concretely, he:

- has his own laptop, running his own clone of the exact same GitHub repository
- has an SSH login to the VPS as the Linux user `mohit`, now in **both** the `staging-ops`
  and `prod-ops` groups on the server, plus `sudo` and `docker`
- **can** read production's environment file, write to the production folder, run
  `deploy.sh` pointed at production, and roll production back — the exact same capability
  Dikshant has, not a restricted subset of it
- branches off `staging` exactly like you for normal feature work, and — now — can also
  branch off `main` for a hotfix, open the `staging → main` promote PR, and deploy
  production himself, exactly as described in §5 and §7 of the SOP

```powershell
git clone https://github.com/dikshantb-ciscientists/pharmapulse-ci-platform.git
git switch staging
git switch -c feat/mohit-<what-he's-doing>
# ...edits, commits, pushes...
gh pr create --base staging --fill
gh pr checks --watch
gh pr merge --squash --delete-branch
```

He deploys and tests on staging exactly as you do. He can now also open the
`staging → main` PR and deploy production himself, using a merge commit (§3c) and following
the same eight-point pre-flight (SOP §9) either of you would follow.

**Why this changed:** you decided he's a full teammate, not a staging-only tester, and
asked for parity — recorded here, 2026-07-29, so a future reader knows this was a
deliberate decision, not something that crept in by accident.

### 6a. What actually stops a mistake, now that both of you can deploy production?

With two people holding full credentials, the safety net is no longer "only one person
physically can" — it's the same set of guardrails either of you relies on individually:
`deploy.sh` still refuses if the environment's `COMPOSE_PROJECT_NAME` doesn't match what
was asked for (catches a typo'd `CI_ENV`, not just a role boundary), the deploy lock still
stops two deploys landing at once, a pre-deploy backup is still taken automatically and the
deploy still refuses to proceed if it fails, and the eight-point pre-flight (SOP §9) still
applies to whoever is about to promote to production. None of those checks ever cared who
was running them — they're being asked to do more work now that "who" doesn't narrow things
down on its own.

### 6b. Docker group access — an existing caveat that now matters slightly differently

Mohit's account has been in the `docker` group since he was set up for staging, because
running and testing the stack genuinely requires it. On Linux, `docker` group membership is
close to root-equivalent, since a container can be told to mount and read anything on the
host. Previously this was called out as an honest caveat around the *staging-only*
boundary specifically (§7 used to note it as a theoretical way around the file-permission
wall blocking production). Now that he has legitimate, granted access to production
anyway, that specific caveat is moot for him — it's no longer a workaround to anything,
since the front door is open. It's still worth knowing in general terms: anyone with
`docker` group membership on this box has effectively root-equivalent power over
*everything* on it, both environments, which is simply the nature of that group on Linux.

### 6c. Sharing one staging box — AND now sharing production deploys too

There is only **one** staging environment, and two of you. If you both deploy to it at the
same time, whoever deploys second **silently overwrites** what the first person was
testing — no error, no warning, the box just starts running the newer branch and the first
person's testing session is quietly invalidated. This is solved two ways, at two different
layers:

1. **The deploy lock** (automatic, technical). The deploy script itself refuses to let two
   deploys run at the same moment — if you're both deploying at literally the same second,
   the second one waits (up to 15 minutes) and then tells you exactly who's holding the
   lock, rather than clobbering silently. This protects the few minutes *of the deploy
   itself* — both production and staging share one Docker daemon and a limited number of
   CPU cores, so two builds running at once would starve each other regardless. **This lock
   is deliberately shared across both environments** — one deploy at a time, period, whether
   it's a staging test or a production promote — so it already protects against the two of
   you literally deploying at the same instant, prod or staging, without either of you doing
   anything extra.
2. **`claim.sh`** (manual, a courtesy system). The deploy lock does *not* protect the 30–60
   minutes *after* a deploy, while someone is actually clicking around testing it. That's
   what `claim.sh` is for: a shared note saying "I'm using staging right now, testing X,"
   checked before anyone deploys or runs a long test. It cannot physically stop a deploy —
   it's advisory — but it means the collision is *visible* before it costs someone their
   whole testing session, instead of being discovered after the fact.

```bash
/opt/ci/bin/claim.sh                       # who has it right now, and for how long?
/opt/ci/bin/claim.sh mine "OncLive RSS"    # take it, with a reason
/opt/ci/bin/claim.sh release               # give it back the moment you're done
/opt/ci/bin/claim.sh steal "prod hotfix"   # override an abandoned claim — deliberately loud
```

A claim automatically expires after 4 hours even if nobody releases it, so a forgotten
claim can't permanently block the other person — an expired claim can simply be taken
without argument. A *live* claim needs `steal` instead, which is intentionally more visible
and pointed, so it's obvious you knew you were overriding someone.

**`claim.sh` itself is written for staging specifically** (its messages talk about
"staging"), and there is currently no equivalent tool for production, because production
never needed one while only one person could deploy it. **That's worth being explicit
about now:** the honest gap is that nothing *technical* stops both of you from deciding,
independently and at the same time, that now is a good moment to promote to production —
the deploy lock would stop you literally colliding mid-deploy, but it wouldn't stop one of
you redeploying ten minutes after the other one just did, undoing or confusing what the
first person shipped. Until a production equivalent of `claim.sh` exists, the practical fix
is simply: **say out loud (or in whatever chat you use) before you promote to or deploy
production**, the same way `claim.sh` makes staging use visible. This costs one message and
avoids the exact kind of silent collision the rest of this system is built to prevent.

**Before releasing a staging claim:** stop any `celery_beat` you may have manually started
for a specific test (it would otherwise fire production's crawl schedule at production's
real sources, from this same server's IP address, which risks getting that IP rate-limited
or blocked by outside websites), put staging's branch back to `staging` itself, and make
sure no one-off test project is still running.

---

## 7. How we control things — every guardrail, and what it actually stops

| Guardrail | What it prevents | How hard is this lock, really? |
|---|---|---|
| Feature branch → PR → merge (never push directly) | Untracked, unreviewed changes landing on `staging`/`main` | Soft — a team agreement, not enforced by GitHub |
| CI must pass (5 jobs) | Broken code, leaked secrets, lint failures reaching either branch | Soft — merging with red checks is possible, just shouldn't be a habit |
| `deploy.sh` refuses if the environment name doesn't match what's configured at that path | Deploying the wrong branch to the wrong environment, for either of you | **Hard** — a real, coded check |
| Production deploy needs explicit confirmation every time | An accidental or unattended deploy to the live system | **Hard**, by design of the deploy script |
| VS Code windows are colour-coded (blue laptop, amber staging, red production) | Typing a command in the wrong window without noticing which one you're in | Soft — a visual reminder, not a lock |
| The deploy lock (shared across prod and staging) | Two deploys landing at the exact same moment, in either environment | **Hard** — the script itself refuses or waits |
| `claim.sh` | Two people's *staging testing sessions* colliding on the one shared staging box | Soft — advisory only, cannot block a deploy, and has no production equivalent yet (§6c) |
| Deploying always goes through `deploy.sh`, never a raw Docker command | An incomplete deploy silently leaving half the app started and half stopped | **Hard** — the script handles the correct order and waits properly |
| A pre-deploy backup is taken automatically, and the deploy refuses to continue if the backup fails | A bad deploy also destroying the ability to recover | **Hard**, unless deliberately skipped with a flag that should almost never be used |

### The honest limitation, stated plainly (worth reading, not worth worrying about)

**As of 2026-07-29, both of you have identical production access** — this was a deliberate
decision (§6), not an accident, and it changes what "guardrail" even means here. There is no
longer a permissions wall separating one of you from production; the guardrails above are
what stop a *mistake* by either of you, not what stops one specific person from reaching
somewhere they're not supposed to be.

Two things worth being clear-eyed about:

1. **We didn't buy GitHub's branch protection**, so the "always PR, never push directly"
   rule is process, not a technical wall, for both of you equally.
2. **Nothing currently coordinates two people who can both deploy production.** Before
   2026-07-29 this was a non-issue, because only one person physically could. Now it's the
   same kind of collision `claim.sh` exists to prevent for staging (§6c) — just without a
   tool for it yet on production. Until one exists, the practical mitigation is simply
   telling each other before a production deploy.

This is now a **shared responsibility model, not a permissions boundary** — which is a
completely normal, reasonable way for two trusted teammates to operate. The guardrails that
remain (the environment-matching check, the deploy lock, the automatic backup) stop the
thing that actually tends to go wrong on any team, with any number of people who have
access: an honest mistake, a wrong flag, a moment of confusion about which environment
you're targeting. They were never a defence against a determined bad actor, before or
after this change, and that was never the problem they were solving.

---

## 8. What we implement, and exactly where it lives

| Kind of change | Where it's made | Where it's tested |
|---|---|---|
| Backend logic, scraping, feeds | `pharma_ci/app/`, `pharma_ci/workers/`, `pharma_ci/crawler/` | Locally (syntax/unit tests — fast, no database), then staging (the real full stack) |
| Frontend | `pharma_ci/web/` | Locally (`npm run build` — catches compile errors), then staging (the real look and behaviour) |
| Database schema changes | Idempotent scripts in `pharma_ci/scripts/`, see §8a | **Staging only.** Never assume a schema change is safe just because it "looks right" — the laptop cannot run a database to test against, so staging is the *only* place this gets proven before it goes anywhere near production |
| Server/ops scripts (`deploy.sh`, `health.sh`, `claim.sh`, etc.) | `DOCS/vm-migration/artifacts/scripts/` in the repo | Syntax-checked locally (fast, catches typos), then actually exercised for real on staging |
| VS Code / workflow tooling | Repo root (`CLAUDE.md`, `Connect-Vps.ps1`, `Which-Env.ps1`, `Set-EnvColors.ps1`) | N/A — these aren't part of the running app itself, they're the tooling that makes working *on* the app manageable |

### 8a. Database schema changes are genuinely unusual here — read this before touching one

Most projects use a tool called Alembic to manage database schema changes as a numbered
sequence of "migrations." **This project's Alembic setup is deliberately frozen** — there
are exactly three old migrations, and no new ones are added, because the way schema changes
actually get applied here is different: **the schema is created and kept up to date by a
long chain of roughly 112 small, individually idempotent Python scripts**, run in a fixed
order every single time the application starts up (including on every deploy). "Idempotent"
here means safe to run repeatedly — each script checks whether its change already exists
before making it (`ADD COLUMN IF NOT EXISTS`, and similar), so running the same chain for
the hundredth time does nothing if nothing's changed, and does exactly the right thing if
something has.

If a schema change is genuinely needed: a new script gets written following the existing
pattern (there's a template script to copy), it gets added to the *end* of that chain, and
it is very deliberately tested on a **completely fresh, empty database on staging** before
being trusted — not just on top of an existing database that might already have the change
applied from a previous test. This is not something to attempt without walking through it
with Dikshant the first time; it's one of the areas of this project with the most
project-specific convention and the least resemblance to a typical Django/Rails-style
migration workflow. **A destructive change** (dropping a column, dropping a table, deleting
rows) needs its own, separate, explicit conversation before it happens — it is never
something to include casually alongside an unrelated feature, and never something to put in
a hotfix.

### 8b. What "the init chain" means when you hear it mentioned

The roughly 112-script sequence from §8a is often just called "the init chain" in
conversation. It's also why a full deploy takes a meaningful amount of time (roughly ten
minutes) — that whole chain re-runs, checking every single condition, on every deploy, not
just when something new was added.

### 8c. A couple of naming surprises worth knowing about the test/lint setup

- **`npm run lint` doesn't run a traditional linter** — there's no ESLint configured. It
  actually runs the TypeScript compiler in type-checking mode, which catches type errors but
  not style issues. Don't be surprised if it doesn't catch the kind of thing a linter
  usually would; that's expected, not a misconfiguration.
- **There's no `pytest`, and no shared test-configuration file.** Every test in
  `pharma_ci/tests/` is written as a standalone script with its own `main()` function and a
  small hand-rolled checking helper, rather than using a test framework. New tests follow
  that same pattern rather than introducing `pytest` into just one file.
- **There are a large number of `.mjs` files under `tests/`** that look like they use the
  Playwright browser-testing framework, but they're actually standalone scripts that happen
  to *use* Playwright's library, not real Playwright test specs, and some hardcode a
  Windows-specific path. These are considered legacy — don't take them as the pattern to
  follow for anything new.

**A rule worth over-explaining, because it's easy to get backward:** the scripts that
*operate the VPS* (start it, deploy to it, back it up, check its health) are themselves
versioned in this git repository, in `DOCS/vm-migration/artifacts/scripts/`. The copies
that are actually installed and running on the server live at `/opt/ci/bin/` on the VPS
itself. **The repo copy is the source of truth.** If one of these scripts needs a change:
edit it in the repo, go through the normal PR process like any other code change, and then
*reinstall* it onto the server — don't SSH in and hand-edit the live copy directly, for the
exact same reason you don't hand-edit application code on the server (§2): it'll drift
silently out of sync with what's in git, and whoever deploys next will unknowingly be
running the *old* script even though the new one is sitting right there in the repo.

---

## 9. Environments, side by side — the concrete details

| | your laptop | staging | production |
|---|---|---|---|
| host | your own machine | VPS | VPS (same physical machine) |
| path on disk | wherever you cloned it | `/opt/ci-scientists-staging` | `/opt/ci-scientists` |
| project name (see below) | `pharmaci_dev` | `pharmaci_staging` | `pharma_ci` |
| git branch | `feat/*` | `staging` | `main` |
| reachable at | `localhost:8000` | `localhost:8001`, over a private SSH tunnel | `https://app.ci-scientists.com`, public |
| outbound email / chat alerts | blank — nothing sent | blank — nothing sent | live — real notifications go out |
| background job scheduler | your own choice | **off by default** (see §6c) | always running |
| who can deploy here | you, on your own machine | either of you | **either of you** (both full access as of 2026-07-29) |

Staging's ports are deliberately offset from production's so both stacks can coexist,
side by side, on the one physical server without clashing:

| Service | Production port | Staging port |
|---|---|---|
| API / web app | 8000 | 8001 |
| Redis (cache) | 6379 | 6380 |
| MinIO (file storage) | 9000 / 9001 | 9010 / 9011 |
| Flower (background job monitor — see below) | 5555 | 5556 |
| FreshRSS (a feed-reading component) | 8081 | 8082 |

Every one of these ports is bound only to the server itself (`127.0.0.1`), not exposed to
the open internet — staging in particular has **no public address at all**. The only way to
reach it is a private, authenticated tunnel from your own machine:

```bash
ssh -L 8001:localhost:8001 dikshant@200.141.4.3
# then open http://localhost:8001 in a browser, on YOUR machine
```

**What actually keeps the two environments' data separate is the "project name"** in the
table above (`pharma_ci` vs `pharmaci_staging`) — that string is what Docker uses to name
the underlying storage volumes, so a different name means genuinely different, separate
databases and files. This is worth understanding precisely because it cuts both ways: it's
*how* isolation works, and it's also exactly the mechanism by which someone could
accidentally point a stack at a brand-new, empty set of volumes by typing the wrong name —
which would look like "all the data vanished," when what actually happened is a fresh,
empty environment got created next to the real one.

### 9a. What Flower is, since the name gives no clue

Flower is a small web dashboard for watching the background job system (Celery) — you can
see what jobs have run, which are in progress, which failed, and why. It's a genuinely
useful tool for "did my scraping change actually run?"-type questions, reachable at the
ports listed above through the same private tunnel as everything else.

---

## 10. The VPS itself — how we reach it, and how we operate it

We keep a **profile folder** for the server, entirely outside this git repository,
containing everything needed to connect to and operate it: the address, the login
username, the SSH key, and an encrypted copy of the password.

- **Location:** `C:\Dikshant\Platform\vps\hostinger-ci\` (on Dikshant's laptop only)
- **Why it's deliberately outside the repo:** before this system existed, a credential file
  was sitting loose inside a project folder, and that folder later got copied wholesale
  into a shared company drive — meaning the credential was exposed to more people than
  intended, entirely by accident, with no malicious action needed. Keeping credentials in a
  completely separate folder — one that git literally cannot see, and one that isn't
  synced to any cloud drive — means that specific mistake structurally cannot happen again,
  because there's no folder-copy operation that could ever sweep it up.
- **How it's actually used, day to day:** rather than anyone memorising an IP address, a
  username, and a password, you (or an AI assistant helping you) just refer to the server
  by its short name, `hostinger-ci`, and a small helper script (`Connect-Vps.ps1`) reads
  everything it needs from that profile folder automatically.

```powershell
.\Connect-Vps.ps1 -List                        # every server profile that exists
.\Connect-Vps.ps1 -Name hostinger-ci -Info      # its settings, and every known trap on that box
.\Connect-Vps.ps1 -Name hostinger-ci -Test      # is it reachable and healthy right now?
.\Connect-Vps.ps1 -Name hostinger-ci            # open an interactive shell on it
```

- **Password storage:** the account password is encrypted using a Windows feature called
  DPAPI, which ties the encrypted value to *this specific Windows user account, on this
  specific physical machine.* Even if someone copied the whole profile folder onto a
  different computer, the encrypted password inside it would simply fail to decrypt there
  — it's not just "hidden," it's cryptographically bound to this one laptop.

### 10a. What's actually running on the VPS, physically

- **Two full, independent copies of the same 11-container application** — one for
  production, one for staging. Each copy includes: the API server, two background workers
  (one for scraping/processing, one for scheduled jobs), a job scheduler, a database, a
  cache layer, file/object storage, a feed-reading component, and a monitoring dashboard.
- **The production copy** is the one that answers `https://app.ci-scientists.com`.
- **The staging copy** does not have a public address at all — it's only reachable over a
  private, authenticated connection from either of your own machines (an SSH tunnel), never
  from the open internet.
- **A Cloudflare Tunnel** is the mechanism that makes the production URL work without ever
  opening the VPS's network ports directly to the internet — the server reaches *out* to
  Cloudflare, rather than the internet reaching *in* to the server, which is a meaningfully
  safer arrangement.
- One deliberate difference between the two copies: **staging's background job scheduler
  (`celery_beat`) is turned off.** If it ran on both copies simultaneously, every external
  data source would get scraped twice as often as intended, for no benefit, and could get
  the platform's IP rate-limited or blocked by some source websites. This is why staging's
  health check always shows a couple of expected "failures" — see §12 and the FAQ.

---

## 11. Limitations to keep in mind — the honest list

- **This laptop cannot run the app**, full stop. Not a bug to fix — see §2b for the three
  independent reasons why. All real, full-stack testing happens on staging, always.
- **There is exactly one staging environment, shared by two people.** Coordinate with
  `claim.sh` (§6c) before deploying or tying it up with a long test.
- **No branch protection.** The "always PR, never push directly" workflow is enforced by
  habit and mutual agreement, not by GitHub technically refusing a bad push. This is a
  conscious cost-saving decision, not an oversight — see §3d.
- **Both of you can now deploy production, and nothing coordinates that.** Since
  2026-07-29 the access boundary is gone (§6), and `claim.sh` covers staging only — there
  is no production equivalent. The deploy lock stops you colliding *mid-deploy*, but not
  one of you redeploying shortly after the other. Until a tool exists for this, say so
  before you deploy production. See §6c.
- **Anyone in the `docker` group on this server has effectively root-equivalent power over
  both environments.** That's inherent to how Docker works on Linux, applies to both of
  your accounts, and is simply a fact of the setup rather than a specific risk introduced
  by anything here — full explanation in §6b.
- **Production deploys are manual and require explicit confirmation, every single time.**
  There is no "merge to main and it goes live automatically." This is deliberate: the
  moment a human decides to affect real customers should always be a conscious, visible
  moment, never a side effect.
- **The whole platform — both production and staging — runs on one physical server.** If
  that one server has a hardware problem or goes offline, both environments are affected
  simultaneously. There is a backup and restore process (§16), but there is currently no
  second, standby server that could take over automatically.
- **Staging's data is not live production data**, and is not guaranteed to be perfectly
  current — see §2a. Don't assume something you see on staging reflects exactly what's in
  production's database right this second.
- **API keys and paid-service credits are shared, not doubled, by using staging.** Staging
  uses the same categories of external services (AI model APIs, search APIs, etc.) as
  production, and using it does consume real usage/cost on those services, even though it's
  not customer traffic. It's not free to run tests there; it's just cheap and expected. Ask
  before the *first* time you use a given provider's key for something new, since spend caps
  are set per provider and it's worth knowing where the ceiling is.
- **Alembic is frozen; schema changes work differently here than in most projects** —
  see §8a. This trips up anyone with prior experience on a "normal" migration-based project.
- **`dist/` (the built frontend) is a bind mount, not baked into the server's image** —
  a backend-only rebuild does not automatically update the UI a user sees, and vice versa.
  If a change doesn't seem to be showing up after a deploy, this is worth checking before
  assuming the deploy failed.

---

## 12. Things to understand before making changes

1. **Read `CONTRIBUTING.md`** first — the ground rules, kept deliberately short.
2. **Read `SOP-BUILD-AND-SHIP.md`** next — the actual commands, in the actual order, for
   every stage from "I've been assigned a task" through to "this is now safely running in
   production," including the hotfix path for when something's actively broken, and the
   full eight-point pre-flight check before any production deploy.
3. **Always know which window you're in**, because the three environments are colour-coded
   specifically so a glance answers the question instead of a moment of doubt:
   - **Blue** = your laptop. Safe. Nothing here can affect a real customer, ever.
   - **Amber** = staging, reached over Remote-SSH. Real, but not customer-facing. Fine to
     experiment, deploy, and break things here — that's what it's for.
   - **Red** = production. The editor here is deliberately set to **read-only** — you
     shouldn't even be able to accidentally type a character into a file in this window.
4. **`health.sh` intentionally shows some red on staging — this is expected, not a sign
   something's broken.** Because staging's job scheduler is off by design (§10a), any
   health check that depends on "has a scheduled job run recently" will always report red
   there. Read the *specific* lines, not just the overall pass/fail summary — on staging, a
   handful of specific, known checks are supposed to fail. On production, every single
   check must be green, with no exceptions.
5. **Never assume a database change is safe purely because it looks correct.** The laptop
   structurally cannot run a database to test against (§2b) — staging is the *first* place
   any schema change gets proven, not an optional extra step, and it must be tested against
   a genuinely fresh, empty database there, not just an existing one that already has the
   change applied from a previous attempt.
6. **The three secret credential files that used to sit loose in this project have been
   removed.** If you ever see a document reference `Cloudflare.txt`, `DOCS/anthropic api
   key.txt`, or `DOCS/Deepseek api.txt` — those are historical mentions; the files
   themselves are gone. Real secrets now live only in the profile folder (§10) and the
   server's own `.env` files, never loose in the project.
7. **Never run `docker compose down -v`, on either environment, for any reason.** The `-v`
   flag deletes the named storage volumes — on this project, that means the database. There
   is no undo. If you ever see this command suggested somewhere old, treat it as wrong.

---

## 13. Things to keep in mind day-to-day

- Always branch off the **current** `staging` (`git pull` first) — not an old copy sitting
  around from last week, which would mean your PR includes a confusing pile of unrelated
  old changes.
- Write commit messages that explain **why** a change was made, not just what changed — the
  diff already shows what changed; the message is the only place the reasoning survives.
- Before opening a PR, run your own local checks (§5, step 3) — catching an issue yourself
  takes thirty seconds; waiting for CI to tell you takes a couple of minutes plus a context
  switch.
- If a CI check fails, read the *specific* error in the log rather than guessing and
  re-pushing blindly — the failure message almost always names the exact line and reason.
- Claim staging before tying it up for a while (§6c); release it the moment you're done,
  don't let it sit claimed after you've walked away.
- If something is actively broken **in production right now**, that's a **hotfix** — branch
  off `main` directly, not `staging` (see the hotfix section of the SOP). This is the one
  deliberate exception to "always branch off staging," because waiting to route a fix
  through staging first would mean customers stay affected longer than necessary. After a
  hotfix lands, back-merging it into `staging` in the same sitting is not optional — skipping
  that step is the single most common way the two branches have historically drifted apart.
- When genuinely unsure whether something is safe: it almost always means "this isn't ready
  for production yet" — staging exists precisely to answer that question safely, so use it.
- If you're ever about to do something and think "I should probably ask first" — that
  instinct is correct. Asking costs a minute; an avoidable incident costs much more.
- If a diff in a PR shows *every single line* of a file as changed, when you know you only
  touched one line — stop and look closer before assuming a merge conflict. This project's
  line-ending rules (`.gitattributes`) can occasionally produce exactly this appearance when
  a file's line endings get normalised; comparing with the "ignore line-ending differences"
  option usually reveals the change is actually tiny.

---

## 14. What the "code" actually is, at a glance

| Part | What it does |
|---|---|
| `pharma_ci/app/` | The backend application itself: the API, database models, and core business logic |
| `pharma_ci/web/` | The frontend — what a user actually sees and clicks in a browser |
| `pharma_ci/workers/`, `pharma_ci/crawler/` | Background job processing and the source-scraping logic |
| `pharma_ci/scripts/` | One-off and scheduled scripts — scraping sources, building feeds, data fixes, and the schema-change scripts described in §8a |
| `pharma_ci/tests/` | The automated test suite that CI and local checks both run |
| `pharma_ci/.env.dev.example` | The template to copy when setting up your own local `.env` — see §15 |
| `docker-compose.yml` | Defines every one of the containers that together make up "the running app" |
| `DOCS/` | All documentation — including this file, the SOP, `CONTRIBUTING.md`, and the full VPS migration history |
| `DOCS/vm-migration/artifacts/scripts/` | The scripts that operate the VPS itself: deploy, backup, restore, health check, the shared-staging claim tool |
| `DOCS/vm-migration/10-observability-and-runbooks.md` | Deeper, scenario-by-scenario runbooks for specific things going wrong |
| `pharma_ci/RUN.md` | Backend-specific setup and running notes |
| `.github/workflows/ci.yml` | The definition of the 5 automated CI checks described in §4b |
| `CLAUDE.md` | Working notes for an AI coding assistant helping on this project — not application code, and not something that affects the running app |
| `CONTRIBUTING.md` | The short version of the ground rules — read this first, always |

---

## 15. Secrets and environment configuration — what Mohit actually needs, and what he doesn't

Every environment (your laptop, staging, production) has its own `.env` file holding
configuration and credentials, and **these files are never committed to git and never
copied wholesale between environments.** Setting one up locally starts from
`pharma_ci/.env.dev.example` — copy it, then fill in values according to which bucket each
one falls into:

| Bucket | Examples | The rule |
|---|---|---|
| Generate your own, per environment | `AUTH_SECRET_KEY`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Never reuse another environment's value here — if you did, a login session created on your own laptop would, in principle, also be treated as valid on a different environment using the same secret |
| Shared, from the team's password manager | Various AI-model and search-provider API keys | Ask before the *first* time you use one for something new — usage against these keys costs real money, and spending caps are set per provider |
| **Must exactly match** whichever environment you cloned data from | `ENCRYPTION_KEY` | This one deserves its own callout — see immediately below |
| Never copied — leave genuinely blank on your own machine | outbound email/chat settings, the production tunnel token | If these are filled in on your laptop, your local stack could send real alerts to real people, or fire production's schedule from your own machine |

**Why `ENCRYPTION_KEY` specifically is worth extra care:** this key encrypts certain
sensitive columns in the database. If you ever clone data from one environment into
another, the `ENCRYPTION_KEY` in the environment you're copying *into* must be the exact
same value as the one used where the data came *from* — otherwise every encrypted value
becomes permanently unreadable with the new key. The genuinely unpleasant part is that this
doesn't fail immediately or obviously: it fails **later**, the first time something tries
to actually use one of those encrypted values (for example, the first AI-model call that
needs a stored key), producing an error that looks completely unrelated to the real cause.
If something that uses a stored credential starts failing mysteriously right after a data
clone, a mismatched `ENCRYPTION_KEY` is the first thing worth checking, even though nothing
about the error message will point you there directly.

**What Mohit specifically needs:** his own local `.env`, generated per the first bucket
above, and access to the shared provider keys **if and when** his work actually needs to
call one of those services — not by default, and not copied from anywhere, just requested
when actually needed.

---

## 16. Rollback and disaster recovery — what happens when something goes wrong

### 16a. Rolling back a bad production deploy

Every production deploy automatically tags the exact commit that was deployed with a
timestamped name, like `prod-20260728T1400Z`. Rolling back means simply deploying that
previous tag instead of the current branch — the deploy script accepts a specific tag or
branch name to deploy, not just "whatever `main` currently is."

**Three things worth understanding clearly about a rollback, because they're easy to get
wrong in the moment:**

1. **A rollback undoes code, not data.** If the deploy that went wrong included a
   destructive database change (§8a) — say, one that dropped a column — rolling back the
   *code* to the previous tag does not bring that column back. That specific situation
   needs restoring from the pre-deploy backup instead (§16b), which is a different,
   heavier operation.
2. **The bad change also needs to be undone on GitHub itself**, not just on the server —
   otherwise the very next normal deploy will simply re-introduce the exact same bad
   commit, because `main` on GitHub still has it. This means reverting the relevant commit
   on `main` (and then, as always, back-merging that revert into `staging`) in addition to
   redeploying the server.
3. **If the deploy lock ever appears stuck** after an incident, don't assume it's broken —
   first confirm nothing is actually still running before clearing it manually, since
   clearing a lock that's protecting a genuinely active deploy is exactly the kind of
   collision the lock exists to prevent.

### 16b. Backups

Every production deploy takes an automatic backup **before** making any changes, and — this
is important — **the deploy refuses to proceed at all if that backup fails.** This is a
deliberate hard stop: it should never be possible for a deploy to alter the database without
first confirming a safe copy exists. There is a flag that can skip this backup step, and it
exists for narrow, specific situations — it should not appear in a normal deploy command,
and if you ever see it used, it's worth asking why.

Backups for production and for staging are kept in clearly separate locations on the
server, specifically so a real production incident is never accidentally "resolved" by
restoring from what turns out to be a staging backup — worth double-checking which one
you're looking at before restoring anything.

### 16c. What if the whole VPS goes down?

Because both production and staging live on the one physical server, a genuine hardware
failure or provider-level outage affects both simultaneously — there's no automatic
failover to a second machine standing by. Recovery in that scenario means restoring from
the most recent backup onto a new or repaired server. This is a real, if unlikely, scenario
worth both of you being aware of, and it's part of why regular, verified backups matter
even though the day-to-day workflow doesn't touch them directly.

---

## 17. Everything used to build this setup, for reference

- **git** — the version control system underlying everything in §3–4
- **GitHub** — hosts the repository, Pull Requests, and CI
- **GitHub CLI (`gh`)** — the terminal tool used to create/merge PRs and check CI status
  without leaving the command line
- **GitHub Actions** — the service that runs the 5 CI jobs automatically on every PR
- **Docker & Docker Compose** — packages every part of the app into containers and runs
  them together, consistently, on any machine that can run Docker properly
- **SSH** — the secure protocol used for all remote access to the VPS, for both people
- **Cloudflare Tunnel** — exposes the production URL to the public internet without ever
  opening the server's network ports directly
- **PowerShell** (`Connect-Vps.ps1`, `Set-EnvColors.ps1`, `Which-Env.ps1`) — the helper
  scripts that make working across three environments manageable and hard to get wrong,
  from Windows
- **VS Code**, with the **Remote-SSH** extension — for editing code locally, and, when
  necessary, viewing the server's files directly, with colour-coding (§12) so it's always
  visually obvious which environment a given window is pointed at
- **Windows DPAPI** — the encryption mechanism protecting the stored VPS password, tied to
  one specific Windows account on one specific machine (§10)
- **Hostinger** — the company the VPS (the physical/virtual server itself) is rented from
- **Flower** — the web dashboard for watching background job activity (§9a)
- **shellcheck** and **gitleaks** — the tools behind the `shell` and `secrets` CI checks

---

## 18. A short glossary

| Term | Plain-English meaning |
|---|---|
| **VPS** | Virtual Private Server — a rented slice of a real, always-on computer in a data centre, that behaves like your own dedicated Linux machine |
| **repo / repository** | The complete project — all its code, files, and history — as stored in git/GitHub |
| **branch** | An independent, named line of changes that can diverge from the main history without affecting anyone else, until merged |
| **commit** | One saved, named snapshot of a set of changes |
| **push / pull / fetch** | Sending your commits up to GitHub (push) / downloading and merging others' changes (pull) / just downloading git's knowledge of what's changed, without merging anything (fetch) |
| **PR (Pull Request)** | A formal request on GitHub to merge one branch into another, with review and automated checks along the way |
| **merge** | The act of actually applying a PR's commits onto the target branch |
| **squash merge** | Collapsing a branch's many commits into one single commit when merging — used for `feat/* → staging` |
| **merge commit** | Merging while keeping every original commit and history intact — used specifically for `staging → main`, see §3c |
| **tag** | A fixed, named pointer to one exact commit, used here to mark exactly what was deployed to production at a given time |
| **CI (Continuous Integration)** | Automated checks that run on every PR, on GitHub's own servers, independent of anyone's laptop |
| **deploy** | The act of updating a running environment (staging or production) to match a given git branch or tag |
| **staging** | A full, safe, non-customer-facing copy of the app, used to prove a change works before it goes live |
| **production** | The live app that real customers use |
| **container** | One isolated, packaged piece of the running app (e.g., "the API," "the database") managed by Docker |
| **Docker Compose** | The tool/config file that defines and runs all the containers together as one system |
| **SSH** | The secure method used to remotely access and control the VPS from your own machine |
| **DPAPI** | A Windows feature that encrypts a value so it's only readable by one specific Windows account, on one specific machine |
| **`.env` file** | A file holding an environment's secrets/configuration (database passwords, API keys) — never committed to git |
| **hotfix** | An urgent fix branched directly off `main`/production, used only when something is actively broken for customers right now |
| **rollback** | Reverting a live environment back to the previous known-good version after a bad deploy |
| **the init chain** | The roughly 112-script sequence that creates and maintains the database schema on every startup — see §8a–b |
| **idempotent** | Safe to run more than once — running it again when nothing needs to change does nothing, harmlessly |
| **Flower** | The web dashboard for monitoring background job activity — see §9a |
| **`celery_beat`** | The component that fires scheduled background jobs (like periodic source scraping) on a timer |

---

## 19. Questions Mohit is likely to ask — and the honest answers

This section is organised by theme, so you can find the relevant answer quickly, rather
than needing to read the whole document during a conversation.

### Getting started

**"What do I actually need installed on my machine before I start?"**
Git, a code editor (VS Code recommended, since that's what the colour-coding and settings
in §12 are built for), the GitHub CLI (`gh`), and an SSH client (built into Windows,
macOS, and Linux by default — nothing extra to install there). He does **not** need Docker
Desktop installed or working locally, because he'll never run the full stack on his own
machine (§2b) — that's the one piece of relief in an otherwise normal dev setup.

**"Do I need my own GitHub account?"**
Yes — he needs a GitHub account, and it needs to be explicitly added as a collaborator to
the private repository before he can see or clone it. If he tries to clone it and gets
`repository not found` or a 404, that almost always means he hasn't been added yet (or is
logged into the wrong GitHub account) — not a broken setup.

**"How do I get onto the VPS the first time?"**
He'll be given: the server's address, his own Linux username on that server, and either a
password or an SSH key (a key is preferred and more secure — see below). The exact
onboarding steps and what his account can/can't do are recorded for reference in this
project's internal notes; the practical command he'll use every time afterward is simply
`ssh mohit@<the server address>`, or a shorter alias if one's been set up for him.

**"What's an SSH key, and why would I use one instead of just a password?"**
An SSH key is a pair of files: a private one that stays only on his machine and must never
be shared, and a public one that gets installed on the server. It proves who he is without
ever sending a password over the network, and it's harder to accidentally leak than a
password typed into a terminal. If he was sent a public key request, generating it and
sharing only the `.pub` file is the normal, safe thing to do.

**"What if I use a Mac or Linux instead of Windows — does the workflow still apply?"**
Yes, essentially unchanged — git, GitHub, SSH, and VS Code all work the same way across
platforms, and the actual *commands* in the SOP are the same shell commands either way.
The only laptop-specific pieces in this whole document are the reasons the stack can't run
locally on **this particular Windows machine** (§2b) and the PowerShell helper scripts
(`Connect-Vps.ps1` and friends) — those are convenience tools for Windows specifically. On
a Mac or Linux machine, plain `ssh` with a normal `~/.ssh/config` entry does the same job
those scripts do; there's just no equivalent colour-coding script pre-built for those
platforms yet, so setting up an equivalent visual reminder there is worth doing by hand.

### Access and permission errors — the ones that look scary but aren't

**"I got an 'authorization error' or 'permission denied' trying to SSH in — is something
wrong with my account?"**
Not necessarily. There's a specific, known trap here: the server has an *allowlist* of
which usernames are permitted to even attempt an SSH login at all. If a username isn't on
that list, the server refuses the connection attempt **before it even checks whether the
key or password is correct** — and the resulting error looks exactly like "your credentials
are wrong," even when they're perfectly fine. If this happens on day one, before he's fully
been added, that's almost certainly the cause, and it's a five-minute fix on the server
side (adding his username to that list), not a problem with anything he did.

**"SSH keeps failing after a few tries, even though I'm sure the password/key is right."**
There's a security setting on the server that limits how many login attempts are allowed
in one connection before it gives up — and if his SSH program is offering up several
different keys from his machine one after another (which SSH clients sometimes do
automatically), it can burn through that attempt limit before ever trying the *correct* key,
and the connection fails looking like a wrong-credential error. The fix is to tell SSH
explicitly which one key to use for this connection, rather than letting it guess through
all of them.

**"Git says something about 'dubious ownership' when I try to work in the shared staging
folder on the server — what does that mean?"**
This is a real, known message (not a Mohit-specific problem) that git shows when it
notices a folder is owned by a different user than the one currently running the command
— a safety feature to stop one user's git commands from accidentally acting on another
user's files. On a shared server folder like staging, this is expected and has a one-time
fix that's already been applied for exactly this reason; if it reappears, it needs the same
one-line fix run again, not a deeper investigation.

**"`sudo` isn't accepting my password on the server — is my account broken?"**
Before assuming that: some passwords contain a character (`$`) that certain ways of typing
or passing a password can accidentally treat as "insert a variable here," silently
chopping part of the password off before it even reaches the login check. If this happens,
the fix is almost always about *how* the password is being entered or piped, not that the
stored password itself is wrong. Don't spend time trying to "reset" a password based on
this symptom alone — check how it's being passed first.

**"I can't read a file on the server, or a command says permission denied — is that a
bug?"**
Since 2026-07-29 he has full access to both environments (§6), so this is now more likely a
genuine problem than a guardrail — worth raising rather than assuming it's intentional. Two
things to check first: whether his session predates the access change (group membership only
takes effect on a *new* login — logging out and back in fixes it), and whether the file
genuinely needs `sudo` (some system files do, for both of you equally). If neither explains
it, raise it.

### The day-to-day workflow

**"Can I just push my change straight to `staging` to save a step? It's a tiny fix."**
Please don't, even for something tiny — see §3b for exactly why. The overhead of a feature
branch and a PR for a one-line fix is genuinely small (a couple of extra commands), and the
benefit (a reviewable diff, a clean revert point, CI actually running) doesn't scale down
just because the change is small. Small changes are exactly the ones that are cheapest to
do properly.

**"Do I need Dikshant to review and approve every single PR before I merge it?"**
Not required by GitHub (there's no enforced approval — §3d), but it's good practice to at
least flag a PR to him, especially early on, or for anything touching the database or the
shared server scripts. Use judgement: a small, well-tested, obviously-safe change doesn't
need to wait on a review; something you're not fully sure about is worth a second pair of
eyes before it merges.

**"What happens if two of us edit the exact same file at the same time?"**
Git handles this gracefully in the common case: if your changes are in different parts of
the file, it merges them automatically with no fuss. If you both changed the *same* lines,
git will flag a "conflict" and show both versions, asking a human to pick or combine them
— it will never silently pick one and discard the other without telling you. This is
normal, expected, and not something to be alarmed by when it happens.

**"What if I break staging while testing something?"**
That is precisely what staging is *for* — it is explicitly the safe place to find out
something doesn't work. Nothing there is customer-facing, and it's straightforward to
redeploy the last known-good branch to put it back (see the SOP). The only real cost of
breaking staging is inconveniencing the other person if they were mid-`claim.sh` on it —
which is exactly why the claim system exists.

**"How do I know if my change actually worked once I've deployed it to staging?"**
Open staging's URL in a browser and actually look — click through the specific feature you
changed, don't just trust that the deploy command finished without an error. A successful
deploy means "the new code is running," not "the new code does what you intended." Also run
`health.sh` and read the specific lines (remembering §12 point 4 — a couple of red lines on
staging are expected and not a sign of a problem).

**"My PR's CI failed — did I do something wrong, and how do I fix it?"**
Not necessarily "wrong" — CI exists specifically to catch things before they matter. Click
into the failed job on GitHub, read the log — it will name the exact file, line, and reason.
Fix that locally, commit, and push again to the *same* branch (no need for a new PR); CI
reruns automatically. This is a completely normal part of the process, not a mark against
anyone.

**"Can I fix a CI failure by just re-running it, in case it was a fluke?"**
Occasionally a check does fail for an unrelated, transient reason (a flaky network call
during the test), and re-running is reasonable to rule that out — but if it fails the same
way twice, treat it as real and go read the log rather than re-running a third time hoping
it changes.

**"What's a hotfix, and when do I use one instead of the normal workflow?"**
A hotfix is for when something is **actively broken in production right now** and customers
are affected. It branches directly off `main` (skipping staging first) specifically to
minimise how long the fix takes to reach production, and it must be back-merged into
`staging` in the same sitting once it's deployed (§3a, §13). It's the one deliberate
exception to "always branch off staging." **Since 2026-07-29 either of you can run a hotfix
end to end**, including the production deploy — so this is now genuinely part of Mohit's
toolkit, not just background knowledge. Tell the other person you're doing it (§6c); a
hotfix is exactly the situation where two people independently deciding to fix the same
thing would cause the most confusion.

**"How is a hotfix different from just a very fast normal PR?"**
Two concrete differences, not just speed: it branches off `main` instead of `staging` (so
it doesn't accidentally bring along other, unrelated, not-yet-proven changes that happen to
be sitting on `staging`), and it demands an immediate back-merge into `staging` afterward,
which a normal feature PR doesn't need because it *already came from* `staging`.

**"What should never go in a hotfix, even if it seems like it would fix things faster?"**
A database schema change (§8a). Destructive or structural database changes need the
fresh-database testing described there, and a hotfix is by definition happening under time
pressure with something already broken — exactly the wrong moment to also be testing a new
schema change for the first time.

### Understanding the bigger picture

**"If there's no branch protection, are we actually not safe? Should we be worried?"**
Not worried, but it's fair to understand clearly what "safe" means here (§3d, §7): the
safety comes from both of you actually following the agreed process, not from GitHub
mechanically blocking a mistake. For a two-person team this is a completely normal and
reasonable trade-off — the paid protection feature mainly earns its cost on larger teams
where "everyone remembers to follow the process" stops being a realistic assumption.

**"Why can't I just get my own staging environment instead of sharing one?"**
Mainly cost and resource use — a second full copy of the stack (§10a) would meaningfully add
to what the one VPS needs to run, for a benefit (avoiding the occasional coordination step
via `claim.sh`) that's small in practice. Sharing one staging environment, with the
lightweight claim system, was a deliberate choice to keep the whole setup cheap to run
while still being genuinely usable by two people.

**"Is `claim.sh` mandatory? What happens if I just forget to use it?"**
It's not technically enforced — nothing stops a deploy if you skip it. But skipping it is
exactly how you'd silently overwrite the other person's in-progress testing session with
no warning to either of you (§6c). It costs ten seconds to check and claim; the alternative
cost, when it goes wrong, is losing someone's whole testing session and the confusion of
figuring out why staging suddenly looks different than expected.

**"What's actually the difference between the deploy lock and `claim.sh` — aren't they the
same thing?"**
No — they protect two different, sequential things. The deploy lock is automatic and
covers only the few minutes *of the deploy itself*, stopping two deploys from literally
running at the same instant. `claim.sh` is manual and covers the much longer period *after*
a deploy finishes, while someone is actually using and testing the result — a period the
deploy lock has no visibility into at all.

**"Why does `health.sh` show some things as failed on staging — is something actually
broken?"**
No, by design — see §10a and §12 point 4. Staging deliberately doesn't run the background
job scheduler, so any check that depends on "a scheduled job ran recently" always reports
red there. This is expected, known, and safe to ignore *specifically on staging* — the same
red result on **production** would mean something real is wrong.

**"Can I restart a container or look at logs myself if something seems off on staging?"**
Yes — that's normal, expected troubleshooting on staging, and part of why he has the access
he does. The concept to hold onto is the boundary between *looking around and restarting
things* (fine, expected, that's what staging access is for) versus *hand-editing a code
file directly on the server* (never — see §2, because it silently gets overwritten and
never reaches git).

**"Something's broken and I want to investigate — where do I start?"**
Run the diagnostic collector. It is **read-only by construction** — it starts, stops,
restarts and deletes nothing — so it is safe to run on production during an outage, by
anyone, without thinking twice:

```bash
CI_ENV=prod /opt/ci/bin/diag.sh                      # everything, one pass
CI_ENV=prod /opt/ci/bin/diag.sh --service api        # one service's full log
CI_ENV=prod /opt/ci/bin/diag.sh --logs 500           # deeper history
CI_ENV=prod /opt/ci/bin/diag.sh --save               # write a report to share
```

It gathers, in order: which environment and commit you're actually looking at, container
states (including exited/restarting ones and restart counts), whether the app answers,
disk/memory/Docker usage, error-shaped log lines across every service, database health and
long-running queries, queue depths and ingestion rate, tunnel status, and whether a deploy
is currently in progress. It ends by pointing at the runbooks rather than doing anything.

**Why a separate tool rather than just following the runbooks:** the runbooks
(`DOCS/vm-migration/10-observability-and-runbooks.md`) interleave *inspection* with
*remediation* — `docker system prune -af`, `systemctl restart`, `docker compose up -d` —
and that file even has to warn "Never `docker system prune --volumes`. That deletes the
database." During an incident, at exactly the moment judgement is worst, working down a
runbook puts a database-destroying command one flag away from a diagnostic one. `diag.sh`
lets you gather all the evidence first, with zero risk, and reach for a remediation step
afterwards deliberately, knowing why.

**"What do I do if staging seems down and I don't know why?"**
Check `health.sh` first and read the specific failures (remembering the staging-specific
expected reds), check `claim.sh` in case someone else's deploy or test is mid-flight, and if
it's still unclear, that's a completely reasonable moment to flag it to Dikshant rather than
guessing — especially anything that looks like it might touch the shared server itself
rather than just the app code.

**"Am I able to see real production data at all?"**
Yes — since 2026-07-29 he has full production access (§6), including the ability to read
production's configuration and reach its database. That makes this a question of judgement
rather than permission: production data is real client data, so read it when there's a
genuine reason to, avoid copying it around casually, and be especially careful with
anything that *writes* to it. The technical barrier that used to make this decision for
him is gone; the care it was standing in for still applies.

**"Does using staging cost us money or resources beyond just 'using a server'?"**
A little, yes, and it's worth knowing rather than being surprised by it (§11, §15): staging
shares the same categories of paid external services as production (AI model API calls,
etc.), so testing something that calls those services does use real, metered usage — it's
just expected and budgeted for, not a hidden cost. It is not, however, a full second bill
for everything — plenty of the underlying infrastructure (the server itself, most storage)
is already accounted for as part of the one VPS.

**"Why is a database schema change treated so much more carefully than everything else?"**
Because it's the one category of change that can be genuinely, permanently destructive to
real client data, and because this project's approach to schema changes (§8a) is deliberately
unusual compared to what a typical migration-based project does — the combination of "this
could permanently lose data" and "this doesn't work the way you might expect from past
experience" is exactly the situation worth extra caution around, every time.

**"What's the actual worst-case scenario I should understand, so I know when to be extra
careful?"**
Two, specifically: running `docker compose down -v` on either environment (permanently
deletes the database with no undo — §12), and a schema change that includes a `DROP` or
similar destructive statement being deployed without being tested on a genuinely fresh
database first (§8a). Everything else in the normal workflow is recoverable; those two are
the ones worth a moment's extra thought every single time they come up.

**"If Dikshant is unavailable and something's actively broken in production, what can I
actually do?"**
Everything — this is one of the main reasons the access was granted (§6). He can diagnose
it, write a hotfix off `main`, and deploy production himself, following the same SOP §8
hotfix path and §9 pre-flight either of you would. Two things worth agreeing between you
in advance rather than in the moment: how you reach each other urgently, and whether
there's any category of change he'd rather wait to discuss even in an emergency (a schema
change is the obvious candidate — §8a says never in a hotfix regardless of who's running
it). The access question is settled; the communication habit is the part still worth a
short conversation.

**"Now that we both have production access, what stops us tripping over each other?"**
Less than you might assume, and it's worth being clear about (§6c, §7). The deploy lock
stops you literally deploying at the same instant. Nothing stops one of you redeploying ten
minutes after the other, or two people independently deciding to hotfix the same outage.
`claim.sh` solves this for staging but has no production equivalent yet. Until it does:
say so before you deploy production. One message.

---

## 20. Troubleshooting index — symptom, likely cause, what to actually do

A fast-lookup table for the specific things that have already gone wrong once, so nobody
has to rediscover the cause from scratch a second time.

| Symptom | What it actually is | What to do |
|---|---|---|
| SSH says "permission denied" or an authorization error, even though you're sure the key/password is right | The server only allows a specific, pre-approved list of usernames to even attempt a login. If a username isn't on that list yet, the connection is refused *before* checking credentials at all — indistinguishable from a wrong credential | Confirm the account has actually been fully provisioned server-side; this is a five-minute one-time fix, not a sign of a wrong key |
| SSH fails after a few attempts, even with the correct key | Your SSH client may be offering several different keys in sequence, and the server has a limit on how many attempts it accepts per connection — it can run out of attempts before ever trying the right one | Tell SSH explicitly which single key to use for this connection, rather than letting it try all available ones |
| `sudo` rejects a password you're sure is correct | If the password contains a `$` followed by letters, certain ways of typing or piping it can cause part of it to be silently interpreted as "insert a variable here" and dropped before it reaches the login check | Don't assume the password is wrong; check *how* it's being entered or passed first |
| Git says something about "dubious ownership" when working in a shared server folder | A built-in git safety feature that triggers when a folder is owned by a different user than the one running the command — common and expected on a shared staging folder | Apply the one-line fix that marks that specific folder as safe to operate on (already done once for exactly this reason; may need repeating if it reappears) |
| A file/command on the server says "permission denied", on production, since 2026-07-29 | Most likely a stale login session — Linux group membership only applies to a **new** login, so a shell opened before the access change still has the old groups | Log out and back in, then `id -nG` should list `prod-ops`. If it does and access still fails, it's a real problem worth raising |
| A PR's CI check is red | Something genuinely needs fixing, or — occasionally — a transient/flaky failure | Click into the specific failed job and read the exact log line before assuming anything; fix and push again to the same branch |
| Staging's `health.sh` shows some red lines | Expected — staging's job scheduler is deliberately off (§10a), so anything depending on "a scheduled job ran recently" always reports red there | Read the specific pass/fail lines, not the overall result; this is only a real problem if it happens on *production* |
| A deploy seems to hang for a long time | The roughly-ten-minute init chain (§8b) genuinely takes that long on every deploy — this is normal, not stuck | Give it the expected time before assuming something's wrong; check the deploy's own log output for progress |
| After a deploy, the change doesn't seem to be there | The frontend (`dist/`) is a separate bind mount from the backend — a backend-only rebuild doesn't touch it, and vice versa | Check whether the change was frontend or backend, and whether the deploy was run in a mode that skips rebuilding one of them |
| A PR diff shows every line of a file changed, for a change you know was tiny | Almost always a line-ending normalisation artefact, not a real conflict | Compare using the "ignore line-ending differences" option before assuming a real problem |
| Staging seems to be running the wrong branch, or someone else's change | Someone else deployed over you without checking `claim.sh` first (§6c) | Check `claim.sh` and coordinate before redeploying; this is precisely the scenario the claim system exists to prevent |
| A credential-dependent feature fails right after cloning data between environments | A mismatched `ENCRYPTION_KEY` between the source and destination environments (§15) — fails late and far from the real cause | Confirm both environments' `ENCRYPTION_KEY` values genuinely match before looking anywhere else |
| The deploy lock seems stuck, blocking every deploy | Either a deploy is genuinely still running, or a previous one ended abnormally without releasing it | Confirm nothing is actually still running before clearing the lock manually — never clear it just because it's inconvenient |

---

## 21. A day in the life — one realistic example, start to finish

To make all of the above concrete rather than abstract, here's a plausible full sequence
for one small piece of work, from pickup to being live in production. Details invented for
illustration; the sequence of *steps* is exactly the real one.

1. Mohit is asked to fix a bug where one particular news source stops showing up in the BC
   feed.
2. He makes sure his local copy of `staging` is current, then creates
   `feat/mohit-fix-source-x-feed`.
3. He edits the relevant scraping logic in `pharma_ci/crawler/`, on his own laptop, in his
   blue DEV-coloured window.
4. Before committing, he runs the local checks — the frontend build (unaffected, but part
   of the standard checklist), the Python syntax check, and the logic test suite. All pass.
5. He commits with a message explaining *why* the source was failing, not just "fix bug,"
   and pushes his branch to GitHub.
6. He opens a PR from his branch into `staging`, and GitHub's five CI checks kick off
   automatically. A few minutes later, all five are green.
7. Before deploying anything, he checks `claim.sh` — nobody's using staging right now. He
   claims it: `"testing the source-x feed fix."`
8. He deploys his *branch specifically* to staging (not yet merged into `staging` itself —
   this is a deliberate step, testing the change in isolation first) using the in-stack
   regression suite flag, and it passes.
9. He opens a browser, connects to staging over his private tunnel, and actually looks at
   the BC feed — source X is showing up correctly now.
10. Satisfied, he merges his PR into `staging` (a squash merge, automatically), deploys
    `staging` itself (now including his change) to the staging environment, and re-checks
    `health.sh` — the usual, expected staging-only red lines, nothing new or unexpected.
11. He releases his claim on staging.
12. A day or two later, once a few small fixes have accumulated on `staging`, whoever is
    promoting — **either of them, since 2026-07-29** — runs through the eight-point
    pre-flight checklist from the SOP: confirming `main` and `staging` genuinely agree apart
    from what's about to be promoted, confirming the exact code that passed the gate on
    staging is what's about to ship, confirming CI is green, personally reading through any
    schema-related diff for anything destructive, and confirming nobody is mid-deploy.
13. **They tell the other person they're promoting** — one message, because nothing
    technical coordinates this (§6c).
14. They open the promote PR, `staging → main`, explicitly choose a merge commit (not
    squash — §3c), and merge it once CI is green.
15. They deploy production, watch the roughly ten-minute init chain complete, and confirm
    `health.sh` reports every check passing with no exceptions.
16. They open the real, public site and click through the BC feed to see source X appearing,
    exactly as it did on staging.
17. Finally, back on their laptop, they re-align `staging` to exactly match `main` (a clean
    fast-forward, since nothing else has landed on `main` outside this promotion) — keeping
    the two branches provably in sync for next time.

Before 2026-07-29 steps 12–17 would necessarily have been Dikshant's, because only he had
production access. Now either of them can carry a change the whole way, which is the point
of the change — and step 13 is the habit that replaces what the permissions boundary used
to enforce for free.

---

## 22. A first-day checklist for Mohit

A literal, ordered checklist for getting a new contributor from zero to their first merged
PR. Useful to send directly, or to walk through together.

- [ ] Git installed, and a GitHub account exists and has been added as a collaborator on
      the private repository
- [ ] GitHub CLI (`gh`) installed, and logged in (`gh auth login`)
- [ ] SSH key generated on his own machine, and the **public** key (never the private one)
      shared so it can be installed on the server
- [ ] Confirmed his server username is on the server's allowed-logins list (§19, first row
      — this is the single most common first-day snag)
- [ ] First successful SSH login to staging, confirmed by running something harmless like
      `whoami` and seeing his own username come back, not anyone else's
- [ ] Repository cloned locally
- [ ] `CONTRIBUTING.md` and this document read once, properly, start to finish
- [ ] `SOP-BUILD-AND-SHIP.md` skimmed at least once, so the exact commands are familiar
      even if not yet memorised
- [ ] Local `.env` created from `pharma_ci/.env.dev.example`, with his own generated values
      for the "generate your own" bucket (§15)
- [ ] VS Code colour-coding applied to his own local worktree (or an equivalent visual
      reminder set up, if he uses a different editor)
- [ ] A trivial first change made and pushed through the **entire** loop once, end to end —
      branch, local checks, commit, push, PR into `staging`, CI green, merge, deploy to
      staging, look at it in a browser — specifically to build confidence in the mechanics
      before doing it for something that actually matters
- [ ] Confirmed, explicitly, what he has access to (§6) — as of 2026-07-29 this is *full
      production parity*, so the conversation is less about limits and more about shared
      expectations
- [ ] **First production login done deliberately, with the temp password changed** — his
      account is set to force a password change on first login, so this must happen before
      anything else works
- [ ] Verified `id -nG` on the server lists `sudo`, `docker`, `staging-ops` and `prod-ops`
- [ ] Agreed how you'll tell each other before a production deploy — there is no `claim.sh`
      equivalent for production yet (§6c), so this is the only thing preventing the two of
      you from colliding on a live deploy
- [ ] A short conversation had, specifically, about what happens if production breaks while
      the other person is unreachable — he can now handle it end to end (§19), so this is
      about how you reach each other and what he'd rather check first, not about capability
