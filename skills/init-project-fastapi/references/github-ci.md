# GitHub Actions CI (`GITHUB_CI=yes` or `pre-commit`)

Workflow template for the `init-project-fastapi` skill's CI branch point. One `test` job runs lint, then starts Postgres and runs the alembic drift tripwire and pytest against it. A `merge-check` job before it skips a merge commit whose tree a pull request's run already tested (skills#537 step 11, from CannObserv/archiver#460).

Default is `GITHUB_CI=yes`. The bootstrap lands through a PR, `deploy.sh` waits for CI's verdict on the commit, and 13 of the cohort's 14 services test in CI. Choose `no` only for a repo whose gate stays local (pre-commit + `pre-ship.sh`): its deploys then ask nobody (`CI=none`).

## `.github/workflows/ci.yml`

`<CI_RUNNER>` and `<POSTGRES_MAJOR>` are `HOST_RELEASE`'s, from [`core-config-files.md`](core-config-files.md#the-hosts-release). Splice per the branch points:
- `DB_BACKED=no`: drop the *start Postgres*, *log lock waits*, migration, `alembic check` and *Postgres's log* steps, and `TEST_DATABASE_URL`.
- `DB_BACKED=yes`: copy [`assets/ci_service.sh`](../assets/ci_service.sh) to `scripts/ci_service.sh`. It starts the database, from a second registry when the first refuses ([below](#a-registry-that-refuses-the-pull)).
- Either `DEPLOY_TARGET`: copy [`assets/ci_tested.sh`](../assets/ci_tested.sh) to `scripts/ci_tested.sh`. Under `releases`, the deploy core reads the same evidence before it deploys a skipped merge commit (version 2, skills#776).
- `GITHUB_CI=pre-commit`: see below.
- Either `GITHUB_CI`: copy the guard (below).

```yaml
name: CI

on:
  push:
    branches: [main]
  pull_request:

permissions:
  contents: read

# A newer push to a pull request cancels its older run. Never on main: every
# commit there keeps a verdict, which deploy.sh and the coordinator read. A
# group's pending run is cancelled even without cancel-in-progress, so a
# commit on main is a group of its own.
concurrency:
  group: ${{ github.workflow }}-${{ github.event_name == 'pull_request' && github.head_ref || github.sha }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

env:
  # Every uv call asserts uv.lock matches pyproject.toml: a stale lock fails
  # here, never re-resolved by a later `uv run`.
  UV_LOCKED: "1"

jobs:
  # A merged PR's merge commit is not tested twice. On a push, when a passing
  # pull_request run already tested this commit's tree, `test` skips; a direct
  # push, a base that moved, a red PR run or GitHub not answering runs it in
  # full. On a pull request this job is skipped and `test` runs.
  merge-check:
    name: merge-check
    if: github.event_name == 'push'
    runs-on: <CI_RUNNER>
    timeout-minutes: 5
    permissions:
      contents: read
      actions: read
    outputs:
      tested: ${{ steps.rule.outputs.tested }}
    steps:
      # The commit and both its parents: all the rule reads from git.
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 2
      # Fails open: only a clean "tested" skips anything.
      - name: apply the tested-tree rule
        id: rule
        env:
          CI_TESTED_TOKEN: ${{ github.token }}
        run: |
          if evidence="$(bash "$GITHUB_WORKSPACE/scripts/ci_tested.sh" "$GITHUB_SHA")"; then
            echo "tested=true" >> "$GITHUB_OUTPUT"
            echo "::notice title=merge-check::tested by $(jq -r .html_url <<<"$evidence"); test skips"
          else
            echo "tested=false" >> "$GITHUB_OUTPUT"
          fi

  test:
    name: test
    needs: merge-check
    if: ${{ !cancelled() && needs.merge-check.outputs.tested != 'true' }}
    runs-on: <CI_RUNNER>
    timeout-minutes: 20
    env:
      TEST_DATABASE_URL: postgresql+asyncpg://ci:ci@localhost:5432/<PROJECT_UNDERSCORE>_test
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
      # What this run tests, where ci_tested.sh reads it: the next step's
      # name. On a pull request it is GitHub's merge of the head into the base.
      - name: read the tested tree
        id: tree
        run: echo "sha=$(git rev-parse 'HEAD^{tree}')" >> "$GITHUB_OUTPUT"
      - name: tested tree ${{ steps.tree.outputs.sha }}
        env:
          TREE: ${{ steps.tree.outputs.sha }}
        run: echo "$TREE"
      - uses: astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951 # v10.4.2
        with:
          enable-cache: true
          # Keep the downloaded wheels: pruning re-downloads them every run.
          prune-cache: false
      - run: uv sync
      - run: uv run ruff check .
      - run: uv run ruff format --check .
      # Not `services:`, which takes one image: its registry refusing the pull
      # fails the job before any step (skills#854). After lint, so a run that
      # fails lint starts no database. pg_isready needs the -h.
      - name: start Postgres
        id: postgres
        run: >-
          bash "$GITHUB_WORKSPACE/scripts/ci_service.sh" --image postgres:<POSTGRES_MAJOR> --name postgres
          --publish 5432:5432
          --env POSTGRES_USER=ci --env POSTGRES_PASSWORD=ci
          --env POSTGRES_DB=<PROJECT_UNDERSCORE>_test
          --health-cmd "pg_isready -h 127.0.0.1 -U ci -d <PROJECT_UNDERSCORE>_test"
      # Off by default, and then the log printed at the end has no line for a
      # test stuck on a lock. On, a wait over 1 s names its holder (skills#919).
      - name: log lock waits
        run: >-
          docker exec postgres psql -U ci -d postgres -v ON_ERROR_STOP=1
          -c "ALTER SYSTEM SET log_lock_waits = on" -c "SELECT pg_reload_conf()"
      # Migration replay + autogenerate-drift tripwire (observo #202): upgrade
      # must apply cleanly from empty, and `alembic check` fails if models
      # changed without a generated migration.
      - run: uv run alembic upgrade head
        env: { DATABASE_URL: "${{ env.TEST_DATABASE_URL }}" }
      - run: uv run alembic check
        env: { DATABASE_URL: "${{ env.TEST_DATABASE_URL }}" }
      # With pyproject.toml's coverage gate, fail_under.
      - run: uv run pytest
      # The database's side of a failure, which `services:` printed itself. Not
      # failure(): it's false once the job reaches timeout-minutes (skills#903).
      - name: Postgres's log
        if: ${{ !success() && steps.postgres.outcome == 'success' }}
        run: docker logs postgres
```

Phase 7b passes `CI_JOBS=(test)`: the jobs `deploy.sh` requires on a push to `main`.

**The guard, under either mode** (skills#797). Copy [`assets/test-ci-workflow.py`](../assets/test-ci-workflow.py) to `tests/ci/test_ci_workflow.py`, with an empty `tests/ci/__init__.py`. It reads `ci.yml` and `scripts/deploy_hooks.sh`, and fails when:
- a job runs uv without `UV_LOCKED: "1"` in its own or the workflow's `env`;
- a job has no `timeout-minutes`, or permissions beyond `contents: read`, co-pypi's `id-token: write`, `merge-check`'s `actions: read` and the `statuses: read` of a job holding the attestation's `attest` step;
- the job names besides `merge-check` (`name:`, else the id) differ from `CI_JOBS`. A name in `CI_JOBS` that no job has makes `deploy.sh` refuse every deploy with `<name> (not in the run)`. A job missing from `CI_JOBS` refuses nothing, since every job the run lists must still pass, but nobody notices when it didn't run. It's skipped without `scripts/deploy_hooks.sh` or under `CI=none`;
- a `container`, `services` or `docker://` image resolves to Docker Hub, or is an expression it can't resolve. An image the repo wants from Docker Hub goes in `DOCKER_HUB_ALLOWED`, with the reason. For a step that runs `ci_service.sh`, it asks the repo's copy what `--image` would pull, and checks that. It doesn't read an image in a step's own `docker run` or `docker pull`: use the script;
- `scripts/ci_service.sh` or `scripts/ci_tested.sh` was edited by hand. A copy older than the vendored skill's only warns, with the `cp` that updates it, and only where `skills-vendor/` is checked out: a submodule bump's own PR stays green, and the next local run says it. A `ci_tested.sh` copied before it had a version (skills#877) warns the same way. A script the repo wrote itself passes. To keep an edited copy, replace its two marker lines with `# init-project-fastapi-ci-tested: this repo's own, <reason>` (`-ci-service` for the other); the guard then stops checking it;
- a job holds the attestation's `attest` step, and a `tested tree` step could state the tree on an attested run ([With the local-gate attestation](#with-the-local-gate-attestation)).

## The merge-commit skip

Every repo running CI on both `push` and `pull_request` tests each merged PR twice: once as GitHub's synthetic merge, then again as the merge commit, whose tree is usually the same. That second run was 37% of archiver's spend (skills#537's census). `merge-check` skips it on evidence. It's written in the terms `coordinating-epics`' `verify-ci.sh` recognises (skills#724), so a coordinator reads the skipped run as green, not as a gap:
- `test` reads the gate's output **negated**, `needs.merge-check.outputs.tested != 'true'`, with `merge-check` in its `needs`. A skip spelled positively (`untested == 'true'`), or put in a step, reads as an ordinary pass.
- `!cancelled()` lets `test` run when `merge-check` is skipped (every pull request) or failed (it fails open).
- The step named exactly `tested tree <sha>` is the evidence a later push reads. `ci_tested.sh` accepts a pull_request run of the same workflow, from the repo and not a fork, with `head_sha` equal to the merge's second parent. The run must have concluded `success`, with every job `success` except `merge-check`, and a `tested tree` equal to the merge's own tree. A base that moved after the run began is another tree, so it runs in full. So does a squash or rebase merge: it has one parent, so there's no PR head to read.

A pull request open across merge-check's adoption gets the skip only from a run started after GitHub rebuilt its test-merge commit onto the new base. Re-run it by closing and reopening it, and rely on that run only if its checkout line, `HEAD is now at <sha> Merge <head> into <base>`, names the adoption's merge or later. GitHub rebuilds `refs/pull/N/merge` asynchronously, and a reopen 1.5 minutes after the adoption still checked out the old base, whose `ci.yml` has no tree step (CannObserv/replicator#345, [#810](https://github.com/gregoryfoster/skills/issues/810)). `ci_tested.sh` needs no change: such a run states no tree, so it's never evidence.

`concurrency` cancels a superseded run on a pull request only. On `main` a cancelled run leaves its commit with no verdict, and the deploy gate refuses it. A push therefore groups on its own commit, not on the ref: GitHub cancels a group's *pending* run even without `cancel-in-progress`, so three quick pushes to one ref-keyed group lose the middle one's verdict. Archiver's `ci.yml:15–17` keys on the ref.

### With the local-gate attestation

[`shipping-work`'s attestation](../../shipping-work/references/attestation.md) skips the heavy tier on an attested pull request, and a skipped step leaves the job `success`. The three readers of the rule match the tree step by its name, never by its conclusion, and a step skipped by its `if:` is still listed with its name evaluated (measured, skills#800). So under a step-level attestation, a run that skipped pytest would count as tested, and the tree's default suite and `fail_under` would run in no CI. In the job holding the `attest` step:
- Move the `tested tree` step to just after `attest`, and name it from the verdict:

  ```yaml
  - name: tested tree ${{ steps.attest.outputs.attested == 'yes' && 'attested' || steps.tree.outputs.sha }}
    env:
      TREE: ${{ steps.tree.outputs.sha }}
    run: echo "$TREE"
  ```
- State the tree in no other job: the readers take it from any job.
- Grant `statuses: read` on that job, beside `contents: read`. The guard allows it only on a job holding `attest`, not at the workflow's level.

An attested PR's run then states `tested tree attested`, which `merge-check` refuses (`tested tree attested, not <tree>`). The merge's push run runs in full: the one clean-runner run of the suite and `fail_under` that tree gets. An unattested PR, such as a bot's, still skips on the push. An attested PR runs the suite in CI once, on the push. The guard refuses a tree step that's out of place, named otherwise, or carries an `if:`.

A heavy tier [in its own job](../../shipping-work/references/attestation.md#the-heavy-tier-as-its-own-job) needs none of this. An attested skip concludes that job `skipped`, which every reader refuses. CannObserv/notifier runs that form.

Path filters are not part of this template. Add them only through [`auditing-ci-cost`](../../auditing-ci-cost/SKILL.md)'s zero-false-skip replay.

## A registry that refuses the pull

**What it looks like** under `services:`: the job is red at *Initialize containers*, every later step is skipped, and the log ends in three tries of one `docker pull`, a few seconds apart, answered `toomanyrequests: Data limit exceeded` (ECR Public), `toomanyrequests: Quota exceeded` (`mirror.gcr.io`) or an `auth.docker.io` error (Docker Hub). No code is at fault, but the commit has no verdict. On `main`, `deploy.sh` refuses it. The remedy there is to re-run the failed job: it gets another runner, with another address.

`ci_service.sh` replaces `services:` for any image a job starts ([#854](https://github.com/gregoryfoster/skills/issues/854)). It pulls from `mirror.gcr.io`, goes straight to ECR Public on any failure, waits until the container is healthy, and says which registry served it. On GitHub's runners the step took 13–19 s where `services:` took 16–28 s in the same run, and 9–14 s with the mirror made to refuse. A refusal it got past is a warning on the run's page. If both refuse, it fails with each one's answer above the error, and the remedy is the same re-run, unless they say the tag doesn't exist.

- **Never Docker Hub.** Its token service failing took out every pull at CannObserv/notifier on 2026-09-18 and 2026-12-16, and credentials don't help, because they go through it too (skills#793). `mirror.gcr.io` is a cache of Docker Hub, so ECR Public, which has its own copy, covers a Docker Hub outage when the image isn't cached.
- **Why the mirror goes first.** It started Postgres in 43 of 43 runs at CannObserv/wslcb-licensing-tracker. ECR Public caps anonymous pulls at 500 GB a month by source IP, which GitHub's runners share, and refused three runs in two repos on 2026-12-23 and 24. The mirror refuses too, but for a tag it hasn't cached: its reads from Docker Hub have a quota of their own, apparently shared by every caller, and one pull of a tag nobody uses was answered `toomanyrequests: Quota exceeded` (2026-12-24). So the rarer the tag, the likelier ECR Public serves it.
- **Another image.** `--image` takes an Official Image by its bare name (`redis:7`, `mariadb:10.11`), or `valkey/valkey:<tag>`. Any other needs a line in the script's `refs()`, upstream: an ECR Public alias need not belong to the Docker Hub name's owner. Start a second container with a second step. Health checks that work with it:

  | Image | `--health-cmd` |
  |---|---|
  | Postgres | `pg_isready -h 127.0.0.1 -U <user> -d <database>` (with no `-d`, the server logs a `FATAL` at every check) |
  | MariaDB | `healthcheck.sh --connect --innodb_initialized` |
  | Redis | `redis-cli ping` |
  | Valkey | `valkey-cli ping` |

- **A repo with no Python tests** copies the script and holds two things in its own runner: no workflow line names a Docker Hub image, and `scripts/ci_service.sh` and `scripts/ci_tested.sh`, whichever it has, are the vendored skill's, byte for byte, where `skills-vendor/` is checked out.
- **One tag, two registries.** Both served one digest for every image the cohort uses on 2026-12-24. After a release they can differ for a while, by a patch release at most under a major tag. A job that needs one build passes `postgres@sha256:<digest>`.
- **`pg_isready -h 127.0.0.1`, never bare.** While the image initialises, as MariaDB's and MySQL's do, it runs a temporary server on the socket only, then stops it. A bare `pg_isready` passes there, and the first connection is refused (4 of 4 starts measured). `services:` mostly missed this by checking every 5 s. The script refuses a `pg_isready` with no `-h`, and a `mysqladmin` or `mariadb-admin` without `-h 127.0.0.1`.
- **Port 5432 is free.** GitHub's Ubuntu images install PostgreSQL but stop and disable its service.
- **Its log after a timeout.** GitHub cancels a job that reaches `timeout-minutes`, and `failure()` is false in a cancelled job. So the log step under `failure()`, as this template had it, was skipped after a timeout, where `!success()` printed the log. Both print after a failed test, and neither after a pass. `!success()` also prints when someone cancels the run ([measured](https://github.com/gregoryfoster/skills/issues/903)). A repo that copied the step with `failure()` makes the edit in its own `ci.yml`, for each service it starts, and in any test that pins the condition: re-copying `ci_service.sh` doesn't bring it.
- **The lock in that log.** Postgres leaves `log_lock_waits` off (16 and 18 both), and then the log says nothing of the lock a stuck test waits on. The *log lock waits* step turns it on: after 1 s (`deadlock_timeout`), the log has the waiting process and its statement, the lock, and the PID holding it ([measured](https://github.com/gregoryfoster/skills/issues/919)). It logs in as the container's `POSTGRES_USER`, a superuser. A repo with its own copy of these steps adds this one to its `ci.yml`, after each Postgres it starts.
- **Skipping it.** The step can carry the `if:` of the tests that need it, so an attested PR starts no database. The *log lock waits* step then carries the same `if:`, since it fails with no container. The `tested tree` step never carries one.

## `GITHUB_CI=pre-commit`: the hooks run in `test`

The workflow above with `test`'s two ruff steps replaced by the commit-time definition itself, `pre-commit run --all-files`, so CI checks what a commit checked and a hook added later reaches CI with no edit here (skills#598, from CannObserv/power-map#761). The hooks run first, then the drift tripwire and pytest, in the same job: the scaffold's hooks are the two remote ruff hooks and don't run pytest, so pytest stays out of commit time. One job, not a `gate` beside `test`: a second job pays its own checkout, uv sync and per-job rounding for seconds of work. Measured over 30 runs, the split billed 108 minutes against 82 merged in replicator, and 74 against 54 in notifier, for +4–5 s of wall clock (skills#537, comment 7739188172). Replace the two ruff steps with:

```yaml
      - run: uv run pre-commit run --all-files --show-diff-on-failure
```

`CI_JOBS` stays `(test)`. Under `PRIVATE_INDEX=co-pypi`, (d) applies to `test`.

**The hooks guard.** Beside the guard above, copy [`assets/test-gate-workflow.py`](../assets/test-gate-workflow.py) to `tests/ci/test_gate_workflow.py`. It reads `ci.yml` and `.pre-commit-config.yaml`, and fails when:
- the steps running pre-commit are anything but one `uv run pre-commit run --all-files --show-diff-on-failure`. Copied only under this mode, it fails a missing hooks step rather than skipping it;
- a local `system` hook's first entry word has no setup step in the job running the hooks (`uv` → `astral-sh/setup-uv`, `npm`/`npx` → `actions/setup-node`). A remote hook is pre-commit's to install, so it's not checked;
- a step before the hooks neither installs nor states the tested tree, or the workflow has a `SKIP=`.

A hook that needs another tool gets its setup step in that job and an entry in the test's `PROVIDERS`.

## Notes

- **Actions are pinned by SHA,** the version in a comment, as 8 of the cohort's 13 CI services do: whoever controls a tag can move it, and `setup-uv` has published no major tag since v8. Copy the lines as they stand. They are what the template was tested with, and the repo's own Dependabot ([`adopting-dependabot`](../../adopting-dependabot/SKILL.md)) moves them from there, SHA and comment together.
- **`UV_LOCKED: "1"`, not `--frozen`** — every uv call asserts the committed `uv.lock` matches `pyproject.toml`, so a stale lock fails CI as the release build's `uv sync --locked` would. `uv sync --frozen` installs a stale lock without complaint, and the next `uv run` silently re-locks and tests the re-resolved environment (measured, uv 0.11.8). The check needs no network once the lock is current, so the token-less `uv run`s under co-pypi pass. uv refuses `UV_LOCKED` with `--frozen`.
- **No audit of the lock.** 7 of the cohort's 14 services run `uv audit` on a schedule. Add one once the service is live, as a workflow of its own: a new advisory then fails that run, and never holds up a deploy.
- **Under 80.** The default scaffold measures 85%, and every mix of `SERVICE_SHAPE`, `DB_BACKED` and `ADMIN_UI` clears the gate. If another choice doesn't, add `--no-cov` to the pytest step until the first feature tests land, and say so in the PR. Never add a test only to fill the number.
- **Coverage gate skew.** `pyproject.toml`'s `fail_under` measures all of `src/`; if CI installs a different extras set than dev machines, the percentages diverge (observo #214 lowered its gate to reconcile a 78.6% CI vs 80.2% local split). Keep the CI install set identical to the local one, or pin the gate to the CI number.
- **The wheelhouse cache.** An uncached sync was 40–77% of job time in four cohort repos (skills#537's census). `enable-cache` keys uv's cache on `uv.lock`, and `prune-cache: false` keeps the downloaded wheels in it. Under `PRIVATE_INDEX=co-pypi`, (d) sets `prune-cache: true` instead, because the cache would hold the private wheels where a fork's PR can restore it.
- **No deploy from CI.** The VM deploys with `scripts/deploy.sh`, which waits for this workflow to pass on the commit (`CI_JOBS`); CI is a gate, not a pipeline. Don't add deploy steps here without revisiting that model.
- **Submodules.** The checkout above skips `skills-vendor/` submodules deliberately — nothing in lint/test needs them, and cloning them costs time. Add `with: {submodules: recursive}` only if a test reads vendored skill content.
