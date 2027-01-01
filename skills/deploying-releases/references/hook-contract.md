# The core's contract and the hook interface

What `scripts/deploy.sh` (the core) does, what `scripts/deploy_hooks.sh` (the repo's) may set, and what each hook is handed and must return. Derived from CannObserv/broker's `scripts/deploy.sh` at `bbf1c72f`. The decisions behind it (D1–D9) are in [the plan](../../../docs/plans/2026-11-13-deploying-releases.md).

## The steps, in order

Per target, dev before live. A unit's target is its `WorkingDirectory=`: `<root>/live` is live, `<root>/dev` is dev, a timer goes with its service, and a unit under neither goes with live (with dev only when the release has no live unit), so a dev deploy never changes a unit production uses. A repo with no dev unit has no dev target.

| # | Step | Refuses or fails with |
|---|---|---|
| 0 | Preflight: bash 4+, the hooks file, `PROJECT`, whole-number knobs, not root, a checkout, the root and `releases/` `root:root` and not group- or world-writable, `flock` on the root. A path seam that is not the host's default is journaled. | exit 1, nothing done |
| 1 | Resolve: `git fetch`; live takes a commit on `origin/main`; `--target dev` also takes a commit on any pushed branch | exit 1 |
| 2 | CI (`CI=github`): the newest push run of `CI_WORKFLOW` for the SHA (on `main` for a main commit), every job `success`, at least `CI_JOBS`, asked as [`CI_AUTH`](#asking-github) says; a bounded wait; an immediate refusal for a commit behind the tip or pushed by a workflow. A merge commit whose jobs `merge-check` skipped passes on the tested tree alone, [below](#a-merge-commit-merge-check-skipped) | exit 1, nothing built |
| 3 | Build once, or reuse an intact release: `git archive` of `SERVICE_DIR`; refuse a `.wheelhouse` lock; `uv sync --locked --no-dev --compile-bytecode --link-mode copy --python $PYTHON` through `UV_WRAPPER`; the venv's `home` outside `/home`; `compileall` over `SOURCE_DIRS`; **`build_extra`**; `REQUIRED_ARTIFACTS`; the import probe; read-only, `root:root`; `REVISION` last and read back; **`post_build_check`**. A release a link names is never rebuilt. Each unit file the core skips by name is named here. `--build-only` stops here. | exit 1, nothing switched |
| 4 | Every non-`DynamicUser=` unit's `User=` exists; then **`pre_switch_check <target>`** | exit 1, nothing switched |
| 5 | **`migrate <target>`** | exit 1, nothing switched for that target |
| 6 | Mark the target [unproved](#a-target-not-yet-proved), then switch: `ln` to `<link>.new`, `mv -T` over the link | exit 1 |
| 7 | Install the target's units that differ, each replaced copy kept aside; one `daemon-reload`; each installed service checked as loaded (`NeedDaemonReload=no`, its `WorkingDirectory=`); changed timers `try-restart`ed | switch back |
| 8 | Restart each long-running service of the target (not `Type=oneshot`) that is enabled or active and runs the moved link or changed: `reset-failed`, `restart`. The drain is the unit's own `TimeoutStopSec=`. Timers are never forced. `--no-restart` stops here, and drops the replaced copies; `--verify` treats every target's link as moved, so a build already live is restarted and proved. | switch back |
| 9 | Verify each changed service that is meant to run: **`verify <unit> <want>`**; for a restarted unit the hook has no check for, `verify_started_on`. A long-running unit neither enabled nor active, or a oneshot whose timer is not active, is not verified; the unit to enable is named (the timer, for a oneshot). One step 8 restarted is always verified, enabled or not. | switch back |
| 10 | Switch back: the link and the units exactly as they were, restart, verify the old build, and unmark the target if it answers | exit 1 when it answers, 4 when not |
| 11 | Verified: unmark the target; enable each `ENABLE_NEW` unit this deploy added; **`post_verify <target>`**; name installed units the release lacks; compare `HOST_CONFIGS` (and `DERIVED_CONFIGS` against the previous release); prune to `KEEP` plus every link and marker plus what each target replaced, `REVISION` first | notes only |

### A target not yet proved

From version 4 ([#909](https://github.com/gregoryfoster/skills/issues/909)), `<root>/<target>.unproved` is a root-owned link to the last build proved on that target, or to `none`. The core writes it before a deploy changes or restarts anything, and removes it once the target verifies, on the new build or on the old one it switched back to. Four things leave one: an interrupt after the switch, a failed verify with nothing to switch back to, a switch back to a build that doesn't answer, and `--no-restart`.

While it exists, the next deploy restarts and verifies the target, whatever `live` names:

- **After `--no-restart` that means a restart.** A plain deploy of the same build restarts every service of the target that is enabled or active. To put a restart off, don't deploy.
- **If the re-run fails,** it switches back to the last proved build, when that build's units are the same as this one's. Across a changed unit it exits 4 and names the way back, `scripts/deploy.sh <sha12>`, which installs that build's units too.
- **Prune** keeps the build it names, and a deploy never rebuilds that release in place.
- **It covers what a verify covers.** A unit neither enabled nor running is named and not verified, and doesn't keep the marker. One that is failed or between restarts counts as running here: a stopped one doesn't. An `ENABLE_NEW` unit an interrupted run installed isn't enabled by the next one, which names the command.

While live's stands, the drift check alerts from its version 5 ([drift.md](drift.md#the-host-half)). Don't remove it by hand: `scripts/deploy.sh --verify <sha12>` is how it goes.

### A merge commit merge-check skipped

From version 2 ([#776](https://github.com/gregoryfoster/skills/issues/776)), step 2 accepts the push run `init-project-fastapi`'s CI template leaves when a pull request's run already tested a merge commit's tree. The run concluded `success`, the job named `merge-check` passed, and every other job was skipped. The evidence is read again, never taken on `merge-check`'s word, as [`ci_tested.sh`](../../init-project-fastapi/assets/ci_tested.sh) applies it:

- the commit is a merge;
- a `pull_request` run of `CI_WORKFLOW` on its second parent is from `GITHUB_REPO` (not a fork), completed and green. The newest three are read;
- in that run every job passed (`merge-check` may skip), each job the push skipped is there, and a step is named `tested tree <the merge's tree>`.

Under a step-level local-gate attestation, written as [`github-ci.md`](../../init-project-fastapi/references/github-ci.md#with-the-local-gate-attestation) says, an attested pull request's run states `tested tree attested` instead (skills#800). Under the job-level form, the attested job is skipped, which the core refuses as it does any job that didn't pass. Either way the merge deploys on a full push run, and nothing in the core changes.

It's one pass with no wait, under `CI_AUTH`. A deploy costs 2 requests, plus 1 for each poll, and a skipped run adds 2–4. A run with some jobs run and others skipped is refused as partly skipped. So is a workflow with a job beside `merge-check` that doesn't read its output, because the core can't read the workflow. So is a run of more than 100 jobs (one page is read), on either side. The `CI_JOBS` floor still holds. A rollback whose pull request run GitHub no longer lists takes `--skip-ci`.

**From version 1:** `install.sh --check` reads `drift 1 2`. `install.sh` updates the core: review the diff, and nothing changes on the host. Only then render `merge-check` in `ci.yml` and copy `scripts/ci_tested.sh`, both from [`github-ci.md`](../../init-project-fastapi/references/github-ci.md). `CI_JOBS` stays as it is. The core can land with `merge-check` in one PR, but never after it: a version-1 core refuses every merge commit that `merge-check` skipped.

### Asking GitHub

GitHub counts anonymous requests per outbound address, 60 an hour. The cohort's hosts share one, so other machines can spend a deploy's requests: deploys on two hosts were refused that way in December 2026 ([#845](https://github.com/gregoryfoster/skills/issues/845)). `CI_AUTH=token` asks on the budget of the token's account, 5,000 an hour, which all of that account's tokens share:

- **The token** is `DEPLOY_GITHUB_TOKEN` from the deploying shell, else `GH_TOKEN`. Actions: read on the one repo is enough, so a fine-grained token minted for `DEPLOY_GITHUB_TOKEN` is the narrow choice; `GH_TOKEN` can usually write. An agent's shell has `GH_TOKEN` when the repo has the `using-github-cli` hook, and an operator's own shell may not.
- **No token is a refusal,** before GitHub is asked. It never asks anonymously instead. `--skip-ci` and `CI=none` need none.
- **Nothing the deploy runs sees it** but `git fetch`, since `gh` as git's credential helper reads `GH_TOKEN`. curl reads the header from a `0600` file, deleted when the gate ends. A hook that calls `gh` therefore has no `GH_TOKEN` under this mode.
- **A refusal names the cause:** the shared anonymous budget, the account's budget, a limit on bursts, or the token itself (a 401 or 403). A 404 is a token that can't read the repo, or a `CI_WORKFLOW` that isn't there. The journal's "CI passed" line says how GitHub was asked.

### Upgrading from version 2

`install.sh --check` reads `drift 2 3`. `install.sh` takes the diff, and a repo that touches nothing else changes nothing on its host: the same builds, restarts and refusals. Only messages differ:

- The unit to enable, or to disable, is the one that works: a oneshot's timer, and no command for a unit with no `[Install]` section ([#844](https://github.com/gregoryfoster/skills/issues/844)).
- Each unit file in `UNITS_DIR` that the core skips is named, unless `HOST_CONFIGS` or `DERIVED_CONFIGS` lists it ([#841](https://github.com/gregoryfoster/skills/issues/841)).
- "CI passed" says how GitHub was asked, and an anonymous refusal for quota names `CI_AUTH=token`.

To use a token, set `CI_AUTH=token` in the hooks once version 3 is in: version 2 refuses the value. With the hook harness, take its version 2 in the same change ([hook-harness.md](hook-harness.md)). A repo that rendered the drift timer has [a comment to correct](drift.md#silencing-a-lag-kept-on-purpose).

### Upgrading from version 3

`install.sh --check` reads `drift 3 4`. `install.sh` takes the diff; the hooks, the units and the deploy user's sudo rights stay as they are. What changes:

- **A plain deploy can restart services on a build that is already live,** when the last run left it unproved ([above](#a-target-not-yet-proved)). Version 3 exited 0 there, saying `live is on <sha12>` with nothing restarted or checked. No marker exists until version 4 has run.
- **An interrupt after the switch names the command that proves the build,** `--verify <sha12>`, in place of "Deploy again".
- **A service that is running but not enabled is verified after its restart.** When one died on the new build, version 3 called it not enabled, skipped it and exited 0 with it down. Version 4 switches back.
- **Every hook's stdin is empty** ([#910](https://github.com/gregoryfoster/skills/issues/910)). A `verify` that read stdin took the core's list of services, and the rest went unverified. A hook that asks a question gets no answer: pass the command's own `--yes`.

A `</dev/null` a hook has for this can stay. From version 2, take version 3's notes too.

## The repo's variables

All optional except `PROJECT`, and `GITHUB_REPO` when `CI=github`.

| Variable | Default | Meaning |
|---|---|---|
| `PROJECT` | — | Unit prefix (`<p>.service`/`.timer`, `<p>-*.service`/`.timer`, `<p>@*.service`; any other unit file is skipped, and named), journald tag `<p>-deploy`, knob prefix `<P>_DEPLOY_` |
| `SERVICE_DIR` | `.` | The subtree `git archive` takes; the release's root is its root (provisioner: `service`) |
| `UNITS_DIR` | `deploy` | Where the units are, in the release (observo: `infra`) |
| `CI` | `github` | `github` or `none` (a local gate: a standing switch) |
| `CI_AUTH` | `anonymous` | `anonymous` (curl, a public repo), `token` ([the deploying shell's](#asking-github)) or `gh` (gh's own login, `GH_TOKEN`/`GITHUB_TOKEN` unset) |
| `CI_WORKFLOW`, `GITHUB_REPO`, `CI_JOBS` | `ci.yml`, —, `()` | The workflow, `<owner>/<repo>`, the job names a run must have |
| `PYTHON` | `/usr/bin/python3.12` | The system interpreter every venv runs: Ubuntu 24.04's by default, `/usr/bin/python3.14` on 26.04 |
| `UV_WRAPPER` | empty | The checkout's credential wrapper: `scripts/co-pypi.sh`, installed by `install.sh --co-pypi` (#632) |
| `SOURCE_DIRS` | `(src)` | Compiled to bytecode in the release |
| `IMPORT_MODULES`, `REVISION_PROBE` | `()`, empty | Imported, then the build printed (the core reads `REVISION` unless a probe prints it as the app does) |
| `REQUIRED_ARTIFACTS` | `()` | Paths every release must have after `build_extra` |
| `HOST_CONFIGS` | `()` | `"<file>=<installed path>"`, compared byte for byte with the host; a unit not named for `PROJECT` too |
| `DERIVED_CONFIGS` | `()` | `"<file>"` alone, compared with the previous release's |
| `ENABLE_NEW` | `()` | New units enabled once a deploy verifies (D3: empty by default). Only a unit that deploy adds: one already installed is enabled by hand, so an operator's `disable` sticks. `--no-restart` enables none, and says so |
| `KEEP` | `5` | Releases kept besides the linked and the replaced |

Env knobs, as `<P>_DEPLOY_<NAME>`: `ROOT` (`/srv/<p>`), `HOST` (a test's tree), `KEEP`, `PYTHON`, `CI_WAIT_SECONDS` (600), `CI_POLL_SECONDS` (30), `VERIFY_SECONDS` (120), `TICK_SECONDS` (900), `RUN_WAIT_SECONDS` (660), `POLL_SECONDS` (10).

## The hooks

A hook runs in a subshell with errexit on and an empty stdin: a failing command is its failure, and nothing it sets reaches the core. The core never calls one under `||` or `if`, where bash would ignore errexit inside it. A hook may read, and never set: `$build` (the sha12), `$sha`, `$release` (its directory), `$ROOT`, `$UNIT_DIR`, `$UNITS_DIR`, `$PROJECT` and `$TAG`, and call `note`, `say` and `journal`.

| Hook | Runs | Returns |
|---|---|---|
| `build_extra` | in the release, as the deploy user, before it is made read-only | non-zero refuses |
| `post_build_check` | in the release, after `REVISION` is read back | non-zero refuses, and takes `REVISION` back off |
| `pre_switch_check <target>` | from the checkout, before migrate | non-zero refuses, journaled |
| `migrate <target>` | from the checkout, before the switch, on every deploy (the same build's again included) | non-zero refuses. Idempotent and expand-only: a schema migration skipping a database that is ahead (a rollback), or any host state the release needs before it starts, such as a pinned runtime it launches. `$release` is the release being deployed, a rollback's too; a switch-back never runs it |
| `verify <unit> <want>` | after the restart, per changed service | 0 verified, 1 failed (switch back), 2 no check for this unit |
| `post_verify <target>` | after a verified deploy | non-zero is a note, never a rollback. A smoke run here must refuse a target that isn't `_dev`/`_test` (provisioner) |

**Migrating through a oneshot unit** (observo, whose deploy user can't read the DSN): `migrate` runs `sudo -n systemctl start <p>-migrate@<sha12>.service`, a template with the app's `User=` and `EnvironmentFile=` (`assets/units/migrate@.tmpl`; the hooks template shows the call, and refuses a target with no unit of its own: dev's is `<p>-migrate-dev@`, [fresh.md](fresh.md#a-dev-units-migration)), then reads its outcome with `journalctl --sync` and `--since`, or it reads the previous run's line. The template is in `UNITS_DIR` like any unit, but `migrate` runs before step 7: on the deploy that adds or changes it, the hook installs it from the release itself.

**Running a command as the app's `User=`** (`sudo -n -u <user>`): the hook's cwd is the checkout, which that user may not be able to enter. Run it from `/` in a subshell, `(cd / && sudo -n -u <user> …)`, as replicator's `migrate` does: its app user can't reach `/home`, and the rest of the hook keeps the checkout.

### The verify helpers

Each returns 0 when the unit proved `<want>`, and 1 with a note when it did not.

| Helper | Proves | From |
|---|---|---|
| `verify_http_health <url> <want> [<jq>]` | the endpoint answers 2xx with JSON that `<jq>` holds of, `$want` bound; default `.revision == $want`. A non-2xx answer never verifies, whatever its body | status, observo, archiver |
| `verify_next_tick <service> <want> [<message>]` | the timer's next natural tick (never forced) exits 0 and, given `<message>`, logs a JSON line with that message and `.revision == <want>` | broker's probe |
| `verify_forced_run <service> <want> [<file> <jq>]` | one forced run of a oneshot, after any run already going, exits 0 and leaves a file `<jq>` holds of | broker's backup |
| `verify_started_on <service> <want>` | a new main PID, active, whose `/proc/<pid>/cwd` is the release `<want>` names (D9) | the core's default |
| `require_active_timer <timer>` | for `pre_switch_check`: refuses when the tick a verify waits for never comes | broker |

### A worker's ready record

A worker with no HTTP port (provisioner's consumer, archiver's bus consumer) is verified through whichever unit reports its heartbeat: `verify_http_health <api>/health <want> '.consumer.build == $want'`. A stronger check than `verify_started_on`, for an app that logs one, is a journal record naming its build (processor, and `init-project-fastapi`'s worker). Match it by invocation and main PID, so an earlier process's record never counts:

```bash
verify() { # <unit> <want>
  local key value pid id rev deadline=$((SECONDS + VERIFY_SECONDS))
  [[ "$1" == "$PROJECT-worker.service" ]] || return 2
  while :; do
    pid="" id="" rev=""
    while IFS='=' read -r key value; do
      case "$key" in
        MainPID) pid="$value" ;;
        InvocationID) id="$value" ;;
      esac
    done < <(systemctl show -p MainPID -p InvocationID "$1" 2>/dev/null)
    if [[ -n "$id" && -n "$pid" && "$pid" != 0 ]]; then
      rev="$(journalctl "_SYSTEMD_INVOCATION_ID=$id" "_PID=$pid" -o cat --no-pager 2>/dev/null |
        jq -rR 'fromjson? | select(.message? == "ready") | .revision' | tail -n 1)" || rev=""
    fi
    if [[ "$rev" == "$2" ]]; then
      say "$1 is ready on $2 (pid $pid)"
      return 0
    fi
    ((SECONDS < deadline)) || break
    sleep 1
  done
  note "$1 logged no ready record on $2 within ${VERIFY_SECONDS}s (last: ${rev:-none}): journalctl -u $1 -n 50"
  return 1
}
```

The deploy user has to be able to read the unit's journal, through `adm` or `systemd-journal`. If it can't, no record is ever seen and every deploy switches back.

## Each pilot's hooks, filled in

Read from each script's function list and #372's thread; each repo's adoption issue confirms its own row.

| Repo | Targets | `SERVICE_DIR`, `UNITS_DIR` | `CI`, `UV_WRAPPER` | `build_extra`, `post_build_check` | `migrate` | `verify` | `ENABLE_NEW` |
|---|---|---|---|---|---|---|---|
| broker | live | `.`, `deploy` | github anon, co-pypi | —, imports + `read_revision` | — | probe: next tick; backup: forced run; drift: none | drift timer |
| status | dev, live | `.`, `deploy` | github, — | —, one Alembic head | `schema_state`, migrate unless ahead | sweep pass, `/ready`, `/health` build | — |
| processor | live | `.`, `deploy` | github, co-pypi | —, venv imports | — | start record on the build, then the smoke run | its new timers, named |
| observo | live | `.`, `infra` | github gh, co-pypi | npm build + bundle required, one head | `observo-migrate@<sha12>` oneshot | `/health` ok and `revision == sha12` | — |
| provisioner | dev (API only), live | `service`, `deploy` | none, own minter | —, one head | as the deploy user, skipped when ahead | `/health` names the build for the API and the consumer heartbeat | — |
| archiver | live (dev a rehearsal) | `.`, `deploy` | github, wheelhouse → co-pypi first | —, one head + every unit's entry module | migrate, `grant_readers` | `/health` `build_id`, a forced bus-health pass, `schema_serves` | — |
| replicator | live | from its inventory | from its inventory | —, imports | its pinned Playwright shell, as the app's `User=` (replicator#228) | the drained worker restarted on the new `REVISION`; handler units included | — |

init's `/health` reports `revision`, which `verify_http_health` reads by default. A repo reporting `build_id`, as archiver does, passes its own expression: `verify_http_health <url> "$2" '.build_id == $want'`.

Adopting the core changes two pilots' trees: processor's and provisioner's releases become root-owned (D7), and observo and provisioner start installing units (D5), which widens their deploy user's sudo grant to `install` into `/etc/systemd/system`.
